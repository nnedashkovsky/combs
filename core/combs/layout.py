"""OpenType tables: the feature code for ccmp/mark/mkmk, merging it into GSUB/GPOS, GDEF, kern."""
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


# ---- layout ----

def langsystems(font, an):
    pairs = []
    for tag in ("GSUB", "GPOS"):
        if tag in font and font[tag].table.ScriptList:
            for sr in font[tag].table.ScriptList.ScriptRecord:
                if sr.Script.DefaultLangSys is not None:
                    pairs.append((sr.ScriptTag, "dflt"))
                for lr in sr.Script.LangSysRecord:
                    pairs.append((sr.ScriptTag, lr.LangSysTag.strip()))
    if not pairs:
        scripts = {script_of(cp) for cp in an.cmap if unicodedata.category(chr(cp)).startswith("L")} - {"other"}
        pairs = [("DFLT", "dflt"), ("latn", "dflt")] + [(s, "dflt") for s in ("cyrl", "grek") if s in scripts]
    seen = []
    for p in pairs:
        if p not in seen:
            seen.append(p)
    # feaLib wants DFLT first
    seen.sort(key=lambda p: (p[0] != "DFLT", ))
    return seen


# Every glyph name goes into the feature code as \name followed by an end mark: a name may hold
# characters feature syntax uses (Courier New Italic: "uni1E96;"), so build() can find where each one
# ends and swap it for a safe alias, or drop the mark for the real-name copy a UFO gets.
NAME_END = "\x01"


def fea_name(n):
    return "\\" + n + NAME_END


def fea_glyphs(names):
    return "[" + " ".join(fea_name(n) for n in names) + "]"


def build_fea(an, plan, anchors, mkmk, lss):
    """plan: list of dicts {cp, zone, glyphs: {ctx_or_None: (glyphname, anchor)}}"""
    lines = []
    for s, l in lss:
        lines.append("languagesystem %s %s;" % (s, l))
    # mark classes
    for p in plan:
        for gn, (ax, ay) in list(p["glyphs"].values()) + sorted(p.get("forms", {}).items()):
            lines.append("markClass %s <anchor %d %d> @M_%04X;" % (fea_name(gn), ax, ay, p["cp"]))
    # GSUB: dotless i/j, context variants
    gsub = []
    top_marks = [g for p in plan if p["zone"] == "top" for g, _ in p["glyphs"].values()]
    if top_marks:
        for cp, ch in sorted(DOTTED.items()):
            dl = an.dotless.get(ch)
            if dl and an.cmap.get(cp) and an.cmap[cp] != dl:
                # a mark the font already attaches to this dotted letter keeps its own way (ї = ї in a client font)
                tml = [g for p in plan if p["zone"] == "top" for g, _ in p["glyphs"].values()
                       if not (p.get("extend") and an.cmap[cp] in an.covered_any(g))]
                if tml:
                    # i and the forms GSUB swaps it for before ccmp runs (i.ss02 by calt)
                    src = [an.cmap[cp]] + [g for g in an.alternates().get(an.cmap[cp], ()) if g != dl]
                    gsub.append("    sub %s' %s by %s;" % (fea_glyphs(src), fea_glyphs(tml), fea_name(dl)))
    variant_lookups = []
    all_marks = [g for p in plan for g, _ in p["glyphs"].values()]
    # specific contexts first: comma group, then other scripts, then the generic Latin ones, which
    # also cover capitals of scripts that have no variant of their own
    ctxs = sorted({k for p in plan for k in p["glyphs"] if k is not None},
                  key=lambda c: (not c[2], c[0] == "latn", c))
    letters = an.letters(alts=True)
    latin_glyphs = {n for cp, n in letters if script_of(cp) == "latn"}
    tall_rules, rules, group_rules = [], [], []
    for ctx in ctxs:
        src = [p["glyphs"][None][0] for p in plan if ctx in p["glyphs"]]
        dst = [p["glyphs"][ctx][0] for p in plan if ctx in p["glyphs"]]
        lname = "combs_" + "_".join(x for x in ctx if x)
        variant_lookups.append("lookup %s {\n    sub %s by %s;\n} %s;" % (lname, fea_glyphs(src), fea_glyphs(dst), lname))
        bases = [n for cp, n in letters
                 if case_of(cp) == ctx[1]
                 and (ctx[0] == "latn" or n not in latin_glyphs)
                 and (ctx[0] == "latn" or script_of(cp) == ctx[0])
                 and (not ctx[2] or chr(cp) in GROUP_BASES[ctx[2]])]
        if bases:
            b = fea_glyphs(sorted(set(bases)))
            target = group_rules if ctx[2] else rules
            target.append("    sub %s %s' lookup %s;" % (b, fea_glyphs(src), lname))
            target.append("    sub %s %s %s' lookup %s;" % (b, fea_glyphs(all_marks), fea_glyphs(src), lname))
        # b d h k l: top marks only, in the capital form
        if ctx[1] == "upper" and not ctx[2]:
            src_top = [p["glyphs"][None][0] for p in plan if ctx in p["glyphs"] and p["zone"] == "top"]
            tall = [n for cp, n in letters if an.tall_lower(n, cp) and case_of(cp) == "lower"
                    and (ctx[0] == "latn" or n not in latin_glyphs)
                    and (ctx[0] == "latn" or script_of(cp) == ctx[0])]
            if src_top and tall:
                tb = fea_glyphs(sorted(set(tall)))
                tall_rules.append("    sub %s %s' lookup %s;" % (tb, fea_glyphs(src_top), lname))
    # groups first (ď: vertical caron), then b d h k l (capital form), then the rest
    gsub.extend(group_rules + tall_rules + rules)
    if gsub:
        lines.extend(variant_lookups)
        lines.append("feature ccmp {\n    lookup combs_ccmp {\n" + "\n".join(gsub) + "\n    } combs_ccmp;\n} ccmp;")
    # GPOS mark
    by_base = defaultdict(list)
    for (mcp, base), ((x, y), _) in sorted(anchors.items()):
        by_base[base].append((mcp, x, y))
    mk = []
    for base in sorted(by_base):
        parts = " ".join("<anchor %d %d> mark @M_%04X" % (x, y, mcp) for mcp, x, y in by_base[base])
        mk.append("    pos base %s %s;" % (fea_name(base), parts))
    lines.append("feature mark {\n    lookup combs_mark {\n" + "\n".join(mk) + "\n    } combs_mark;\n} mark;")
    if mkmk:
        mm = []
        for g in sorted(mkmk):
            parts = " ".join("<anchor %d %d> mark @M_%04X" % (x, y, mcp) for mcp, x, y in mkmk[g])
            mm.append("    pos mark %s %s;" % (fea_name(g), parts))
        lines.append("feature mkmk {\n    lookup combs_mkmk {\n" + "\n".join(mm) + "\n    } combs_mkmk;\n} mkmk;")
    return "\n".join(lines) + "\n"


