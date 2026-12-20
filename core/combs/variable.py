"""Variable fonts: masters, anchors per master, HVAR."""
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

from .catalog import *  # noqa: F401,F403
from .geometry import *  # noqa: F401,F403
from .analysis import *  # noqa: F401,F403


def var_masters(font):
    """Normalised peak locations of all gvar tuples: the masters (and intermediate sources)."""
    gv = font["gvar"]
    locs = set()
    for name in font.getGlyphOrder():
        for tv in gv.variations.get(name, []):
            loc = tuple(sorted((ax, round(peak, 6)) for ax, (lo, peak, hi) in tv.axes.items() if peak))
            if loc:
                locs.add(loc)
    return [dict(l) for l in sorted(locs)]


def to_user(font, loc):
    """Normalised location -> user coordinates of fvar (through the inverse of avar)."""
    from fontTools.varLib.models import piecewiseLinearMap
    avar = font["avar"].segments if "avar" in font else {}
    out = {}
    for a in font["fvar"].axes:
        v = loc.get(a.axisTag, 0.0)
        seg = avar.get(a.axisTag)
        if seg:
            v = piecewiseLinearMap(v, {b: k for k, b in seg.items()})
        out[a.axisTag] = a.defaultValue + v * ((a.defaultValue - a.minValue) if v < 0 else (a.maxValue - a.defaultValue))
    return out


def master_analyses(data, font, tall, adjust, choices, center=None):
    """The same analysis on a static instance at every master. center: the default master's way of
    centring estimated anchors (Analysis.center), kept in every master so anchors do not jump."""
    out = []
    for loc in var_masters(font):
        # read at the master through the glyph set: no instance has to be cut and saved
        _, ak = analyze_bytes(data, tall, adjust, location=loc)
        ak.center_fixed = dict(center) if center else None
        for cp, sid in (choices or {}).items():
            if int(cp) in ak.items and sid != "auto":
                ak.choose(int(cp), sid)
        out.append((loc, ak))
    return out


