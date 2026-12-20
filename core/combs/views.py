"""Data for the page and the terminal: the report, the sheet, the Russian stress check."""
import io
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
from .analysis import *  # noqa: F401,F403
from .variable import *  # noqa: F401,F403
from .langdata import CLDR_VERSION, LANGUAGES


def report(an):
    """JSON-able description for the page."""
    items = []
    samples_lc = [c for c in "oane" if ord(c) in an.cmap][:2]
    samples_uc = [c for c in "OAEH" if ord(c) in an.cmap][:1]
    samples_cy = [c for c in "оеиО" if ord(c) in an.cmap][:1]
    selectable = [cp for cp, it in an.items.items() if it["status"] in SELECTABLE]
    anchors = an.anchors(selectable)
    asc = an.font["hhea"].ascent
    desc = an.font["hhea"].descent
    stacks = stack_pairs(an)
    live = {int(x["cp"], 16): x["text"] for x in live_samples(an, selectable)}
    for cp, it in sorted(an.items.items()):
        e = {"cp": cp, "hex": "%04X" % cp, "char": "◌" + chr(cp), "name": it["name"],
             "uname": unicodedata.name(chr(cp), ""),
             "zone": it["zone"], "status": it["status"], "source": it["source"], "note": it.get("note", ""),
             "variants": sorted(suffix_of(c) for c in it.get("variants", {}))}
        if it["status"] in SELECTABLE:
            exact = sum(1 for (m, b), (_, ex) in anchors.items() if m == cp and ex)
            est = sum(1 for (m, b), (_, ex) in anchors.items() if m == cp and not ex)
            e["anchors"] = {"exact": exact, "estimated": est}
            # mark-to-mark: which upper marks the font already stacks on this one (ấ = â + ́);
            # every other mark of the same zone gets an estimated position at build time
            if it["zone"] in ("top", "bottom"):
                e["stack"] = sorted(u for l, u in stacks if l == cp)
            e["live"] = live.get(cp, "")
            e["preview"] = preview(an, it, anchors, samples_lc + samples_uc + samples_cy, asc, desc)
            sh = it["shape"]
            e["glyph"] = {"d": svg_d(sh), "bbox": bbox(sh)}
            e["contours"] = shape_json(sh)  # for the shape editor
            e["sources"] = []
            for src in it.get("sources", []):
                tmp = dict(it, shape=src["shape"], variants=src["variants"])
                e["sources"].append({"id": src["id"], "label": src["label"], "status": src["status"],
                                     "contours": shape_json(src["shape"]),
                                     "preview": preview(an, tmp, anchors, samples_lc + samples_uc + samples_cy, asc, desc)})
        elif it.get("shape"):
            e["glyph"] = {"d": svg_d(it["shape"]), "bbox": bbox(it["shape"])}
        if it["status"] not in SELECTABLE and it.get("sources"):
            # drafts of a mark the font has nothing for: offered, not chosen
            e["sources"] = [{"id": src["id"], "label": src["label"], "status": src["status"], "preview": None,
                             "contours": shape_json(src["shape"]),
                             "glyph": {"d": svg_d(src["shape"]), "bbox": bbox(src["shape"])}} for src in it["sources"]]
        items.append(e)
    return {"version": VERSION, "font": font_facts(an), "items": items, "presets": [dict(p, title=L(p["title"]), about=L(p["about"])) for p in PRESETS],
            "warnings": an.warnings, "tall": an.tall, "center": an.center, "tall_letters": tall_letters(an), "ru_stress": ru_stress(an), "languages": languages(an)}


def preview(an, it, anchors, chars, asc, desc):
    x = 0
    paths = []
    top, bot = asc, desc
    for ch in chars:
        cp = ord(ch)
        n = an.cmap[cp]
        if it["zone"] == "top" and ch in "ij" and an.dotless.get(ch):
            n = an.dotless[ch]
        a = anchors.get((it["cp"], n))
        paths.append({"d": svg_d(an.contours(n), x, 0), "kind": "base"})
        bb = bbox(an.contours(n))
        if bb:
            top, bot = max(top, bb[3]), min(bot, bb[1])
        if a:
            sh = shape_for_ctx(it, an.ctx_for(cp, n, it["cp"]))
            paths.append({"d": svg_d(sh, x + a[0][0], a[0][1]), "kind": "exact" if a[1] else "estimated"})
            mb = bbox(sh)
            if mb:  # a tilde over Õ rises above the ascender: the picture must not cut it
                top, bot = max(top, mb[3] + a[0][1]), min(bot, mb[1] + a[0][1])
        x += an.advance(n)
    return {"w": x, "asc": top, "desc": bot, "paths": paths}