def walk_lookup_indices(obj, off, seen):
    if id(obj) in seen:
        return
    seen.add(id(obj))
    if isinstance(obj, list):
        for v in obj:
            walk_lookup_indices(v, off, seen)
        return
    if not hasattr(obj, "__dict__"):
        return
    for k, v in list(vars(obj).items()):
        if k == "LookupListIndex" and isinstance(v, int):
            setattr(obj, k, v + off)
        elif isinstance(v, (list, ot.BaseTable)) or hasattr(v, "__dict__"):
            walk_lookup_indices(v, off, seen)


def merge_layout(font, tmp, tag, log):
    src = tmp[tag].table if tag in tmp else None
    if src is None or not src.LookupList or not src.LookupList.Lookup:
        return
    if tag not in font:
        font[tag] = tmp[tag]
        log.append(L("%s: создана таблица (%d lookup)") % (tag, len(src.LookupList.Lookup)))
        return
    dst = font[tag].table
    if dst.LookupList is None:
        dst.LookupList = ot.LookupList()
        dst.LookupList.Lookup = []
    if dst.FeatureList is None:
        dst.FeatureList = ot.FeatureList()
        dst.FeatureList.FeatureRecord = []
    off = len(dst.LookupList.Lookup)
    for lk in src.LookupList.Lookup:
        walk_lookup_indices(lk, off, set())
        dst.LookupList.Lookup.append(lk)
    dst.LookupList.LookupCount = len(dst.LookupList.Lookup)
    # our features: tag -> lookup indices (already offset)
    ours = defaultdict(list)
    for fr in src.FeatureList.FeatureRecord:
        for li in fr.Feature.LookupListIndex:
            v = li + off
            if v not in ours[fr.FeatureTag]:
                ours[fr.FeatureTag].append(v)
    extended = set()
    new_feature_for_tag = {}
    added_to = []

    def langsyses():
        if dst.ScriptList is None:
            return
        for sr in dst.ScriptList.ScriptRecord:
            if sr.Script.DefaultLangSys is not None:
                yield sr.ScriptTag, "dflt", sr.Script.DefaultLangSys
            for lr in sr.Script.LangSysRecord:
                yield sr.ScriptTag, lr.LangSysTag, lr.LangSys

    if not list(langsyses()):
        base = len(dst.FeatureList.FeatureRecord)
        for fr in src.FeatureList.FeatureRecord:
            fr.Feature.LookupListIndex = [i + off for i in fr.Feature.LookupListIndex]
            dst.FeatureList.FeatureRecord.append(fr)
        dst.ScriptList = src.ScriptList
        for sr in dst.ScriptList.ScriptRecord:
            for ls in [sr.Script.DefaultLangSys] + [lr.LangSys for lr in sr.Script.LangSysRecord]:
                if ls is not None:
                    ls.FeatureIndex = [i + base for i in ls.FeatureIndex]
                    added_to.append(sr.ScriptTag)
    # A font whose tables name only other scripts (Arial Unicode: arab, deva, hani…, no DFLT, no latn)
    # gets our features nowhere a Latin, Cyrillic or Greek letter is set: engines look for the text's
    # script, then DFLT, then latn, and find none. Such scripts are added, holding only our features.
    # Not when the font has DFLT or latn: punctuation and other common characters are set with latn
    # when there is no DFLT, and a DFLT of ours would take their kerning away (PT Sans: soft hyphen).
    have = {sr.ScriptTag for sr in dst.ScriptList.ScriptRecord} if dst.ScriptList is not None else set()
    if have and not have & {"DFLT", "latn"}:
        cmap = font.getBestCmap() or {}
        letters = {script_of(cp) for cp in cmap if unicodedata.category(chr(cp)).startswith("L")}
        want = ([] if "DFLT" in have else ["DFLT"]) + [t for t in ("latn", "cyrl", "grek") if t in letters and t not in have]
        if "DFLT" in want:
            for t in want:
                sr = ot.ScriptRecord()
                sr.ScriptTag = t
                sr.Script = ot.Script()
                sr.Script.DefaultLangSys = ot.LangSys()
                sr.Script.DefaultLangSys.LookupOrder = None
                sr.Script.DefaultLangSys.ReqFeatureIndex = 0xFFFF
                sr.Script.DefaultLangSys.FeatureIndex = []
                sr.Script.DefaultLangSys.FeatureCount = 0
                sr.Script.LangSysRecord = []
                sr.Script.LangSysCount = 0
                dst.ScriptList.ScriptRecord.append(sr)
            dst.ScriptList.ScriptRecord.sort(key=lambda r: r.ScriptTag)
            dst.ScriptList.ScriptCount = len(dst.ScriptList.ScriptRecord)
            log.append(L("%s: в шрифте не было письменностей %s — добавлены, в них только новые фичи") % (tag, ", ".join(want)))
    for stag, ltag, ls in langsyses():
        if stag in added_to:
            continue
        for ftag, idxs in ours.items():
            existing = [fi for fi in ls.FeatureIndex if dst.FeatureList.FeatureRecord[fi].FeatureTag == ftag]
            if existing:
                for fi in existing:
                    if fi in extended:
                        continue
                    feat = dst.FeatureList.FeatureRecord[fi].Feature
                    for v in idxs:
                        if v not in feat.LookupListIndex:
                            feat.LookupListIndex.append(v)
                    feat.LookupCount = len(feat.LookupListIndex)
                    extended.add(fi)
            else:
                if ftag not in new_feature_for_tag:
                    fr = ot.FeatureRecord()
                    fr.FeatureTag = ftag
                    fr.Feature = ot.Feature()
                    fr.Feature.FeatureParams = None
                    fr.Feature.LookupListIndex = list(idxs)
                    fr.Feature.LookupCount = len(idxs)
                    dst.FeatureList.FeatureRecord.append(fr)
                    new_feature_for_tag[ftag] = len(dst.FeatureList.FeatureRecord) - 1
                ls.FeatureIndex.append(new_feature_for_tag[ftag])
                ls.FeatureCount = len(ls.FeatureIndex)
            added_to.append("%s/%s" % (stag, ltag.strip()))
    # keep FeatureRecords sorted by tag (OpenType requires it); remap indices
    recs = dst.FeatureList.FeatureRecord
    order = sorted(range(len(recs)), key=lambda i: (recs[i].FeatureTag, i))
    remap = {old: new for new, old in enumerate(order)}
    dst.FeatureList.FeatureRecord = [recs[i] for i in order]
    dst.FeatureList.FeatureCount = len(recs)
    for _, _, ls in langsyses():
        ls.FeatureIndex = sorted(remap[i] for i in ls.FeatureIndex)
        if getattr(ls, "ReqFeatureIndex", 0xFFFF) != 0xFFFF:
            ls.ReqFeatureIndex = remap[ls.ReqFeatureIndex]
    log.append(L("%s: +%d lookup, фичи %s во всех языковых системах (%d)") % (
        tag, len(src.LookupList.Lookup), ", ".join(sorted(ours)), len(set(added_to))))


