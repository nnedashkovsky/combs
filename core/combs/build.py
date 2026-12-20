"""Adding the chosen marks to a copy of the font."""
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
from .layout import *  # noqa: F401,F403
from .glyphs import *  # noqa: F401,F403
from .verify import *  # noqa: F401,F403


def build(data, selected, kern_ignore_marks=False, an=None, choices=None, bump_version=False, tall="center",
          adjust=None, force_variants=None, center=None):
    """data: TTF bytes; selected: list of mark codepoints; an: the Analysis of the same bytes, if one
    was made already; center: a way of centring estimated anchors to keep (another master's
    Analysis.center). Returns (bytes, log dict)."""
    data, flavor = unwrap(data)
    if an is None:
        _, an = analyze_bytes(data, tall, adjust)  # analysis reads from its own copy; adjust may carry drawn shapes
    if tall not in TALL_MODES:
        raise ValueError("tall: %s" % " / ".join(TALL_MODES))
    an.tall = tall
    an.adjust = norm_adjust(adjust)
    if center:
        an.center_fixed = dict(center)
    for cp, sid in (choices or {}).items():
        cp = int(cp)
        if cp in an.items and sid != "auto" and not an.choose(cp, sid):
            raise ValueError(L("Для U+%04X нет источника %s") % (cp, sid))
    # The font that gets written is opened separately and only the tables we change are decompiled;
    # every other table is copied byte for byte (fontTools writes undecompiled tables raw).
    font = TTFont(io.BytesIO(data), recalcBBoxes=False)
    blockers = [t for t in DEPENDS_ON_GLYPH_COUNT if t in font]
    if blockers:
        raise ValueError(L("В шрифте есть таблицы, которые перечисляют каждый знак и не дописываются: %s. "
                         "Такие шрифты пока не поддерживаются.") % ", ".join(blockers))
    for t in TOUCHED:
        if t in font:
            font[t]  # decompile before the glyph order changes
    head_flags = font["head"].flags
    if bump_version:
        font["name"]
    vtt = [t for t in VTT_SOURCES if t in font]
    selected = [cp for cp in selected if cp in an.items and an.items[cp]["status"] in SELECTABLE]
    if not selected:
        raise ValueError(L("Ничего не выбрано."))
    log = []
    is_cff = "CFF " in font
    glyf = font["glyf"] if not is_cff else None
    if is_cff:
        font["CFF "].cff.topDictIndex[0].CharStrings  # decompile before the glyph order changes
    hmtx = font["hmtx"]
    base_order = list(font.getGlyphOrder())  # a copy: in a CFF font the glyph order is the charset itself
    existing = set(base_order)
    new_names = []
    anchors = an.anchors(selected)
    plan = []
    mark_shapes = {}  # glyph name -> (shape as placed, zone, mark cp)
    hinted = "fpgm" in font or "prep" in font or "cvt " in font
    hint_from = {}  # new mark -> hinted glyph whose instructions it got
    var_mark_src = {}  # variable font: new mark -> (glyph it is a composite of, dx, dy)
    for cp in selected:
        it = an.items[cp]
        zone = it["zone"]
        entry = {"cp": cp, "zone": zone, "glyphs": {}}
        variants = [(None, it["shape"])] + sorted(it.get("variants", {}).items())
        if force_variants is not None and cp in force_variants:
            # masters of one designspace: the forms the default master has, in every master, so the
            # glyph sets match; a form this master would not make is its own mark shape
            want = set(force_variants[cp])
            have = {suffix_of(c): (c, sh) for c, sh in variants[1:]}
            ctxs = {suffix_of((s_, c_, g_)): (s_, c_, g_) for s_ in SCRIPT_SUFFIX for c_ in ("lower", "upper")
                    for g_ in ("",) + tuple(GROUP_BASES)}
            variants = [variants[0]] + sorted(have[x] if x in have else (ctxs[x], it["shape"]) for x in want if x in have or x in ctxs)
        if it["status"] in ("attach", "extend"):
            gn = it["existing"]
            rx, ry = it["existing_ref"]
            entry["glyphs"][None] = (gn, (rx, ry))
            entry["attach"] = True
            mark_shapes[gn] = (an.contours(gn), zone, cp, None)
            variants = variants[1:]
            var_mark_src[gn] = (gn, 0, 0)
            if it["status"] == "extend":
                # the font already decides which form of this mark goes where: no ccmp variants
                entry["extend"] = True
                variants = []
            else:
                # forms the font swaps this mark for by itself (uniF401 over capitals in PT Sans):
                # its own GSUB runs before ours, so our variants would never show. The forms get
                # anchors of their own, each from its own drawing, and the Mark class in GDEF.
                forms = {}
                # a glyph with a code of its own is a character, not a form (Kudry swaps acutecomb
                # for the spacing grave in some context; making it a Mark would zero the width of `).
                # Private use codes are the exception: uniF401 is the capital acute in PT fonts.
                own = {n for c, n in an.cmap.items() if not 0xE000 <= c <= 0xF8FF}
                for f in sorted(an.mark_forms(gn) - {gn} - own):
                    fs = an.contours(f) if f in existing else None
                    if fs and f not in an.attached:
                        forms[f] = ref_point(fs, zone)
                        var_mark_src[f] = (f, 0, 0)
                if forms:
                    entry["forms"] = forms
                    variants = []
        for ctx, sh in variants:
            suffix = "" if ctx is None else suffix_of(ctx)
            gn = unique_name(existing, "uni%04X%s" % (cp, suffix))
            hs = an.hint_source(sh, cp) if hinted else None
            if hs:
                # same outline in the same place as the hinted glyph: its instructions work unchanged
                x, y = hs[1], hs[2]
            else:
                x, y = mark_glyph_layout(an, sh, zone)
            vsrc = it.get("var_src", {}).get(ctx) if getattr(an, "variable", False) else None
            if vsrc:
                from fontTools.ttLib.tables._g_l_y_f import GlyphComponent
                src, x, y = vsrc  # the composite keeps the source glyph where it is drawn
                placed = shift(sh, x, y)
                g = Glyph()
                g.numberOfContours = -1
                c = GlyphComponent()
                c.glyphName, c.x, c.y, c.flags = src, 0, 0, 0x0002 | 0x0004
                g.components = [c]
                b = bbox(placed)
                g.xMin, g.yMin, g.xMax, g.yMax = b
                glyf.glyphs[gn] = g
                hmtx.metrics[gn] = (0, b[0])
                font["gvar"].variations[gn] = []
                new_names.append(gn)
                entry["glyphs"][ctx] = (gn, (x, y))
                mark_shapes[gn] = (placed, zone, cp, ctx)
                var_mark_src[gn] = (src, 0, 0)
                continue
            placed = shift(sh, x, y)
            if is_cff:
                add_cff_glyph(font, gn, placed)
                b = bbox(placed)
                hmtx.metrics[gn] = (0, b[0] if b else 0)
                new_names.append(gn)
                entry["glyphs"][ctx] = (gn, (x, y))
                mark_shapes[gn] = (placed, zone, cp, ctx)
                continue
            g = make_glyph(placed, glyf)
            if hs:
                g.program = ttProgram.Program()
                # read from the analysis' own copy: touching the glyph in the output font would make
                # fontTools recompile it and the old glyph would no longer be byte for byte the same
                g.program.fromBytecode(an.font["glyf"][hs[0]].program.getBytecode())
                hint_from[gn] = hs[0]
            glyf.glyphs[gn] = g
            hmtx.metrics[gn] = (0, g.xMin if g.numberOfContours else 0)
            new_names.append(gn)
            entry["glyphs"][ctx] = (gn, (x, y))
            mark_shapes[gn] = (placed, zone, cp, ctx)
        plan.append(entry)
    if hinted:
        made = [n for n in new_names]
        if hint_from:
            log.append(L("хинты перенесены на %d из %d новых меток: %s — те же контуры и положение, что у знака шрифта, "
                       "программа скопирована как есть") % (len(hint_from), len(made),
                                                           ", ".join("%s ← %s" % kv for kv in sorted(hint_from.items()))))
        rest = [n for n in made if n not in hint_from and n not in var_mark_src]
        if var_mark_src and getattr(an, "variable", False):
            log.append(L("хинты: составные метки вариативного шрифта используют хинты знаков, на которые ссылаются"))
        if rest:
            log.append(L("без хинтов: %s — в шрифте нет хинтованного знака с точно такими контурами "
                       "(форма изменена, собрана из частей или вынута из составного знака)") % ", ".join(rest))
    attached_now = [e["glyphs"][None][0] for e in plan if e.get("attach") and not e.get("extend")]
    extended_now = [e["glyphs"][None][0] for e in plan if e.get("extend")]
    if extended_now:
        log.append(L("докреплены к остальным буквам метки, которые крепились не ко всем: %s "
                   "(старые крепления, рисунок и ширина не менялись)") % ", ".join(extended_now))
    if attached_now:
        log.append(L("якоря и позиционирование для меток, которые уже были, но ни к чему не крепились: %s "
                   "(рисунок и ширина не менялись)") % ", ".join(attached_now))
    forms_now = [f for e in plan for f in sorted(e.get("forms", {}))]
    if forms_now:
        log.append(L("свои формы этих меток, которые шрифт подставляет сам, тоже получили якоря и класс Mark: %s "
                   "(свои ccmp-варианты не добавлялись)") % ", ".join(forms_now))
    # dotless i/j made from i/j, when the font has none and a top mark is added
    synth_added = []
    hvar_same = {}  # new glyph -> glyph whose width variations it takes
    if any(e["zone"] == "top" for e in plan):
        for name, src in an.synthetic.items():
            if is_cff:
                add_cff_glyph(font, name, an.contours(name))
                b = bbox(an.contours(name))
                hmtx.metrics[name] = (hmtx[src][0], b[0] if b else 0)
                new_names.append(name)
                synth_added.append(name)
                log.append(L("добавлен %s без юникода — контуры %s без точки, для ccmp (%s + верхняя метка)") % (
                    name, src, src))
                continue
            keep = an.synth_comp.get(name)
            if keep is not None:
                # variable font: í without its accent component; offsets, width and variations as in í.
                # Read from the analysis' copy so that i in the output stays byte for byte the same
                import copy
                from fontTools.ttLib.tables.TupleVariation import TupleVariation
                gi = an.font["glyf"][src]
                g = Glyph()
                g.numberOfContours = -1
                g.components = [copy.deepcopy(gi.components[ix]) for ix in keep]
                b = bbox(an.contours(name))
                g.xMin, g.yMin, g.xMax, g.yMax = b
                glyf.glyphs[name] = g
                hmtx.metrics[name] = (hmtx[src][0], g.xMin)
                n_c = len(gi.components)
                pick = list(keep) + list(range(n_c, n_c + 4))  # kept components + 4 phantom points
                font["gvar"].variations[name] = [
                    TupleVariation(dict(tv.axes), [tv.coordinates[ix] for ix in pick])
                    for tv in an.font["gvar"].variations.get(src, [])]
                hvar_same[name] = src
                new_names.append(name)
                synth_added.append(name)
                log.append(L("добавлен %s без юникода — %s без акцента (составной, как в шрифте), для ccmp (%s + верхняя метка)") % (
                    name, src, "i" if name.startswith("dotlessi") else "j"))
                continue
            g = make_glyph(an.contours(name), glyf)
            glyf.glyphs[name] = g
            hmtx.metrics[name] = (hmtx[src][0], g.xMin)
            new_names.append(name)
            synth_added.append(name)
            log.append(L("добавлен %s без юникода — контуры %s без точки, для ccmp (%s + верхняя метка)") % (
                name, src, src))
    order = base_order + new_names
    font.setGlyphOrder(order)
    if glyf is not None:
        glyf.glyphOrder = order
    if "vmtx" in font:
        vh = font["vhea"].advanceHeightMax if "vhea" in font else an.upm
        for gn in new_names:
            font["vmtx"].metrics[gn] = (vh, 0)
    if new_names:
        log.append(L("glyf/hmtx: +%d знаков в конце списка (ширина 0): %s") % (len(new_names), ", ".join(new_names)))
    # cmap
    n_sub = 0
    for t in font["cmap"].tables:
        if t.isUnicode() and t.format in (4, 12):
            for e in plan:
                if not e.get("attach"):
                    t.cmap[e["cp"]] = e["glyphs"][None][0]
            n_sub += 1
    log.append(L("cmap: +%d юникодов в %d подтаблицах") % (sum(1 for e in plan if not e.get("attach")), n_sub))
    # mark-to-mark
    mkmk = defaultdict(list)
    top_new = [(gn, v) for gn, v in mark_shapes.items() if v[1] in ("top", "bottom")]
    measured = mkmk_measured(an, plan)
    lower_gap = statistics.median(an.allgap.get(("top", "lower")) or [round(an.xh * 0.12)])
    top_new = [(gn, v) for gn, v in top_new if gn not in an.mkmk_glyphs]
    for gn, (sh, zone, cp, ctx) in top_new:
        b = bbox(sh)
        for e in plan:
            if e["zone"] != zone or any(g in an.mkmk_glyphs for g, _ in e["glyphs"].values()):
                continue
            key = (gn, e["cp"])
            if key in measured:
                mkmk[gn].append((e["cp"],) + measured[key])
                continue
            gap = max(10, round(lower_gap * 0.6))
            cx = (b[0] + b[2]) // 2
            y = b[3] + gap if zone == "top" else b[1] - gap
            mkmk[gn].append((e["cp"], cx, y))
    # GDEF
    gdef_log = update_gdef(font, an, [g for e in plan for g in plan_marks(e)], synth_added)
    log.append(gdef_log)
    # features via feaLib on a scratch font with the same glyph order, then merged
    from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
    lss = langsystems(font, an)
    fea = build_fea(an, plan, anchors, mkmk, lss)
    # A font that kerns only through the old `kern` table and gets a GPOS from us: Windows
    # (DirectWrite) reads `kern` only when there is no GPOS, so the same pairs are copied into a GPOS
    # `kern` feature. The old table stays for programs that read only it (Word on older systems).
    kern_pairs = legacy_kern_pairs(an.font)
    if kern_pairs:
        rows = "\n".join("        pos %s %s %d;" % (fea_name(l), fea_name(r), v) for (l, r), v in sorted(kern_pairs.items()))
        fea += "feature kern {\n    lookup combs_kern {\n%s\n    } combs_kern;\n} kern;\n" % rows
        log.append(L("kern: в шрифте кернинг только в старой таблице kern — %d пар скопированы в GPOS (фича kern), "
                   "чтобы Windows не потерял кернинг; таблица kern оставлена как была") % len(kern_pairs))
    # Feature syntax cannot spell every glyph name (fontTools calls a duplicate "Ohm#1", and # starts
    # a comment). The tables are compiled on a scratch font with safe aliases; compiled tables hold
    # glyph ids, so decompiling them against the real font brings the real names back.
    import re
    ok_name = re.compile(r"^[A-Za-z_.][A-Za-z0-9_.\-]{0,62}$")
    alias = {}
    for i, n in enumerate(order):
        alias[n] = n if ok_name.match(n) else "cmbs_g%05d" % i
    fea_names = fea.replace(NAME_END, "")  # with the real glyph names: what a UFO source gets
    fea = re.sub(r"\\([^\x01]*)\x01", lambda m: "\\" + alias.get(m.group(1), m.group(1)), fea)
    tmp = TTFont()
    tmp.setGlyphOrder([alias[n] for n in order])
    try:
        addOpenTypeFeaturesFromString(tmp, fea, tables=["GSUB", "GPOS"])
    except Exception as e:  # show the offending line: generated code, so it is our bug
        import re
        m = re.search(r":(\d+):\d+:", str(e))
        line = fea.split("\n")[int(m.group(1)) - 1] if m else ""
        raise ValueError(L("Ошибка в сгенерированных фичах: %s\n%s") % (e, line[:300]))
    for tag in ("GSUB", "GPOS"):
        if tag in tmp:
            blob = tmp[tag].compile(tmp)
            t = newTable(tag)
            t.decompile(blob, font)
            tmp[tag] = t
    merge_layout(font, tmp, "GSUB", log)
    n_before = len(font["GPOS"].table.LookupList.Lookup) if "GPOS" in font and font["GPOS"].table.LookupList else 0
    merge_layout(font, tmp, "GPOS", log)
    if getattr(an, "variable", False):
        masters = master_analyses(data, an.font, an.tall, adjust, choices, an.center)
        nv, nm = vary_anchors(font, font["GPOS"].table.LookupList.Lookup[n_before:], plan, anchors, masters, selected,
                              var_mark_src)
        hvar_extend(font, new_names, hvar_same)
        log.append(L("вариативный шрифт, мастеров: %d; новые метки — составные знаки из %s, поэтому меняются по мастерам "
                   "вместе с ними; якоря посчитаны в каждом мастере, %d координат меняются (дельты в GDEF); "
                   "метка над меткой — по основному мастеру") % (
                       nm, ", ".join(sorted({v[0] for k, v in var_mark_src.items() if k != v[0]})) or "—", nv))
    if kern_ignore_marks:
        log.append(kern_flags(font))
    # OS/2 unicode ranges: only add bits
    if "OS/2" in font:
        os2 = font["OS/2"]
        before = os2.getUnicodeRanges()
        # only the bit for what was added (6 = Combining Diacritical Marks); the font's own
        # choice for every other range stays as it was
        bits = before | {6}
        os2.setUnicodeRanges(bits)
        if bits != before:
            log.append(L("OS/2: добавлены биты диапазонов юникода %s") % sorted(bits - before))
    dropped = []
    for t in ("DSIG", "hdmx", "LTSH"):
        if t in font:
            del font[t]
            dropped.append(t)
    if vtt:
        log.append(L("оставлены как были: %s — исходники хинтинга VTT; при отрисовке не используются, "
                   "но новых знаков в них нет: если открывать шрифт в VTT, их надо пересобрать") % ", ".join(vtt))
    why = {"DSIG": L("DSIG — цифровая подпись, после любой правки недействительна"),
           "hdmx": L("hdmx — посимвольные ширины для растра, без записей для новых знаков; необязательная"),
           "LTSH": L("LTSH — посимвольная таблица растра, без записей для новых знаков; необязательная")}
    for t in dropped:
        log.append(L("удалена ") + why[t])
    if an.adjust:
        log.append(L("ручные сдвиги: правил %d, сдвинуто положений %d (только посчитанные; снятые с готовых букв не трогаются)")
                   % (len(an.adjust), len(an.adjusted)))
    if bump_version:
        log.append(bump_font_version(font))
    extend_metrics(font, new_names)
    buf = io.BytesIO()
    font.save(buf)
    out = buf.getvalue()
    # fontTools may flip head.flags when glyf changes: put it back
    chk = TTFont(io.BytesIO(out))
    if chk["head"].flags != head_flags:
        chk["head"].flags = head_flags
        buf = io.BytesIO()
        chk.save(buf)
        out = buf.getvalue()
    verify = verify_output(data, out, plan, ["name"] if bump_version else [])
    if hint_from:
        # by glyph index: a font with post format 3 keeps no glyph names, and read back the new glyphs
        # are named differently (Arial Unicode: uni0300.grek comes back as glyph50380)
        back = TTFont(io.BytesIO(out))
        gg, bo = back["glyf"], back.getGlyphOrder()
        gid = {g: i for i, g in enumerate(font.getGlyphOrder())}
        okh = all(gg[bo[gid[n]]].program.getBytecode() == gg[bo[gid[src]]].program.getBytecode()
                  for n, src in hint_from.items())
        verify["checks"].append({"ok": okh, "text": L("хинты новых меток совпадают с хинтами исходных знаков (%d)") % len(hint_from)})
        verify["ok"] = verify["ok"] and okh
    if flavor:
        out = wrap(out, flavor)
        back, _ = unwrap(out)
        same = TTFont(io.BytesIO(back))["maxp"].numGlyphs == TTFont(io.BytesIO(data))["maxp"].numGlyphs + len(new_names)
        verify["checks"].append({"ok": same, "text": L("упакован обратно в %s и читается (%d КБ)") % (flavor.upper(), len(out) // 1024)})
        verify["ok"] = verify["ok"] and same
        log.append(L("формат: %s на входе — %s на выходе; сверка выше — на распакованном шрифте") % (flavor.upper(), flavor.upper()))
    return out, {"log": log, "fea": fea, "verify": verify, "new_glyphs": new_names, "center": dict(an.center), "hint_from": hint_from,
                 "estimated": dict(an.estimated),
                 "exact": sum(1 for _, ex in anchors.values() if ex), "samples": live_samples(an, [e["cp"] for e in plan]),
                 "conflicts": {"%04X" % k: "".join(v) for k, v in an.conflicts.items() if v},
                 # the same decisions as anchors, for a UFO source (see ufo.py): where each mark glyph
                 # attaches, where each letter takes each mark, where marks take marks
                 "ufo": {"marks": {g: [e["zone"], a[0], a[1], e["cp"]] for e in plan
                                   for g, a in list(e["glyphs"].values()) + sorted(e.get("forms", {}).items())},
                         "bases": [[base, an.items[m]["zone"], x, y, bool(ex), m] for (m, base), ((x, y), ex) in sorted(anchors.items())],
                         "mkmk": {g: [[m, x, y] for m, x, y in v] for g, v in mkmk.items()},
                         "fea": fea_names}}


def build_json(data, selected, kern_ignore_marks=False, choices=None, bump_version=False, tall="center",
               adjust=None):
    out, info = build(data, selected, kern_ignore_marks, choices=choices, bump_version=bump_version, tall=tall,
                      adjust=adjust)
    return out, json.dumps(info, ensure_ascii=False)