def font_facts(an):
    name = an.font["name"]
    fam = name.getDebugName(4) or name.getDebugName(1) or "?"
    gpos = an.font["GPOS"].table if "GPOS" in an.font else None
    return {"name": fam, "glyphs": len(an.order), "upm": an.upm,
            "tables": sorted(t for t in an.font.keys() if t != "GlyphOrder"),
            "gpos_features": sorted({r.FeatureTag for r in gpos.FeatureList.FeatureRecord}) if gpos and gpos.FeatureList else [],
            "has_kern_feature": bool(gpos and gpos.FeatureList and any(r.FeatureTag == "kern" for r in gpos.FeatureList.FeatureRecord)),
            "hinted": "fpgm" in an.font or "prep" in an.font}


# --------------------------------------------------------------------------------------------
# Entry points for the page and the terminal
# --------------------------------------------------------------------------------------------

def analyze_json(data, tall="center", adjust=None, choices=None):
    """choices: {mark: source id} picked on the page (a draft, a glyph of the font): the report shows
    the mark as it will be built."""
    _, an = analyze_bytes(data, tall, adjust)
    apply_choices(an, choices)
    return json.dumps(report(an), ensure_ascii=False)


def apply_choices(an, choices):
    if isinstance(choices, (str, bytes)):
        choices = json.loads(choices)
    for cp, sid in (choices or {}).items():
        if int(cp) in an.items and sid != "auto":
            an.choose(int(cp), sid)


# ---- the shape editor of the page ----

def glyph_shape_json(data, key):
    """Outlines of any glyph of the font, by character or glyph name, to start a mark from: the "?"
    for a hook, the comma for a horn. {"name", "contours", "bbox"} or {"error"}."""
    data, _ = unwrap(data)
    font = TTFont(io.BytesIO(data))
    cm = font.getBestCmap() or {}
    name = cm.get(ord(key)) if len(key) == 1 else (key if key in set(font.getGlyphOrder()) else None)
    if not name:
        return json.dumps({"error": L("В шрифте нет знака %s") % key}, ensure_ascii=False)
    sh = glyph_contours(font, name)
    if not sh:
        return json.dumps({"error": L("У знака %s нет контуров") % name}, ensure_ascii=False)
    return json.dumps({"name": name, "contours": shape_json(sh), "bbox": bbox(sh)}, ensure_ascii=False)


def shape_svg(contours):
    """Contours of the editor (JSON) → an SVG path, y up."""
    if isinstance(contours, (str, bytes)):
        contours = json.loads(contours)
    sh = [(tuple((int(round(p[0])), int(round(p[1]))) for p in c), tuple(int(p[2]) for p in c)) for c in contours if c]
    return svg_d(sh)


def shape_preview_json(data, mcp, contours, tall="center", adjust=None, choices=None):
    """The mark with a shape from the editor over a few letters, placed as the build would place it."""
    adj = json.loads(adjust) if isinstance(adjust, (str, bytes)) else (adjust or {})
    if isinstance(adj, list):
        adj = {"rules": adj}
    adj = dict(adj, shapes=dict(adj.get("shapes") or {}, **{"%04X" % int(mcp): json.loads(contours) if isinstance(contours, str) else contours}))
    _, an = analyze_bytes(data, tall, adj)
    apply_choices(an, {k: v for k, v in (json.loads(choices) if isinstance(choices, str) else (choices or {})).items() if int(k) != int(mcp)})
    it = an.items[int(mcp)]
    if it["status"] not in SELECTABLE:
        return json.dumps({"error": L("Эту метку из такой формы сделать нельзя")}, ensure_ascii=False)
    anchors = an.anchors([int(mcp)])
    chars = ([c for c in "oaeH" if ord(c) in an.cmap][:3] + [c for c in "Aо" if ord(c) in an.cmap][:2])
    return json.dumps({"preview": preview(an, it, anchors, chars, an.font["hhea"].ascent, an.font["hhea"].descent),
                       "estimated": sum(1 for (m, _), (_, ex) in anchors.items() if m == int(mcp))}, ensure_ascii=False)