def mkmk_measured(an, plan):
    """Stacks the font already has (ấ = â + ́): where the upper mark sits relative to the lower one."""
    out = {}
    glyph_of = {}
    for e in plan:
        for ctx, (gn, (x, y)) in e["glyphs"].items():
            glyph_of[(e["cp"], ctx)] = (gn, (x, y))
    vals = defaultdict(list)
    for pname, inner_name, upper_cp, upper_ref in an.stack_samples:
        inner = an.mark_ref_in.get(inner_name)
        if not inner:
            continue
        inner_cp = an.rev.get(inner_name)
        if inner_cp is None:
            continue
        dec = unicodedata.decomposition(chr(inner_cp)).split()
        base_cp = int(dec[0], 16)
        for lower_cp, (lref, zone, _) in inner.items():
            if MARKS[upper_cp][1] != zone:
                continue
            g = None
            for c in ctx_fallbacks(ctx_of(base_cp, lower_cp)):
                g = g or glyph_of.get((lower_cp, c))
            g = g or glyph_of.get((lower_cp, None))
            if not g:
                continue
            gn, (mx, my) = g
            # lower mark's ref sits at its glyph anchor (mx, my); offset from it to the upper ref
            vals[(gn, upper_cp)].append((mx + upper_ref[0] - lref[0], my + upper_ref[1] - lref[1]))
    for k, v in vals.items():
        out[k] = (int(statistics.median(a for a, _ in v)), int(statistics.median(b for _, b in v)))
    return out