def vary_anchors(font, new_lookups, plan, anchors, masters, selected, mark_src):
    """Give the anchors of our new mark lookups the values measured at every master, as deltas in the
    GDEF variation store (added next to the font's own data, never changing it)."""
    from fontTools.varLib.models import VariationModel
    from fontTools.varLib.varStore import OnlineVarStoreBuilder
    axis_tags = [a.axisTag for a in font["fvar"].axes]
    model = VariationModel([{}] + [loc for loc, _ in masters], axisOrder=axis_tags)
    builder = OnlineVarStoreBuilder(axis_tags)
    builder.setModel(model)
    per = [ak.anchors(selected) for _, ak in masters]
    glyph_cp = {g: e["cp"] for e in plan for g in plan_marks(e)}
    todo = []  # (anchor, axis "X"/"Y", varIdx)
    n_var = 0

    def put(anc, xs, ys):
        nonlocal n_var
        for axis, vals in (("X", xs), ("Y", ys)):
            if len(set(vals)) > 1:
                _, idx = builder.storeMasters([int(round(v)) for v in vals])
                todo.append((anc, axis, idx))
                n_var += 1

    def mark_ref(ak, g):
        src, ox, oy = mark_src[g]
        e = next(e for e in plan if g in plan_marks(e))
        r = ref_point(ak.contours(src), e["zone"])
        return r[0] + ox, r[1] + oy

    for lk in new_lookups:
        for st in lk.SubTable:
            typ = lk.LookupType
            if typ == 9:
                typ, st = st.ExtensionLookupType, st.ExtSubTable
            if typ != 4:
                continue
            cls_cp = {}
            for mi, mg in enumerate(st.MarkCoverage.glyphs):
                rec = st.MarkArray.MarkRecord[mi]
                cls_cp[rec.Class] = glyph_cp.get(mg)
                if mg in mark_src:
                    refs = [mark_ref(ak, mg) for _, ak in masters]
                    put(rec.MarkAnchor, [rec.MarkAnchor.XCoordinate] + [r[0] for r in refs],
                        [rec.MarkAnchor.YCoordinate] + [r[1] for r in refs])
            for bi, bg in enumerate(st.BaseCoverage.glyphs):
                for k, anc in enumerate(st.BaseArray.BaseRecord[bi].BaseAnchor):
                    cp = cls_cp.get(k)
                    if anc is None or cp is None:
                        continue
                    vals = [p.get((cp, bg)) for p in per]
                    xs = [anc.XCoordinate] + [v[0][0] if v else anc.XCoordinate for v in vals]
                    ys = [anc.YCoordinate] + [v[0][1] if v else anc.YCoordinate for v in vals]
                    put(anc, xs, ys)
    if not todo:
        return 0, 0
    store = builder.finish(optimize=False)
    gdef = font["GDEF"].table
    if gdef.Version < 0x00010003:
        if gdef.Version < 0x00010002:
            gdef.MarkGlyphSetsDef = None
        gdef.Version = 0x00010003
    old = getattr(gdef, "VarStore", None)
    if old is None:
        gdef.VarStore = store
        outer0 = 0
    else:
        # our regions joined to the font's list (reusing equal ones), our data appended after its own
        regs = old.VarRegionList.Region
        key = lambda r: tuple((a.StartCoord, a.PeakCoord, a.EndCoord) for a in r.VarRegionAxis)
        have = {key(r): i for i, r in enumerate(regs)}
        remap = {}
        for i, r in enumerate(store.VarRegionList.Region):
            k = key(r)
            if k not in have:
                regs.append(r)
                have[k] = len(regs) - 1
            remap[i] = have[k]
        old.VarRegionList.RegionCount = len(regs)
        outer0 = len(old.VarData)
        for vd in store.VarData:
            vd.VarRegionIndex = [remap[i] for i in vd.VarRegionIndex]
            old.VarData.append(vd)
        old.VarDataCount = len(old.VarData)
    for anc, axis, idx in todo:
        dev = ot.Device()
        dev.DeltaFormat = 0x8000
        dev.StartSize = (idx >> 16) + outer0
        dev.EndSize = idx & 0xFFFF
        anc.Format = 3
        if axis == "X":
            anc.XDeviceTable = dev
            if not hasattr(anc, "YDeviceTable"):
                anc.YDeviceTable = None
        else:
            anc.YDeviceTable = dev
            if not hasattr(anc, "XDeviceTable"):
                anc.XDeviceTable = None
    return n_var, len(masters)


def hvar_extend(font, new_names, same=None):
    """New glyphs have width 0 at every master: HVAR gets zero rows / mappings for them. A glyph in
    `same` (new -> existing) varies its width like that glyph instead (dotless i made from i)."""
    same = same or {}
    if "HVAR" not in font:
        return
    hv = font["HVAR"].table
    store = hv.VarStore
    vd = store.VarData[0]

    def zero_row():
        vd.Item.append([0] * vd.VarRegionCount)
        vd.ItemCount = len(vd.Item)
        return len(vd.Item) - 1
    if hv.AdvWidthMap is None:
        n = len(font.getGlyphOrder())
        while len(vd.Item) < n:
            zero_row()
        order = font.getGlyphOrder()
        for g, src in same.items():
            vd.Item[order.index(g)] = list(vd.Item[order.index(src)])
    else:
        inner = zero_row()
        for m in ("AdvWidthMap", "LsbMap", "RsbMap"):
            mp = getattr(hv, m, None)
            if mp is not None:
                for g in new_names:
                    mp.mapping[g] = mp.mapping[same[g]] if g in same and same[g] in mp.mapping else inner  # outer 0


def analyze_bytes(data, tall="center", adjust=None, location=None):
    data, _ = unwrap(data)
    font = TTFont(io.BytesIO(data))  # glyphs are expanded only when read: a CJK font has 28 000 of them
    check_font(font)
    an = Analysis(font, location)
    if tall not in TALL_MODES:
        raise ValueError("tall: %s" % " / ".join(TALL_MODES))
    an.tall = tall
    an.adjust = norm_adjust(adjust)
    an.custom = custom_shapes(adjust)
    an.plan()
    if "fvar" in font:
        var_filter(an)
    return font, an