def proof_json(data, selected, tall="center", adjust=None, choices=None, with_glyphs=True):
    """Every letter × every selected mark, for the proof sheet: where each mark lands and how
    the position was found (1 measured, 0 estimated, 2 estimated and shifted by hand)."""
    _, an = analyze_bytes(data, tall, adjust)
    for cp, sid in (choices or {}).items():
        if int(cp) in an.items and sid != "auto":
            an.choose(int(cp), sid)
    selected = [int(c) for c in selected if int(c) in an.items and an.items[int(c)]["status"] in SELECTABLE]
    A = an.anchors(selected)
    letters = [(cp, n) for cp, n in an.cmap.items()
               if script_of(cp) != "other" and unicodedata.category(chr(cp)).startswith("L") and an.contours(n)
               and (len(unicodedata.normalize("NFD", chr(cp))) == 1 or chr(cp) in "ёЁ")  # base letters, not Á or й; ё́ is Russian stress
               and cp not in (0xAA, 0xBA)]  # ª º are ordinal indicators, not bases
    seen = set()
    rows = []
    for cp, n in sorted(letters):
        if cp in seen:
            continue
        seen.add(cp)
        rows.append({"cp": cp, "ch": chr(cp), "name": n, "case": case_of(cp), "script": script_of(cp),
                     "tall": an.tall_lower(n, cp)})
    glyphs = {}
    marks = []
    cps_of = defaultdict(list)
    for cp, n in an.letters(alts=True):
        cps_of[n].append(cp)
    for mcp in selected:
        it = an.items[mcp]
        zone = it["zone"]
        shapes = {"": svg_d(it["shape"])}
        for ctx, sh in it.get("variants", {}).items():
            shapes[suffix_of(ctx)] = svg_d(sh)
        at = {}
        for r in rows:
            cp, n = r["cp"], r["name"]
            g = n
            dk = DOTTED.get(cp)
            if zone == "top" and dk and an.dotless.get(dk):
                g = an.dotless[dk]
            a = A.get((mcp, g))
            if not a or (r["ch"] in "ёЁ" and mcp not in (0x0300, 0x0301)):
                continue
            (x, y), exact = a
            ctx = an.ctx_for(cp, g, mcp)
            vk = next((suffix_of(c) for c in ctx_fallbacks(ctx) if c in it.get("variants", {})), "")
            axis = None
            if zone in ("top", "bottom"):
                x0, slope = an.axis_line(g, zone, cp)
                axis = [round(x0 + an.axis_shift(g, zone, cps_of.get(g) or [cp]), 1), round(slope, 4)]
            at[cp] = [g, x, y, 1 if exact else (2 if (mcp, g) in an.adjusted else 0), vk, 1 if in_languages(cp, mcp) else 0,
                      axis]
            glyphs.setdefault(g, None)
        marks.append({"cp": mcp, "hex": "%04X" % mcp, "char": "◌" + chr(mcp), "name": it["name"], "zone": zone,
                      "shapes": shapes, "at": at})
    adj = [dict(r, mark="*" if r["mark"] == "*" else "%04X" % r["mark"]) for r in an.adjust]
    out = {"letters": rows, "marks": marks, "groups": {k: L(v) for k, v in GROUPS.items()}, "adjust": adj,
           "asc": an.font["hhea"].ascent, "desc": an.font["hhea"].descent, "upm": an.upm}
    if with_glyphs:
        out["glyphs"] = {g: {"d": svg_d(an.contours(g)), "adv": an.advance(g)} for g in glyphs}
    return json.dumps(out, ensure_ascii=False)