def legacy_kern_pairs(font):
    """Pairs of the old `kern` table, only when GPOS has no kern feature of its own."""
    if "kern" not in font:
        return {}
    if "GPOS" in font:
        fl = font["GPOS"].table.FeatureList
        if fl and any(r.FeatureTag == "kern" for r in fl.FeatureRecord):
            return {}
    pairs = {}
    for st in font["kern"].kernTables:
        if getattr(st, "format", 0) != 0:
            continue
        cov = getattr(st, "coverage", 1)
        if not cov & 1 or cov & 0x4 or cov & 0x2:  # horizontal only, not cross-stream or minimum
            continue
        for k, v in st.kernTable.items():
            if v:
                pairs.setdefault(k, v)
    return pairs


def update_gdef(font, an, marks, bases=()):
    if "GDEF" not in font:
        gdef = newTable("GDEF")
        gdef.table = ot.GDEF()
        gdef.table.Version = 0x00010000
        cd = ot.GlyphClassDef()
        cd.classDefs = {}
        for cp, n in an.letters(alts=True):
            cd.classDefs[n] = 1
        gdef.table.GlyphClassDef = cd
        for a in ("AttachList", "LigCaretList", "MarkAttachClassDef"):
            setattr(gdef.table, a, None)
        font["GDEF"] = gdef
        made = L("GDEF: создана; буквы — Base, новые метки — Mark")
    else:
        made = L("GDEF: новые метки добавлены в класс Mark")
        if font["GDEF"].table.GlyphClassDef is None:
            cd = ot.GlyphClassDef()
            cd.classDefs = {}
            font["GDEF"].table.GlyphClassDef = cd
    cd = font["GDEF"].table.GlyphClassDef.classDefs
    for m in marks:
        cd[m] = 3
    for b in bases:
        cd[b] = 1
    return made


def kern_flags(font):
    if "GPOS" not in font:
        return L("кернинг через метки: в шрифте нет GPOS-кернинга")
    t = font["GPOS"].table
    idx = set()
    for fr in t.FeatureList.FeatureRecord:
        if fr.FeatureTag == "kern":
            idx.update(fr.Feature.LookupListIndex)
    n = 0
    for i in sorted(idx):
        lk = t.LookupList.Lookup[i]
        typ = lk.LookupType if lk.LookupType != 9 else lk.SubTable[0].ExtensionLookupType
        if typ == 2 and not lk.LookupFlag & 0x8:
            lk.LookupFlag |= 0x8
            n += 1
    return L("кернинг через метки: флаг IgnoreMarks у %d lookup кернинга") % n
