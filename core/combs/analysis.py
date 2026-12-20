"""Reading a font: which marks it has, where they come from, where they land (class Analysis)."""
import io
import math
import re
import json
import statistics
import unicodedata
from collections import Counter, defaultdict

from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables import otTables as ot
from fontTools.ttLib.tables._g_l_y_f import Glyph, GlyphCoordinates
from fontTools.ttLib.tables import ttProgram

from .i18n import *  # noqa: F401,F403
from .catalog import *  # noqa: F401,F403
from .geometry import *  # noqa: F401,F403


# --------------------------------------------------------------------------------------------
# Analysis
# --------------------------------------------------------------------------------------------


class LazyAlternates:
    """glyph -> its GSUB alternates, worked out on the first .get() of that glyph."""
    def __init__(self, follow):
        self.follow, self.memo = follow, {}

    def get(self, g, default=()):
        if g not in self.memo:
            self.memo[g] = self.follow(g)
        return self.memo[g] or default


class Analysis:
    def __init__(self, font, location=None):
        self.font = font
        # a variable font read at one master: outlines and widths come interpolated from the
        # glyph set, everything else (cmap, GPOS, names) is the same font
        self.location = location
        self.gs = font.getGlyphSet(location=location, normalized=True) if location else None
        self.cmap = font.getBestCmap() or {}
        self.rev = {}
        self.rev_all = defaultdict(list)  # glyph -> every code point mapped to it
        for cp, n in sorted(self.cmap.items()):
            self.rev.setdefault(n, cp)
            self.rev_all[n].append(cp)
        self.order = font.getGlyphOrder()
        self.upm = font["head"].unitsPerEm
        self.cache = {}
        os2 = font["OS/2"] if "OS/2" in font else None
        self.xh = getattr(os2, "sxHeight", 0) or self._height("x")
        self.ch = getattr(os2, "sCapHeight", 0) or self._height("H")
        self.italic = font["post"].italicAngle if "post" in font else 0
        # top marks on b d h k l without a ready-made letter: "center" of the advance (Brill) or
        # over the "stem" (SF: ḃ ḋ ḣ ĥ)
        self.tall = "center"
        # how the x of an estimated anchor is found on a letter, per zone: chosen in anchors() from the
        # font's own accented letters (see CENTER_METHODS); a variable font takes the default master's
        self.center = {}
        self.center_fixed = None
        self.adjust = []  # manual shifts of estimated anchors, see apply_adjust()
        self.adjusted = set()
        self.cache = {}
        self.warnings = []
        self.notes = []
        g = self.glyph_for
        names = set(self.order)
        self.attached = attached_marks(font)
        self.covered, self.mkmk_glyphs = mark_coverage(font)
        self.dotless = {"i": g(0x0131) or next((n for n in ("dotlessi", "idotless", "uni0131") if n in names), None),
                        "j": g(0x0237) or next((n for n in ("dotlessj", "jdotless", "uni0237") if n in names), None)}

        # No dotless i/j in the font: if i is a stem plus a separate dot, the stem alone is a dotless i
        # made of the font's own contours. It is added without a code point, for ccmp only.
        self.synthetic = {}
        self.synth_comp = {}  # variable font: synthetic dotless i -> indices of i's components it keeps
        self.dotless_font = {}
        # A variable font gets no dotless letter cut out of i: the new glyph would have no variations
        # of its own (var_filter drops shapes like that), so the font's own ı is used as it is
        var = "fvar" in font
        for k in ("i", "j"):
            n = self.cmap.get(ord(k))
            if not n:
                continue
            own = self.dotless[k]
            if own:
                # The font's own ı stands in for i under a top mark only if it is as wide as i:
                # otherwise í made of parts would be wider than i (Arial Narrow: i 373, ı 467).
                # Then the stem of i itself is used, with the width of i; the font's ı stays as it is.
                # The width to keep is the one the font gives its own í ì î ï (ĵ): Arial Narrow
                # draws them as wide as its ı, so its ı is right there
                wi, wd = self.font["hmtx"][n][0], self.font["hmtx"][own][0]
                pre = [self.font["hmtx"][self.cmap[ord(c)]][0] for c in ("íìîïīĭ" if k == "i" else "ĵ")
                       if ord(c) in self.cmap]
                target = Counter(pre).most_common(1)[0][0] if pre else wi
                if wd == target or wi != target:
                    continue
                if var and self._var_dotless(k, n, own, names, target):
                    self.dotless_font[k] = own
                    continue
                if var:
                    self.warnings.append(L("%s шрифта %s %s на %d ед., а вариативному шрифту бесточечная %s из контуров "
                                         "самой %s не делается: буквы с меткой над %s будут шириной %s") % (
                        own, L("шире") if wd > wi else L("уже"), k, abs(wd - wi), k, k, k, own))
                    continue
                self.dotless_font[k] = own
            c = self.contours(n)
            body = [ct for ct in c if min(y for _, y in ct[0]) <= self.xh * 0.8]
            if body and len(body) < len(c) and var and not own:
                self.warnings.append(L("в вариативном шрифте нет бесточечной %s, а сделанная из контуров %s не менялась бы "
                                     "по мастерам: метки над %s встанут над точкой") % (k, k, k))
            elif body and len(body) < len(c) and not var:
                name = "dotless" + k
                while name in names:
                    name += ".combs"
                self.cache[name] = body
                self.synthetic[name] = n
                self.dotless[k] = name
                if own:
                    self.warnings.append(L("%s шрифта шириной %d, а %s — %d: под метками над %s поставлена бесточечная %s из контуров самой %s, той же ширины; %s шрифта не меняется") % (own, wd, k, wi, k, k, k, own))
            elif own:
                self.warnings.append(L("%s шрифта %s %s на %d ед., а точку у %s не отделить от основы: буквы с меткой над %s будут шириной %s") % (own, L("шире") if wd > wi else L("уже"), k, abs(wd - wi), k, k, own))

    def _var_dotless(self, k, n, own, names, target):
        """Variable font whose í ì ї (ĵ) are composites of its dotless i and an accent (spile: í =
        dotlessi at -5 + acute, as wide as i at the wide master and as ı at the narrow one): the
        dotless i under new marks is such a letter without its accent component, so ǐ і́ keep the
        offset, the width and the variations the font gives its own í at every master."""
        if "glyf" not in self.font:
            return False
        glyf = self.font["glyf"]
        src = keep = None
        for c in ("íìîïīĭ" if k == "i" else "ĵ") + k:
            cand = self.cmap.get(ord(c))
            if not cand or self.font["hmtx"][cand][0] != target:
                continue
            g = glyf[cand]
            if not g.isComposite() or any(getattr(x, "transform", None) for x in g.components):
                continue
            idx = [ix for ix, x in enumerate(g.components) if x.glyphName == own]
            if len(idx) == 1 and len(g.components) > 1:
                src, keep = cand, idx
                break
        if src is None:
            return False
        # outlines as the letter has them here (at this master too: offsets of components vary)
        body = [ct for ct in self.contours(src) if min(y for _, y in ct[0]) <= self.xh * 0.8]
        if not body:
            return False
        name = "dotless" + k
        while name in names:
            name += ".combs"
        self.cache[name] = body
        self.synthetic[name] = src
        self.synth_comp[name] = keep
        self.dotless[k] = name
        self.warnings.append(L("%s шрифта шириной %d, а %s — %d: под метками над %s поставлена %s без акцента (%s со сдвигом, "
                             "как в самой %s), той же ширины и с теми же изменениями по мастерам; %s шрифта не меняется") % (
            own, self.font["hmtx"][own][0], k, self.font["hmtx"][n][0], k, src, own, src, own))
        return True

    def advance(self, name):
        n = self.synthetic.get(name, name)
        if self.gs is not None:
            return int(round(self.gs[n].width))
        return self.font["hmtx"][n][0]

    def glyph_for(self, cp):
        return self.cmap.get(cp)

    def _height(self, ch):
        n = self.cmap.get(ord(ch))
        if not n:
            return int(self.upm * (0.5 if ch == "x" else 0.7))
        b = bbox(self.contours(n))
        return b[3] if b else 0

    def contours(self, name):
        if name not in self.cache:
            self.cache[name] = pen_contours(self.gs, name) if self.gs is not None else glyph_contours(self.font, name)
        return self.cache[name]

    # ---- 1. measure the precomposed letters ----

    def collect(self):
        """For every precomposed letter in the font: which base, which mark, where the mark sits and
        what it looks like. Result: self.samples[mark_cp] = list of dicts."""
        self.samples = defaultdict(list)
        self.stack_samples = []  # (lower mark cp, base glyph of the inner letter, P name, ref of upper mark rel. inner origin)
        self.merged = defaultdict(list)  # mark cp -> letters where the mark is fused with the base
        self.mark_ref_in = {}  # precomposed glyph name -> {mark cp: (ref, zone, shape)}
        for cp in sorted(self.cmap):
            if cp in SKIP_PRECOMPOSED:
                continue
            dec = unicodedata.decomposition(chr(cp))
            if not dec or dec.startswith("<"):
                continue
            parts = [int(h, 16) for h in dec.split()]
            if len(parts) != 2:
                continue
            base_cp, mark_cp = parts
            if script_of(base_cp) == "other":
                continue
            if mark_cp not in MARKS:
                continue
            pname = self.cmap[cp]
            bname = self.cmap.get(base_cp)
            if not bname:
                continue
            zone = MARKS[mark_cp][1]
            # i and j lose their dot under a top mark
            gbase = bname
            dk = DOTTED.get(base_cp)
            if zone == "top" and dk and self.dotless.get(dk):
                gbase = self.dotless[dk]
            whole = self.contours(pname)
            part = self.contours(gbase)
            m = subtract(whole, part)
            if m is None and gbase != bname:
                m = subtract(whole, self.contours(bname))
                gbase = bname
            if m is None or not m[2]:
                self.merged[mark_cp].append(chr(cp))
                continue
            dx, dy, rest = m
            ref = ref_point(rest, zone)
            rel = (ref[0] - dx, ref[1] - dy)  # where the mark's ref point lands, in base coordinates
            norm = shift(rest, -ref[0], -ref[1])
            bcp = self.rev.get(gbase, base_cp)
            ctx = ctx_of(base_cp, mark_cp)
            s = {"letter": cp, "pname": pname, "base": gbase, "base_cp": base_cp, "ctx": ctx,
                 "anchor": rel, "shape": norm, "zone": zone}
            self.samples[mark_cp].append(s)
            self.mark_ref_in.setdefault(pname, {})[mark_cp] = (ref, zone, norm)
            # stacked: the base itself is precomposed (ấ = â + ́)
            bdec = unicodedata.decomposition(chr(base_cp))
            if bdec and not bdec.startswith("<"):
                self.stack_samples.append((pname, bname, mark_cp, (ref[0] - dx, ref[1] - dy)))

    # ---- 2. shapes per context ----

    def group_shapes(self):
        """mark cp -> {"default": shape, "ctx": {ctx: shape_key}, "shapes": {key: shape}, "outliers": [...]}"""
        self.forms = {}
        for mcp, samples in self.samples.items():
            by_ctx = defaultdict(list)
            for s in samples:
                by_ctx[s["ctx"]].append(s)
            shapes = []  # list of representative shapes
            ctx_key = {}
            outliers = []
            for ctx, ss in by_ctx.items():
                groups = []
                for s in ss:
                    for gr in groups:
                        if same_shape(gr[0]["shape"], s["shape"]):
                            gr.append(s)
                            break
                    else:
                        groups.append([s])
                groups.sort(key=len, reverse=True)
                main = groups[0]
                for gr in groups[1:]:
                    for s in gr:
                        s["outlier"] = True
                        outliers.append(chr(s["letter"]))
                for k, sh in enumerate(shapes):
                    if same_shape(sh, main[0]["shape"]):
                        ctx_key[ctx] = k
                        break
                else:
                    shapes.append(main[0]["shape"])
                    ctx_key[ctx] = len(shapes) - 1
            default_ctx = ("latn", "lower", "")
            if default_ctx in ctx_key:
                dk = ctx_key[default_ctx]
            else:
                lower = sorted((c for c in ctx_key if c[1] == "lower" and not c[2]), key=lambda c: -len(by_ctx[c]))
                dk = ctx_key[lower[0]] if lower else Counter(ctx_key.values()).most_common(1)[0][0]
            self.forms[mcp] = {"shapes": shapes, "ctx": ctx_key, "default": dk, "outliers": outliers}

    # ---- 3. what can be offered ----

    def spacing_shape(self, mcp):
        for scp in MARKS[mcp][2]:
            n = self.cmap.get(scp)
            if n and self.contours(n):
                return n, self.contours(n)
        return None, None

    def unmapped_mark_glyph(self, mcp):
        cands = ["uni%04X" % mcp, MARKS[mcp][0] + "comb", MARKS[mcp][0] + "cmb"]
        names = set(self.order)
        for n in cands:
            if n in names and n not in self.rev and self.contours(n):
                return n
        return None

    def idot(self):
        i = self.cmap.get(ord("i"))
        if not i:
            return None
        c = self.contours(i)
        dl = self.dotless.get("i")
        if dl:
            m = subtract(c, self.contours(dl))
            if m and m[2]:
                return m[2]
        top = [ct for ct in c if min(y for _, y in ct[0]) > self.xh * 0.8]
        return top or None

    def plan(self):
        """One entry per mark: status, source, shape(s)."""
        self.collect()
        self.group_shapes()
        items = {}
        self._plan_items = items
        # as is
        for mcp, (name, zone, _) in MARKS.items():
            it = {"cp": mcp, "name": name, "zone": zone, "status": "none", "source": "", "variants": {}}
            items[mcp] = it
            if mcp in self.cmap:
                gname = self.cmap[mcp]
                it["status"] = "present"
                it["source"] = L("уже есть в шрифте (") + gname + ")"
                sh = self.contours(gname)
                if sh:  # its shape can still feed the marks made from it (dot below from dot above)
                    r = ref_point(sh, zone)
                    it["shape"] = shift(sh, -r[0], -r[1])
                    letter_too = any(self.cmap.get(c) == gname for c in self.rev_all.get(gname, ())
                                     if unicodedata.category(chr(c)).startswith("L"))
                    shared = next((c for c, x in items.items() if c != mcp and x.get("existing") == gname), None)
                    if letter_too:
                        # one glyph for letters and marks alike (LastResort draws every character with one
                        # template): it cannot be a base and a mark at once
                        it["note"] = L("тот же глиф %s у букв — метке из него якоря не даются") % gname
                    elif shared:
                        # two code points, one mark glyph (U+0300 and U+0340): one mark class serves both
                        it["source"] = L("уже есть (%s, тот же глиф, что у U+%04X) — крепится вместе с ней") % (gname, shared)
                    elif gname not in self.attached and zone != "horn":
                        # drawn but positioned by nothing: give it anchors, leave the drawing alone
                        it["status"] = "attach"
                        it["existing"] = gname
                        it["existing_ref"] = r
                        it["source"] = (L("уже есть (") + gname + L("), но ни к чему не крепится — "
                                        "добавятся только якоря, рисунок не меняется"))
                        w = self.font["hmtx"][gname][0]
                        if w:
                            it["note"] = L("ширина метки %d, не 0: ширину не меняю, движки обнулят её по классу Mark в GDEF") % w
                        fm = self.forms.get(mcp)
                        if fm:
                            for ctx, k in fm["ctx"].items():
                                if ctx != ("latn", "lower", "") and not same_shape(fm["shapes"][k], it["shape"]):
                                    it["variants"][ctx] = fm["shapes"][k]
                    elif gname in self.attached and zone in ("top", "bottom", "ogonek"):
                        # positioned on some letters only: anchors for the others, the old ones stay
                        miss = self.extend_missing(gname, mcp, zone)
                        if miss:
                            cov = self.covered_any(gname)
                            it["status"] = "extend"
                            it["existing"] = gname
                            it["existing_ref"] = r
                            # whether the font lacks the mark is decided by the letters languages write
                            # with it; once it is extended, every letter it does not reach gets an
                            # anchor (b̀ sets in decomposed text too, and the preview promises it)
                            it["extend_glyphs"] = sorted({n for _, n in self.extend_missing(gname, mcp, zone, everyone=True)})
                            it["covered_n"] = len({n for cp, n in self.letters() if n in cov})
                            letters = "".join(chr(cp) for cp, _ in miss)
                            it["source"] = (L("уже есть (%s) и крепится к %d буквам; докрепится к %s — "
                                            "старые крепления, рисунок и ширина не меняются") % (
                                                gname, it["covered_n"], letters if len(letters) <= 40 else letters[:40] + "…"))
                continue
            fm = self.forms.get(mcp)
            if fm:
                shapes = fm["shapes"]
                it["status"] = "as_is"
                letters = "".join(sorted({chr(s["letter"]) for s in self.samples[mcp] if not s.get("outlier")}))
                it["source"] = L("извлечено из ") + letters
                it["shape"] = shapes[fm["default"]]
                for ctx, k in fm["ctx"].items():
                    if k != fm["default"]:
                        it["variants"][ctx] = shapes[k]
                if fm["outliers"]:
                    it["note"] = (L("особая форма в ") + "".join(sorted(set(fm["outliers"]))) +
                                  L(" — в разложенном тексте там будет обычная метка"))
                continue
            un = self.unmapped_mark_glyph(mcp)
            if un:
                sh = self.contours(un)
                r = ref_point(sh, zone)
                it.update(status="as_is", source=L("знак ") + un + L(" без юникода"), shape=shift(sh, -r[0], -r[1]))
                continue
            sn, sh = self.spacing_shape(mcp)
            if sh:
                r = ref_point(sh, zone)
                it.update(status="as_is", source=L("пробельный акцент ") + sn, shape=shift(sh, -r[0], -r[1]))
                continue
        # same shape, other place
        moved = [(0x0307, None, L("точка i")), (0x0323, 0x0307, L("точка (как dotaccent)")),
                 (0x0324, 0x0308, L("диэрезис под буквой")), (0x0325, 0x030A, L("кольцо под буквой")),
                 (0x0331, 0x0304, L("макрон под буквой"))]
        for mcp, src, why in moved:
            it = items[mcp]
            if it["status"] != "none":
                continue
            if src is None:
                dot = self.idot()
                if dot:
                    r = ref_point(dot, "top")
                    it.update(status="as_is", source=L("точка i"), shape=shift(dot, -r[0], -r[1]))
                continue
            s = items[src]
            if s.get("shape"):
                sh = s["shape"]
                r = ref_point(sh, it["zone"])
                it.update(status="as_is", source=why + L(" (та же форма)"), shape=shift(sh, -r[0], -r[1]),
                          from_cp=src)
        # derived, with changes
        for tgt, src, op, why in DERIVED:
            it = items[tgt]
            if it["status"] != "none":
                continue
            if src == "comma":
                n = self.cmap.get(0x002C)
                if not n:
                    continue
                sh = self.contours(n)
                b = bbox(sh)
                if not b:
                    continue  # an empty comma (MGSTRLNW 0224 VF): nothing to make the mark from
                ced = items[0x0327].get("shape")
                target_h = (bbox(ced)[3] - bbox(ced)[1]) if ced else (b[3] - b[1]) * 0.7
                s = max(0.4, min(1.0, target_h / max(1, b[3] - b[1])))
                sh = scale(sh, s, b[0], b[3])
                r = ref_point(sh, "bottom")
                it.update(status="modified", source=L(why) + " (×%.2f)" % s, shape=shift(sh, -r[0], -r[1]), op=op)
                continue
            s = items[src]
            if not s.get("shape") or s["status"] not in ("as_is", "present", "attach", "extend"):
                continue
            sh = s["shape"]
            x0, y0, x1, y1 = bbox(sh)
            if op == "mirror":
                new = mirror_x(sh, x0 + x1)
            elif op == "vflip":
                new = flip_y(sh, y0 + y1)
            elif op == "double":
                d = int(round((x1 - x0) * 0.85))
                new = shift(sh, -d // 2, 0) + shift(sh, d - d // 2, 0)
            elif op == "pair":
                d = int(round((x1 - x0) * 2.4))
                new = shift(sh, -d // 2, 0) + shift(sh, d - d // 2, 0)
            else:
                continue
            r = ref_point(new, it["zone"])
            it.update(status="modified", source=L(why), shape=shift(new, -r[0], -r[1]), op=op, from_cp=src)
        self.collect_sources(items)
        self.add_drafts(items)
        self.add_custom(items)
        # notes about fused marks
        for mcp, letters in self.merged.items():
            it = items[mcp]
            msg = L("слито с буквой в ") + "".join(letters[:8]) + ("…" if len(letters) > 8 else "")
            it["note"] = (it.get("note", "") + "; " + msg).strip("; ")
        present = [MARKS[cp][0] for cp, it in items.items() if it["status"] == "present"]
        if present:
            self.warnings.append(L("В шрифте уже есть метки (%s). Новые метки встанут на буквы, но стопки "
                                 "«старая метка + новая» отдельно не настраиваются.") % ", ".join(present))
        self.items = items
        return items

    # ---- 3a. drafts and shapes drawn by hand ----

    def add_drafts(self, items):
        """Starting shapes for a mark the font has nothing for, made of other glyphs of the font: the
        hook above (Vietnamese ả) from the top of "?" or from the ogonek turned over. A draft is never
        chosen by itself: it is offered as a source to pick and to edit by hand."""
        for mcp, it in items.items():
            if it["status"] != "none" or mcp not in DRAFTS:
                continue
            drafts = []
            for src, how, label in DRAFTS[mcp]:
                sh = self.draft_shape(src, how, it["zone"])
                if sh and not any(same_shape(sh, d["shape"]) for d in drafts):
                    drafts.append({"id": "draft:" + how, "label": L(label), "status": "modified", "shape": sh,
                                   "variants": {}, "op": "draft", "from_cp": None})
            if drafts:
                it["sources"] = drafts
                it["note"] = (it.get("note", "") + "; " + L("есть черновики формы — выбери один и поправь")).strip("; ")

    def draft_shape(self, src, how, zone):
        if src == "ogonek":
            og = self.items_shape(0x0328) or (self.contours(self.cmap[0x02DB]) if 0x02DB in self.cmap else None)
            sh = og
        else:
            n = self.cmap.get(src)
            sh = self.contours(n) if n else None
        if not sh:
            return None
        if how == "question":
            # the dot is the lowest contour: what stays is the curl and its stem
            if len(sh) < 2:
                return None
            boxes = [bbox([c]) for c in sh]
            low = min(range(len(sh)), key=lambda i: boxes[i][3])
            sh = [c for i, c in enumerate(sh) if i != low]
        elif how == "ogonek":
            x0, y0, x1, y1 = bbox(sh)
            sh = flip_y(mirror_x(sh, x0 + x1), y0 + y1)  # turned over: the curl goes on top
        x0, y0, x1, y1 = bbox(sh)
        acute = self.items_shape(0x0301) or self.items_shape(0x0300)
        target = (bbox(acute)[3] - bbox(acute)[1]) * 1.1 if acute else self.xh * 0.3
        sh = scale(sh, target / max(1, y1 - y0), (x0 + x1) / 2, y0)
        r = ref_point(sh, zone)
        return shift(sh, -r[0], -r[1])

    def items_shape(self, cp):
        it = getattr(self, "_plan_items", {}).get(cp)
        return it.get("shape") if it and it.get("shape") else None

    def add_custom(self, items):
        """Shapes drawn by hand on the page (or in the shifts JSON): {mark: contours}. The mark takes it
        everywhere, with no .case or .cy forms; anchors, gaps and checks work as for any other shape."""
        for mcp, sh in (getattr(self, "custom", None) or {}).items():
            it = items.get(mcp)
            if not it or it["zone"] not in ("top", "bottom") or not bbox(sh):
                continue
            r = ref_point(sh, it["zone"])
            src = {"id": "custom", "label": L("нарисовано вручную"), "status": "modified",
                   "shape": shift(sh, -r[0], -r[1]), "variants": {}, "op": "custom", "from_cp": None}
            it["sources"] = [x for x in it.get("sources", []) if x["id"] != "custom"] + [src]
            if it["status"] in ("none", "as_is", "modified"):
                it.update(shape=src["shape"], variants={}, status="modified", op="custom", from_cp=None,
                          source=src["label"], chosen="custom")

    # ---- 3b. alternatives the user can pick in the page ----

    def collect_sources(self, items):
        """Every outline the font itself offers for a mark: the automatic choice first, then spacing
        accents and their alternates (acute, acute.case, acute.ss01) and mark glyphs without a code
        point. Only the automatic choice keeps the per-context variants (.case, .cy): a hand-picked
        glyph is used everywhere."""
        names = self.order
        for mcp, it in items.items():
            if it["status"] not in ("as_is", "modified"):
                continue
            zone = it["zone"]
            srcs = [{"id": "auto", "label": it["source"], "status": it["status"], "shape": it["shape"],
                     "variants": dict(it.get("variants", {})), "op": it.get("op"), "from_cp": it.get("from_cp")}]

            def add(g, label):
                sh = self.contours(g)
                if not sh:
                    return
                r = ref_point(sh, zone)
                norm = shift(sh, -r[0], -r[1])
                if any(same_shape(norm, x["shape"]) for x in srcs):
                    return
                srcs.append({"id": "glyph:" + g, "label": label, "status": "as_is", "shape": norm,
                             "variants": {}, "op": None, "from_cp": None})

            bases = [self.cmap[scp] for scp in MARKS[mcp][2] if scp in self.cmap]
            bases += [n for n in ("uni%04X" % mcp, it["name"] + "comb") if n in self.rev or n in set(names)]
            for b in bases:
                if b in self.rev and self.rev[b] == mcp:
                    continue
                add(b, L("знак ") + b)
                for g in names:
                    if g.startswith(b + "."):
                        add(g, L("знак ") + g)
            it["sources"] = srcs

    def choose(self, cp, sid):
        """Use another source for a mark (from the page's inspector)."""
        it = self.items[cp]
        for src in it.get("sources", []):
            if src["id"] == sid:
                it.update(shape=src["shape"], variants=dict(src["variants"]), status=src["status"],
                          op=src["op"], from_cp=src["from_cp"], source=src["label"], chosen=sid)
                return True
        return False

    # ---- 4. anchors ----

    def letters(self, alts=False):
        """(code point, glyph) of the letters marks go on. alts=True adds the glyphs GSUB swaps a letter
        for (b → b.ss02 by calt, a → a.ss01): text shows them in its place, so marks must attach to
        them too."""
        out = []
        for cp, n in self.cmap.items():
            if script_of(cp) != "other" and unicodedata.category(chr(cp)).startswith("L") and self.contours(n):
                out.append((cp, n))
        for k, n in self.dotless.items():
            if n:
                out.append((ord(k), n))  # dotless i/j behave like i/j
        if alts:
            seen = {n for _, n in out}
            for cp, n in list(out):
                for a in self.alternates().get(n, ()):
                    if a not in seen:
                        seen.add(a)
                        out.append((cp, a))
        return out

    def alternates(self):
        """glyph -> glyphs single and alternate GSUB substitutions turn it into, followed through
        (a → a.ss01 → a.ss02). Only unencoded glyphs with outlines that are not marks: superiors
        with code points (¹ ª) and ligatures are not letter forms."""
        if getattr(self, "_alts", None) is None:
            step = defaultdict(set)
            if "GSUB" in self.font and self.font["GSUB"].table.LookupList:
                for lk in self.font["GSUB"].table.LookupList.Lookup:
                    for st in lk.SubTable:
                        typ = lk.LookupType
                        if typ == 7:
                            typ, st = st.ExtensionLookupType, st.ExtSubTable
                        if typ == 1:
                            for a, b in st.mapping.items():
                                step[a].add(b)
                        elif typ == 3:
                            for a, bs in st.alternates.items():
                                step[a].update(bs)
            cls = {}
            if "GDEF" in self.font and self.font["GDEF"].table.GlyphClassDef:
                cls = self.font["GDEF"].table.GlyphClassDef.classDefs
            ok = lambda g: g not in self.rev and cls.get(g) != 3 and bool(self.contours(g))

            def follow(g):
                # every glyph visited is remembered, not only the ones kept: calt chains in
                # handwriting fonts loop through encoded letters (a → a.alt → a), kudry once hung here
                out, todo, seen = [], list(step.get(g, ())), {g}
                while todo:
                    a = todo.pop()
                    if a in seen:
                        continue
                    seen.add(a)
                    if ok(a):
                        out.append(a)
                    todo.extend(step.get(a, ()))
                return out
            # followed only for the glyphs asked about (letters): SF Pro substitutes 30 000 glyphs, and
            # reading the outlines of all of them took most of the build
            self._alts = LazyAlternates(follow)
        return self._alts

    def zone_center(self, name, zone, cp):
        sh = self.contours(name)
        b = bbox(sh)
        h = self.ch if case_of(cp) == "upper" else self.xh
        band = max(20, h * 0.25)
        pts = [p for pts, _ in sh for p in pts]
        if zone == "top":
            sel = [x for x, y in pts if y >= b[3] - band]
        else:
            sel = [x for x, y in pts if y <= b[1] + band]
        if not sel:
            sel = [b[0], b[2]]
        return (min(sel) + max(sel)) / 2, b

    def center_x(self, name, zone, cp, method):
        """x the anchor of an estimated mark is measured from, at the letter's top (top zone) or bottom.
        advance: middle of the advance width; bbox: middle of the ink; band: middle of the points in the
        top (bottom) quarter of the letter, as before 0.8.2. advance and bbox follow the italic slant."""
        sh = self.contours(name)
        b = bbox(sh)
        y = b[3] if zone == "top" else b[1]
        if method == "band":
            return self.zone_center(name, zone, cp)[0], b
        slope = math.tan(math.radians(-self.italic)) if self.italic else 0.0
        if method == "bbox":
            return (b[0] + b[2]) / 2 + slope * (y - (b[1] + b[3]) / 2), b
        h = self.ch if case_of(cp) == "upper" or (zone == "top" and self.tall_lower(name, cp)) else self.xh
        return self.advance(name) / 2 + slope * (y - h / 2), b

    def axis_x(self, name, zone, cp):
        """The letter's axis: the x its estimated marks of the zone hang from (each with its own shift),
        at the letter's top (top zone) or bottom, and the letter's bbox. b d h k l: the middle of the
        advance (self.tall == "center")."""
        c, b = self.center_x(name, zone, cp, self.center.get(zone, "advance"))
        if zone == "top" and self.tall == "center" and self.tall_lower(name, cp):
            c = self.advance_center(name, b[3])
        return c, b

    def axis_line(self, name, zone, cp):
        """The axis as drawn on the sheet: (x at the baseline, slope dx/dy), before manual moves."""
        c, b = self.axis_x(name, zone, cp)
        slope = math.tan(math.radians(-self.italic)) if self.italic else 0.0
        y = b[3] if zone == "top" else b[1]
        return c - slope * y, slope

    def axis_shift(self, name, zone, cps):
        """How far the axis of the letter is moved by hand in the zone: rules {"mark": "*", "zone": …}.
        The bottom axis follows the top one until it has a move of its own."""
        def total(z):
            return sum(r["dx"] for r in self.adjust if r["mark"] == "*" and r.get("zone") == z
                       and any(group_has(self, r["group"], cp, name) for cp in cps)), \
                any(r["mark"] == "*" and r.get("zone") == z and any(group_has(self, r["group"], cp, name) for cp in cps)
                    for r in self.adjust)
        dx, own = total(zone)
        if zone == "bottom" and not own:
            dx, _ = total("top")
        return dx

    def choose_center(self, zone):
        """The way of finding the centre that best predicts the font's own accented letters: every
        measured sample is predicted from the others of the same mark and case (leave-one-out), the
        median error wins. Middle of the advance stays unless another way is better by 1 unit per 1000:
        on 225 fonts it was the best single way (median error 4.5 against 7.0 of the band), the choice
        per font brings it to 3.8 (docs/REFERENCES.md, Typography)."""
        if self.center_fixed:
            return self.center_fixed.get(zone, "advance")
        err = self.center_errors(zone)
        if not err:
            return "advance"
        best = min(CENTER_METHODS, key=err.get)
        return best if err[best] < err["advance"] - 1 else "advance"

    def center_errors(self, zone):
        """Median error per 1000 units of every way of centring on the font's measured samples, or {}."""
        rows = []
        for mcp, ss in self.samples.items():
            if MARKS[mcp][1] != zone or mcp in JOINED_MARKS:
                continue
            for s in ss:
                if s.get("outlier") or s["ctx"][2] == "alt" or s["base"] in self.synthetic:
                    continue
                if zone == "top" and self.tall_lower(s["base"], s["base_cp"]):
                    continue  # b d h k l have their own rule (self.tall)
                rows.append((mcp, case_of(s["base_cp"]), s["anchor"][0], s["base"], s["base_cp"]))
        if len(rows) < 4:
            return {}
        by_mark = defaultdict(list)
        for i, r in enumerate(rows):
            by_mark[r[0]].append(i)
        err = {}
        for m in CENTER_METHODS:
            cs = [self.center_x(n, zone, cp, m)[0] for _, _, _, n, cp in rows]
            e = []
            for i, (mcp, case, ax, _, _) in enumerate(rows):
                pool = [j for j in by_mark[mcp] if j != i]
                same = [j for j in pool if rows[j][1] == case] or pool
                if same:
                    off = statistics.median(rows[j][2] - cs[j] for j in same)
                    e.append(abs(cs[i] + off - ax))
            if not e:
                return {}
            err[m] = statistics.median(e) * 1000 / self.upm
        return err

    def ctx_for(self, cp, n, mcp):
        """Context of a mark on a letter: as ctx_of, but a top mark over b d h k l takes the capital
        form, as over a capital of the same height (Brill does this: gravecomb.cap over b)."""
        ctx = ctx_of(cp, mcp)
        if MARKS[mcp][1] == "top" and ctx[1] == "lower" and not ctx[2] and self.tall_lower(n, cp):
            ctx = (ctx[0], "upper", ctx[2])
        return ctx

    def hint_source(self, shape, mcp):
        return self.find_source(shape, mcp, need_program=True)

    def find_source(self, shape, mcp, need_program=False):
        """A hinted glyph of the font whose outline is this mark exactly, only moved: the component
        of á, the spacing accent ´, a mark glyph without a code. Returns (name, dx, dy) with
        glyph = shape moved by (dx, dy), or None. Its instructions fit the mark as they are, provided
        the mark keeps the glyph's own position."""
        if not shape:
            return None
        glyf = self.font["glyf"]
        names = []
        for smp in self.samples.get(mcp, []):
            g = glyf[smp["pname"]]
            if g.isComposite():
                names += [c.glyphName for c in g.components if c.glyphName != smp["base"]]
        names += [self.cmap[c] for c in MARKS[mcp][2] if c in self.cmap]
        chosen = self.items.get(mcp, {}).get("chosen", "") if hasattr(self, "items") else ""
        if chosen.startswith("glyph:"):
            names.insert(0, chosen[6:])
        nm = MARKS[mcp][0]
        for base in (nm, nm + "comb", "uni%04X" % mcp):
            names += [base, base + ".case", base + ".cap", base + "comb.case"]
        order = set(self.font.getGlyphOrder())
        seen = set()
        target = [len(pts) for pts, _ in shape]
        for n in names:
            if n in seen or n not in order:
                continue
            seen.add(n)
            g = glyf[n]
            if g.isComposite() or g.numberOfContours <= 0:
                continue
            if need_program and (not hasattr(g, "program") or not g.program.getBytecode()):
                continue
            other = self.contours(n)
            if [len(pts) for pts, _ in other] != target:
                continue
            dx = other[0][0][0][0] - shape[0][0][0][0]
            dy = other[0][0][0][1] - shape[0][0][0][1]
            if all(fa == fb and all((qa[0] - pa[0], qa[1] - pa[1]) == (dx, dy) for pa, qa in zip(a, b))
                   for (a, fa), (b, fb) in zip(shape, other)):
                return n, dx, dy
        return None

    def mark_forms(self, gname):
        """The mark glyph and the forms the font itself swaps it for (uni0308.case on capitals,
        .narrow, .cy…): by GSUB single substitution, and by name."""
        out = {gname}
        if "GSUB" in self.font and self.font["GSUB"].table.LookupList:
            for lk in self.font["GSUB"].table.LookupList.Lookup:
                for st in lk.SubTable:
                    typ = lk.LookupType
                    if typ == 7:
                        typ, st = st.ExtensionLookupType, st.ExtSubTable
                    if typ == 1 and gname in getattr(st, "mapping", {}):
                        out.add(st.mapping[gname])
                    elif typ == 3 and gname in getattr(st, "alternates", {}):
                        out.update(st.alternates[gname])
        out.update(n for n in self.order if n.startswith(gname + "."))
        return out

    def covered_any(self, gname):
        cov = set()
        for f in self.mark_forms(gname):
            cov |= self.covered.get(f, set())
        return cov

    def extend_missing(self, gname, mcp, zone, everyone=False):
        """Letters the font promises with this mark (see needs) that neither the mark nor any of its own
        forms is attached to. Letters nobody writes with it (б̈, ш́, ß́), pairs the font has no letter
        for (Ȧ in a font without Ȧ), precomposed letters, ligatures and ª º do not count: a font
        that leaves them out does it on purpose. everyone=True: every letter the mark does not reach,
        written with it or not (the letters to extend it to, once it is extended at all); GSUB
        alternates of letters (b.ss02) count as their letter.""" 
        cov = self.covered_any(gname)
        out = []
        for cp, n in self.letters(alts=True):
            if unicodedata.decomposition(chr(cp)):
                continue  # precomposed, compatibility (ﬁ ª) or a stand-in for another letter (U+1FBE ι)
            if cp in (0x131, 0x237):
                continue  # dotless i/j stand in for i/j below
            g = n
            dk = DOTTED.get(cp)
            if zone == "top" and dk and self.dotless.get(dk):
                g = self.dotless[dk]  # ccmp makes i + ◌̈ into ı + ◌̈
            if g in cov or not (everyone or self.needs(cp, mcp)):
                continue
            if any((n, f) in self.lig_pairs() for f in self.mark_forms(gname)):
                continue  # the font's GSUB glues letter + mark into the ready letter (Brill: ι + ◌̀ → ὶ)
            out.append((cp, g))
        return out

    def lig_pairs(self):
        """(letter glyph, mark glyph) pairs some GSUB ligature turns into one glyph."""
        if getattr(self, "_lig_pairs", None) is None:
            pairs = set()
            if "GSUB" in self.font and self.font["GSUB"].table.LookupList:
                for lk in self.font["GSUB"].table.LookupList.Lookup:
                    for st in lk.SubTable:
                        typ = lk.LookupType
                        if typ == 7:
                            typ, st = st.ExtensionLookupType, st.ExtSubTable
                        if typ == 4:
                            for first, ligs in st.ligatures.items():
                                for lig in ligs:
                                    if len(lig.Component) == 1:
                                        pairs.add((first, lig.Component[0]))
            self._lig_pairs = pairs
        return self._lig_pairs

    def needs(self, cp, mcp):
        """The font itself promises this letter with this mark: it has the precomposed letter (ӛ, Ă),
        or the pair is written only decomposed (stress а́) in a script the font has an alphabet for.
        Then the decomposed spelling must work too."""
        nfc = unicodedata.normalize("NFC", chr(cp) + chr(mcp))
        if len(nfc) == 1:
            return ord(nfc) in self.cmap
        if (cp, mcp) in LANG_DECOMPOSED:
            sc = script_of(cp)
            return sum(1 for c in self.cmap if script_of(c) == sc and unicodedata.category(chr(c)) == "Ll") >= 20
        return False

    def dotted_skip(self, cp, n, zone):
        dk = DOTTED.get(cp)
        return zone == "top" and bool(dk) and bool(self.dotless.get(dk)) and n != self.dotless[dk]

    def tall_lower(self, name, cp):
        """A lowercase letter that rises well above the x-height (b d h k l, б, δ λ): a top mark sits
        over its ascender, like over a capital."""
        if case_of(cp) != "lower":
            return False
        b = bbox(self.contours(name))
        return bool(b) and b[3] > self.xh + 0.5 * max(self.ch - self.xh, 40)

    def advance_center(self, name, y):
        """Middle of the advance width at height y: upright it is advance/2, italic follows the
        slant from the middle of the x-height."""
        slope = math.tan(math.radians(-self.italic)) if self.italic else 0.0
        return self.advance(name) / 2 + slope * (y - self.xh / 2)

    def foot_right(self, name):
        """Rightmost ink near the baseline: where an ogonek hangs from."""
        sh = self.contours(name)
        pts = [p for c, _ in sh for p in c if -10 <= p[1] <= max(30, self.xh * 0.15)]
        if not pts:
            b = bbox(sh)
            return b[2] if b else 0
        return max(x for x, _ in pts)

    def anchors(self, selected):
        """base anchors: (mark cp, base glyph) -> ((x, y), exact?)"""
        res = {}
        letters = self.letters(alts=True)
        stats = {}
        self.conflicts = defaultdict(list)
        self.center = {z: self.choose_center(z) for z in ("top", "bottom")}
        # Latin samples first, so they own a base glyph shared with another script
        for mcp in self.samples:
            self.samples[mcp].sort(key=lambda s: s["ctx"][0] != "latn")
        for mcp in selected:
            it = self.items[mcp]
            zone = it["zone"]
            src = it.get("from_cp") if it["status"] in SELECTABLE else None
            data = self.samples.get(mcp) or (self.samples.get(src) if src and MARKS[src][1] == zone else None) or []
            # measured
            for s in data:
                if s.get("outlier"):
                    continue
                ax, ay = s["anchor"]
                if it.get("op") == "mirror":
                    c, _ = self.center_x(s["base"], zone, s["base_cp"], self.center.get(zone, "advance"))
                    ax = int(round(2 * c - ax))
                key = (mcp, s["base"])
                if key in res:
                    # one base glyph, two letters (ï and Ukrainian ї both sit on dotless i): Latin wins
                    if s["ctx"][0] != "latn":
                        self.conflicts[mcp].append(chr(s["letter"]))
                        continue
                res[key] = ((int(ax), int(ay)), mcp in self.samples)
            if zone == "ogonek":
                stats[mcp] = [(s["anchor"][0] - self.foot_right(s["base"]), s["anchor"][1]) for s in data
                              if not s.get("outlier")]
                continue
            # offsets for estimation, per case
            if zone not in ("top", "bottom"):
                continue
            offs = defaultdict(list)
            for s in data:
                if s.get("outlier") or s["ctx"][2] == "alt":
                    continue  # the vertical caron of ď sits aside: not a habit of the regular caron
                c, b = self.center_x(s["base"], zone, s["base_cp"], self.center[zone])
                gap = s["anchor"][1] - b[3] if zone == "top" else b[1] - s["anchor"][1]
                dxo = s["anchor"][0] - c
                if it.get("op") == "mirror":
                    dxo = -dxo
                offs[case_of(s["base_cp"])].append((dxo, gap))
            stats[mcp] = offs
        # fallback gaps from every measured mark in the zone. The cedilla is joined to its letter by
        # design (ç: it cuts into the bowl, a negative gap): its gap is not a habit of other marks
        # below, which would then sit inside the letter (Golos: ọ o̤ o̱ took -20 and sat in o)
        allgap = defaultdict(list)
        for mcp, ss in self.samples.items():
            if mcp in JOINED_MARKS:
                continue
            for s in ss:
                zone = s["zone"]
                if zone not in ("top", "bottom") or s.get("outlier") or s["ctx"][2] == "alt":
                    continue
                c, b = self.zone_center(s["base"], zone, s["base_cp"])
                gap = s["anchor"][1] - b[3] if zone == "top" else b[1] - s["anchor"][1]
                if gap < 0:
                    continue  # the mark cuts into its letter there: a joint, not a gap
                allgap[(zone, case_of(s["base_cp"]))].append(gap)
        self.allgap = allgap
        self.estimated = defaultdict(int)
        for mcp in selected:
            zone = self.items[mcp]["zone"]
            if zone == "ogonek":
                # hangs from the right foot: the font's own offset if any ą ę į ų are composed,
                # otherwise a third of the ogonek's width in from the right edge, slightly up
                o = stats.get(mcp) or []
                x0, y0, x1, y1 = bbox(self.items[mcp]["shape"])
                dxo = statistics.median(v[0] for v in o) if o else -round((x1 - x0) * 0.35)
                dy = statistics.median(v[1] for v in o) if o else round((y1 - y0) * 0.1)
                for cp, n in letters:
                    if (mcp, n) not in res:
                        res[(mcp, n)] = ((int(round(self.foot_right(n) + dxo)), int(dy)), False)
                        self.estimated[mcp] += 1
                continue
            if zone not in ("top", "bottom"):
                continue
            for cp, n in letters:
                if (mcp, n) in res:
                    continue
                if not bbox(self.contours(n)):
                    continue  # a letter with no outline (Corpus: empty glyphs in the cmap): nothing to hang from
                dk = DOTTED.get(cp)
                if zone == "top" and dk and self.dotless.get(dk) and n != self.dotless[dk]:
                    continue  # ccmp swaps i (and its alternates) for dotless i before a top mark
                case = case_of(cp)
                # b d h k l: centred on the advance (Brill) or over the ascender stem (SF), see
                # self.tall; the gap and the mark's own shift are taken from capitals, which sit at
                # the same height
                tall = zone == "top" and self.tall_lower(n, cp)
                if tall:
                    case = "upper"
                o = stats[mcp].get(case) or stats[mcp].get("lower" if case == "upper" else "upper") or []
                dxo = statistics.median(v[0] for v in o) if o else 0
                # a sample where the mark cuts into its letter (Å of PT Sans: the ring sits on the apex
                # of A, -15) is a joint of that letter, not a gap: B̊ would get the ring inside B. Other
                # letters take the font's gap instead; the cedilla is joined by design and keeps it
                gaps = [v[1] for v in o if v[1] >= 0 or mcp in JOINED_MARKS]
                if gaps:
                    gap = statistics.median(gaps)
                else:
                    # no measured gap of this mark: other marks in the zone, the font's gap above
                    # letters, then a twelfth of the x-height
                    g = (allgap.get((zone, case)) or allgap.get((zone, "lower")) or allgap.get(("top", case))
                         or allgap.get(("top", "lower")) or [round(self.xh * 0.12)])
                    gap = statistics.median(g)
                c, b = self.axis_x(n, zone, cp)
                y = b[3] + gap if zone == "top" else b[1] - gap
                res[(mcp, n)] = ((int(round(c + dxo)), int(round(y))), False)
                self.estimated[mcp] += 1
        for mcp in selected:
            it = self.items[mcp]
            if it["status"] == "extend":
                # only the letters that need it; everything else stays as the font has it
                need = set(it.get("extend_glyphs", ()))
                for key in [k for k in res if k[0] == mcp and k[1] not in need]:
                    del res[key]
        self.apply_adjust(res, letters)
        return res

    def apply_adjust(self, res, letters):
        """Manual shifts from the page or a JSON file. Only estimated positions move: a measured
        one repeats a ready-made letter of the font and stays equal to it."""
        self.adjusted = set()
        if not self.adjust:
            return
        cps_of = defaultdict(list)
        for cp, n in letters:
            cps_of[n].append(cp)
        for key, ((x, y), exact) in list(res.items()):
            if exact:
                continue
            mcp, n = key
            zone = MARKS[mcp][1]
            cps = cps_of.get(n, [])
            # the axis: every estimated mark of the zone on this letter moves with it
            dx = self.axis_shift(n, zone, cps) if zone in ("top", "bottom") else 0
            dy = 0
            for r in self.adjust:
                if r.get("zone") or r["mark"] not in ("*", mcp):
                    continue
                if any(group_has(self, r["group"], cp, n) for cp in cps):
                    dx += r["dx"]
                    dy += r["dy"]
            if dx or dy:
                res[key] = ((x + dx, y + dy), False)
                self.adjusted.add(key)


# ---------------------------------------------------------------------------------------------
# Variable TrueType: a new mark is a composite of a glyph the font already varies (the accent the
# shape was taken from), so it follows every master by itself; anchors get deltas in GDEF
# ---------------------------------------------------------------------------------------------

def var_filter(an):
    """In a variable font a mark can be made only from a glyph of the font with exactly its outline
    (it becomes a composite of it); shapes cut out of a letter, mirrored or flipped have no
    variations to follow, so they are not offered."""
    an.variable = True
    an.synthetic = {k: v for k, v in an.synthetic.items() if k in an.synth_comp}
    for cp, it in an.items.items():
        # drafts and drawn shapes have no variations either: one outline, every master the same
        if any(x["id"].startswith("draft:") or x["id"] == "custom" for x in it.get("sources", [])):
            it["sources"] = [x for x in it["sources"] if not (x["id"].startswith("draft:") or x["id"] == "custom")]
            if not it["sources"]:
                it.pop("sources")
                it["note"] = "; ".join(n for n in it.get("note", "").split("; ") if n != L("есть черновики формы — выбери один и поправь"))
        if it["status"] not in ("as_is", "modified"):
            continue
        src = an.find_source(it.get("shape"), cp) if it["status"] == "as_is" else None
        if not src:
            it["status"] = "none"
            it["note"] = (L("вариативный шрифт: нет отдельного знака с этой формой, а форма, вынутая из буквы "
                          "или изменённая, не будет меняться по мастерам"))
            it.pop("sources", None)
            continue
        it["var_src"] = {None: src}
        for ctx, sh in list(it.get("variants", {}).items()):
            vs = an.find_source(sh, cp)
            if vs:
                it["var_src"][ctx] = vs
            else:
                del it["variants"][ctx]
        it["sources"] = [x for x in it.get("sources", []) if x["id"] == "auto" or x["id"].startswith("glyph:")]


def group_has(an, group, cp, n):
    if group == "all":
        return True
    if group in ("lower", "upper"):
        return case_of(cp) == group
    if group == "tall":
        return an.tall_lower(n, cp)
    if group in ("latn", "cyrl", "grek"):
        return script_of(cp) == group
    if group.startswith("cp:"):
        return cp == int(group[3:], 16)
    return False


def norm_adjust(adjust):
    """[{"mark": "0301" | "*", "group": "tall" | "cp:0062" | …, "dx": 10, "dy": 0}, …] → checked list.
    {"mark": "*", "zone": "top" | "bottom", "group": …, "dx": 10}: the letter's axis moved by hand,
    horizontally only; every estimated mark of the zone follows it, the bottom axis follows the top."""
    if not adjust:
        return []
    if isinstance(adjust, (str, bytes)):
        adjust = json.loads(adjust)
    if isinstance(adjust, dict):
        adjust = adjust.get("rules", [])
    out = []
    for r in adjust:
        m = r.get("mark", "*")
        mark = "*" if m in ("*", None, "") else (int(m, 16) if isinstance(m, str) else int(m))
        g = r.get("group", "all")
        if g not in GROUPS and not (isinstance(g, str) and g.startswith("cp:")):
            raise ValueError(L("Сдвиг: нет группы %r") % g)
        dx, dy = int(r.get("dx", 0)), int(r.get("dy", 0))
        zone = r.get("zone") or None
        if zone:
            if zone not in ("top", "bottom"):
                raise ValueError(L("Сдвиг: зона оси — top или bottom, а не %r") % zone)
            mark, dy = "*", 0
        if dx or dy:
            out.append(dict({"mark": mark, "group": g, "dx": dx, "dy": dy}, **({"zone": zone} if zone else {})))
    return out


def custom_shapes(adjust):
    """{"shapes": {"0309": [[[x, y, flag], …], …]}} of the shifts JSON → {mark cp: contours}. A flag is
    1 for a point on the curve, 0 for a quadratic control point, 2 for a cubic one."""
    if not adjust:
        return {}
    if isinstance(adjust, (str, bytes)):
        adjust = json.loads(adjust)
    if not isinstance(adjust, dict):
        return {}
    out = {}
    for k, contours in (adjust.get("shapes") or {}).items():
        cp = int(k, 16) if isinstance(k, str) else int(k)
        if cp not in MARKS:
            raise ValueError(L("Форма: U+%04X — не комбинируемая метка из каталога") % cp)
        sh = []
        for c in contours:
            if len(c) < 3:
                raise ValueError(L("Форма U+%04X: в контуре меньше трёх точек") % cp)
            pts = tuple((int(round(p[0])), int(round(p[1]))) for p in c)
            fl = tuple(int(p[2]) if len(p) > 2 else 1 for p in c)
            if any(f not in (0, 1, 2) for f in fl) or not any(f == 1 for f in fl):
                raise ValueError(L("Форма U+%04X: у точки флаг не 0, 1 или 2, или в контуре нет точки на кривой") % cp)
            sh.append((pts, fl))
        if sh:
            out[cp] = sh
    return out


def shape_json(shape):
    """Contours → the JSON of custom_shapes()."""
    return [[[x, y, f] for (x, y), f in zip(pts, fl)] for pts, fl in shape]


def unwrap(data):
    """WOFF / WOFF2 -> plain sfnt bytes and the flavor to pack the result back into (None for TTF/OTF).
    Everything in between works on the plain font, and the comparison with the source too."""
    if data[:4] == b"ttcf":
        raise Unsupported(L("Это коллекция шрифтов (.ttc / .otc): в одном файле несколько начертаний. "
                            "Пока берутся только отдельные файлы — вынь нужное начертание в .ttf или .otf."))
    if data[:4] not in (b"wOFF", b"wOF2"):
        return data, None
    t = TTFont(io.BytesIO(data))
    flavor = t.flavor
    t.flavor = None
    b = io.BytesIO()
    t.save(b)
    return b.getvalue(), flavor


def wrap(data, flavor):
    if not flavor:
        return data
    t = TTFont(io.BytesIO(data))
    t.flavor = flavor
    b = io.BytesIO()
    t.save(b)
    return b.getvalue()


def mark_coverage(font):
    """mark glyph -> base glyphs some mark-to-base lookup really attaches it to (a base record with an
    anchor for the mark's class), and the set of glyphs any mark-to-mark lookup already handles."""
    cov = defaultdict(set)
    mm = set()
    if "GPOS" not in font or not font["GPOS"].table.LookupList:
        return cov, mm
    for lk in font["GPOS"].table.LookupList.Lookup:
        for st in lk.SubTable:
            typ = lk.LookupType
            if typ == 9:
                typ, st = st.ExtensionLookupType, st.ExtSubTable
            if typ == 4:
                marks = st.MarkCoverage.glyphs
                bases = st.BaseCoverage.glyphs
                for mi, m in enumerate(marks):
                    k = st.MarkArray.MarkRecord[mi].Class
                    for bi, b in enumerate(bases):
                        if st.BaseArray.BaseRecord[bi].BaseAnchor[k] is not None:
                            cov[m].add(b)
            elif typ == 5:
                for m in st.MarkCoverage.glyphs:
                    cov[m].update(st.LigatureCoverage.glyphs)
            elif typ == 6:
                mm.update(st.Mark1Coverage.glyphs)
                mm.update(st.Mark2Coverage.glyphs)
    return cov, mm


def attached_marks(font):
    """Glyphs some mark-to-base or mark-to-ligature lookup already positions."""
    out = set()
    if "GPOS" not in font or not font["GPOS"].table.LookupList:
        return out
    for lk in font["GPOS"].table.LookupList.Lookup:
        for st in lk.SubTable:
            typ = lk.LookupType
            if typ == 9:
                typ, st = st.ExtensionLookupType, st.ExtSubTable
            if typ in (4, 5):
                out.update(st.MarkCoverage.glyphs)
    return out


def check_font(font):
    if "CFF2" in font:
        raise Unsupported(L("Вариативный OTF (CFF2). Пока поддерживаются статичные TTF и OTF и вариативные TTF."))
    if "glyf" not in font and "CFF " not in font:
        raise Unsupported(L("Нет ни glyf, ни CFF: это не шрифт с контурами."))
    if "CFF " in font and hasattr(font["CFF "].cff.topDictIndex[0], "FDArray"):
        raise Unsupported(L("OTF с CID-ключами (CJK) пока не поддерживается."))
    if "fvar" in font and "gvar" not in font:
        raise Unsupported(L("Вариативный шрифт без gvar — такой пока не поддерживается."))


def tall_letters(an):
    """Basic lowercase letters with an ascender: the ones the center/stem choice affects."""
    return "".join(c for c in "bdfhklt" + "бђћ" + "βδζθλξ" if ord(c) in an.cmap and an.tall_lower(an.cmap[ord(c)], ord(c)))


def shape_for_ctx(it, ctx):
    v = it.get("variants", {})
    for c in ctx_fallbacks(ctx):
        if c in v:
            return v[c]
    return it["shape"]


def plan_marks(e):
    """Every mark glyph of a plan entry: the mark, its new variants and the font's own forms."""
    return [g for g, _ in e["glyphs"].values()] + sorted(e.get("forms", {}))


def live_samples(an, marks):
    """Letter + mark pairs the font has no precomposed letter for: the only ones a browser cannot
    quietly swap for a ready-made glyph, so they show the marks themselves at work."""
    out = []
    lower = [c for c in "abcdefghklmnoprstuvwxyz" if ord(c) in an.cmap]
    upper = [c for c in "ABDEHKMNOPRSTUVWXZ" if ord(c) in an.cmap]
    cyr = [c for c in "аеиоуАЕИОУ" if ord(c) in an.cmap]
    for m in marks:
        row = []
        for pool in (lower, upper, cyr):
            k = 0
            for b in pool:
                seq = b + chr(m)
                nfc = unicodedata.normalize("NFC", seq)
                if len(nfc) == 1 and ord(nfc) in an.cmap:
                    continue
                row.append(seq)
                k += 1
                if k == 3:
                    break
        out.append({"cp": "%04X" % m, "text": " ".join(row)})
    return out


def stack_pairs(an):
    """(lower mark cp, upper mark cp) pairs the font already stacks in a precomposed letter."""
    out = set()
    for pname, inner_name, upper_cp, upper_ref in an.stack_samples:
        for lower_cp, (lref, zone, _) in (an.mark_ref_in.get(inner_name) or {}).items():
            if MARKS.get(upper_cp, (None, None))[1] == zone:
                out.add((lower_cp, upper_cp))
    return out


def preset_marks(items, preset):
    """Mark codepoints a preset selects in this font: only what is copied as is, except "all"."""
    p = next((p for p in PRESETS if p["id"] == preset), None)
    if p is None:
        raise ValueError(L("Нет пресета %r; есть: %s") % (preset, ", ".join(x["id"] for x in PRESETS)))
    out = []
    for cp, it in sorted(items.items()):
        st = it["status"]
        if p["marks"] == "all":
            ok = st in SELECTABLE
        elif p["marks"] == "as_is":
            ok = st in AS_IS
        else:
            ok = cp in p["marks"] and st in AS_IS
        if ok:
            out.append(cp)
    return out