def ru_stress(an):
    """Russian stress, as ParaType encodes it: U+0301 after each of the 20 vowels. Per vowel: how the
    font sets it now (from its tables, no shaper) and what a build with U+0301 would do, with the
    gap between mark and letter. None for a font without Cyrillic vowels.

    now:  attached (GPOS puts this mark on this letter) / unattached (the mark is there but nothing
          positions it on this letter: it stays where it is drawn) / no_mark / no_base
    plan: keep / add (new mark) / attach (anchors for the mark the font has) / none (nothing to make
          it from) / not_planned (the font attaches U+0301 elsewhere and the tool leaves it)"""
    if not any(ord(c) in an.cmap for c in RU_VOWELS):
        return None
    mcp = 0x0301
    it = an.items[mcp]
    st = it["status"]
    gm = an.cmap.get(mcp)
    cov = an.covered_any(gm) if gm else set()
    A = an.anchors([mcp]) if st in SELECTABLE else {}
    rows = []
    for ch in RU_VOWELS:
        cp = ord(ch)
        n = an.cmap.get(cp)
        r = {"ch": ch, "hex": "%04X" % cp, "case": case_of(cp)}
        rows.append(r)
        if not n:
            r["now"], r["plan"] = "no_base", "none"
            continue
        r["glyph"] = n
        r["now"] = "no_mark" if not gm else ("attached" if n in cov else "unattached")
        if r["now"] == "attached":
            r["plan"] = "keep"
        elif st in ("as_is", "modified"):
            r["plan"] = "add"
        elif st in ("attach", "extend"):
            r["plan"] = "attach"
        elif st == "present":
            r["plan"] = "not_planned"
        else:
            r["plan"] = "none"
        a = A.get((mcp, n))
        bb = bbox(an.contours(n))
        r["base"] = {"d": svg_d(an.contours(n)), "adv": an.advance(n)}
        if a and r["plan"] in ("add", "attach"):
            (x, y), exact = a
            sh = shape_for_ctx(it, an.ctx_for(cp, n, mcp))
            mb = bbox(sh)
            r["mark"] = {"d": svg_d(sh), "x": x, "y": y, "exact": bool(exact),
                         "adjusted": (mcp, n) in an.adjusted}
            if bb and mb:
                r["gap"] = mb[1] + y - bb[3]
    # a gap well below the others of the same case (ё: above the dots) is worth a look
    for case in ("lower", "upper"):
        gaps = [r["gap"] for r in rows if r["case"] == case and "gap" in r and r["ch"] not in "ёЁ"]
        if gaps:
            med = statistics.median(gaps)
            for r in rows:
                if r["case"] == case and "gap" in r:
                    r["tight"] = r["gap"] <= 0 or r["gap"] < med * 0.5
    g308 = an.cmap.get(0x0308)
    decomposed = {
        # е + ◌̈ + ◌́: HarfBuzz composes е + ◌̈ into ё when the font has ё; CoreText (macOS 26) takes
        # the whole cluster from another font when U+0308 is missing (checked on PT Sans), and composes
        # it like HarfBuzz once U+0308 is there
        "has_0308": bool(g308), "status_0308": an.items[0x0308]["status"],
        "has_yo": ord("ё") in an.cmap and ord("Ё") in an.cmap,
    }
    return {"mark": {"status": st, "glyph": gm, "advance": an.advance(gm) if gm else None,
                     "source": it["source"]},
            "grave": {"status": an.items[0x0300]["status"], "has": 0x0300 in an.cmap},
            "rows": rows, "decomposed": decomposed}


def languages(an):
    """Unicode CLDR languages (langdata.py) against this font: which letters it sets now, which need a
    mark the tool can add or attach, which it cannot set at all.

    A letter is there if the font has it as a character (á in the cmap: shapers compose a + ◌́ into it
    too). Otherwise it is written letter + marks: it works now if the font attaches every mark to that
    letter (GPOS), it can work after a build if each missing mark is one the tool can add or attach,
    and it is missing if the letter is not in the font or a mark is beyond the tool's catalogue."""
    out = []
    covered = {}

    def works(mcp, base):
        g = an.cmap.get(mcp)
        if not g:
            return False
        if g not in covered:
            covered[g] = an.covered_any(g)
        return base in covered[g]

    for lang in LANGUAGES:
        need, missing, via = set(), [], []
        letters = lang["letters"].split()
        have = 0
        for ch in letters:
            if len(ch) == 1 and ord(ch) in an.cmap:
                have += 1
                continue
            nfd = unicodedata.normalize("NFD", ch)
            base, marks = nfd[0], [ord(c) for c in nfd[1:]]
            bn = an.cmap.get(ord(base))
            if not bn or not marks:
                missing.append(ch)
                continue
            dk = DOTTED.get(ord(base))
            if dk and an.dotless.get(dk) and any(an.items.get(m, {}).get("zone") == "top" for m in marks):
                bn = an.dotless[dk]
            todo = [m for m in marks if not works(m, bn)]
            if not todo:
                have += 1
                continue
            if all(m in an.items and an.items[m]["status"] in SELECTABLE for m in todo):
                need.update(todo)
                via.append(ch)
            else:
                missing.append(ch)
        script = next((script_of(ord(c[0])) for c in letters if script_of(ord(c[0])) != "other"), "other")
        out.append({"tag": lang["tag"], "en": lang["en"], "ru": lang["ru"], "script": script,
                    "total": len(letters), "have": have, "need": sorted(need), "via": via, "missing": missing})
    return {"cldr": CLDR_VERSION, "list": out}
