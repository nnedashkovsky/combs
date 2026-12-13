"""New glyphs in glyf/CFF and the metrics tables that grow with them."""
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
from .geometry import *  # noqa: F401,F403


def mark_glyph_layout(an, shape, zone):
    """Place a mark (normalised: ref point at 0,0) left of the origin, at its usual height, so that
    without GPOS it still lands roughly over the previous letter."""
    on = an.cmap.get(ord("o")) or an.cmap.get(ord("n"))
    ow = an.font["hmtx"][on][0] if on else an.upm // 2
    x = -ow // 2
    if zone == "top":
        y = an.xh + round(an.xh * 0.12)
    elif zone == "horn":
        y = round(an.xh * 0.8)
        x = -round(ow * 0.15)
    else:
        y = -round(an.xh * 0.06)
    return x, y


def unique_name(existing, base):
    n = base
    k = 1
    while n in existing:
        n = "%s.%d" % (base, k)
        k += 1
    existing.add(n)
    return n


def make_charstring(shape, top):
    """A CFF charstring (width 0) for a shape read by cff_contours."""
    from fontTools.pens.t2CharStringPen import T2CharStringPen
    pen = T2CharStringPen(0, None)
    for pts, fl in shape:
        if not pts:
            continue
        if OFF_CUBIC in fl or all(f == 1 for f in fl):
            st, segs = cubic_segments(pts, fl) if 1 in fl else (pts[0], [])
            pen.moveTo(st)
            for kind, ps in segs:
                if kind == "C":
                    pen.curveTo(*ps)
                elif ps[0] != st or kind != "L":
                    pen.lineTo(ps[0])
            pen.closePath()
        else:  # quadratic contour (a mark made from a TrueType shape): let the pen convert it
            from fontTools.pens.pointPen import SegmentToPointPen  # noqa: F401
            seq = list(zip(pts, fl))
            s0 = fl.index(1) if 1 in fl else 0
            seq = seq[s0:] + seq[:s0]
            pen.moveTo(seq[0][0])
            buf = []
            for q, f in seq[1:] + [seq[0]]:
                if f:
                    if buf:
                        pen.qCurveTo(*buf, q)
                        buf = []
                    else:
                        pen.lineTo(q)
                else:
                    buf.append(q)
            pen.closePath()
    priv = top.Private if hasattr(top, "Private") else None
    return pen.getCharString(private=priv, globalSubrs=top.GlobalSubrs if hasattr(top, "GlobalSubrs") else None)


def add_cff_glyph(font, name, shape):
    cff = font["CFF "].cff
    top = cff.topDictIndex[0]
    cs = make_charstring(shape, top)
    cs.private = getattr(top, "Private", None)
    cs.globalSubrs = cff.GlobalSubrs
    chars = top.CharStrings
    idx = chars.charStringsIndex
    idx.items.append(cs)
    chars.charStrings[name] = len(idx.items) - 1
    top.charset.append(name)
    return cs


def make_glyph(shape, glyf):
    g = Glyph()
    pts, ends, flags = [], [], []
    for p, f in shape:
        pts.extend(p)
        flags.extend(f)
        ends.append(len(pts) - 1)
    g.numberOfContours = len(ends)
    g.coordinates = GlyphCoordinates(pts)
    g.endPtsOfContours = ends
    g.flags = bytearray(flags)
    g.program = ttProgram.Program()
    g.program.fromBytecode(b"")
    g.recalcBounds(glyf)
    return g


def extend_metrics(font, new_names):
    """maxp, head and hhea summarise every glyph. The old glyphs are unchanged, so their summary is
    still right: it is only widened by the new marks. fontTools would otherwise expand every glyph to
    recompute it (20 s on a CJK font) and could rewrite values the font maker set on purpose."""
    maxp, head, hhea, hmtx = font["maxp"], font["head"], font["hhea"], font["hmtx"]
    if "glyf" not in font:
        from fontTools.pens.boundsPen import BoundsPen
        gs = font.getGlyphSet()
        for n in new_names:
            pen = BoundsPen(gs)
            gs[n].draw(pen)
            if not pen.bounds:
                continue
            x0, y0, x1, y1 = (int(round(v)) for v in pen.bounds)
            head.xMin, head.yMin = min(head.xMin, x0), min(head.yMin, y0)
            head.xMax, head.yMax = max(head.xMax, x1), max(head.yMax, y1)
            adv, lsb = hmtx[n]
            hhea.minLeftSideBearing = min(hhea.minLeftSideBearing, lsb)
            hhea.minRightSideBearing = min(hhea.minRightSideBearing, adv - x1)
            hhea.xMaxExtent = max(hhea.xMaxExtent, lsb + (x1 - x0))
        return
    glyf = font["glyf"]
    for n in new_names:
        g = glyf[n]
        if not g.numberOfContours:
            continue
        if g.isComposite():
            head.xMin, head.yMin = min(head.xMin, g.xMin), min(head.yMin, g.yMin)
            head.xMax, head.yMax = max(head.xMax, g.xMax), max(head.yMax, g.yMax)
            if hasattr(maxp, "maxComponentElements"):
                maxp.maxComponentElements = max(maxp.maxComponentElements, len(g.components))
                maxp.maxComponentDepth = max(maxp.maxComponentDepth, 1)
            adv, lsb = hmtx[n]
            hhea.minLeftSideBearing = min(hhea.minLeftSideBearing, lsb)
            hhea.minRightSideBearing = min(hhea.minRightSideBearing, adv - g.xMax)
            hhea.xMaxExtent = max(hhea.xMaxExtent, lsb + (g.xMax - g.xMin))
            continue
        g.recalcBounds(glyf)
        pts = len(g.coordinates)
        if hasattr(maxp, "maxPoints"):
            maxp.maxPoints = max(maxp.maxPoints, pts)
            maxp.maxContours = max(maxp.maxContours, g.numberOfContours)
            if hasattr(g, "program"):
                maxp.maxSizeOfInstructions = max(maxp.maxSizeOfInstructions, len(g.program.getBytecode()))
        head.xMin = min(head.xMin, g.xMin)
        head.yMin = min(head.yMin, g.yMin)
        head.xMax = max(head.xMax, g.xMax)
        head.yMax = max(head.yMax, g.yMax)
        adv, lsb = hmtx[n]
        hhea.minLeftSideBearing = min(hhea.minLeftSideBearing, lsb)
        hhea.minRightSideBearing = min(hhea.minRightSideBearing, adv - g.xMax)
        hhea.xMaxExtent = max(hhea.xMaxExtent, lsb + (g.xMax - g.xMin))


def raw_glyphs(font):
    """Bytes of every glyph as stored, by glyph index, straight from loca/glyf (no decompiling)."""
    import struct
    raw = font.reader["glyf"]
    loca = font.reader["loca"]
    n = font["maxp"].numGlyphs
    if font["head"].indexToLocFormat == 0:
        offs = [2 * v for v in struct.unpack(">%dH" % (n + 1), loca[:2 * (n + 1)])]
    else:
        offs = list(struct.unpack(">%dI" % (n + 1), loca[:4 * (n + 1)]))
    return [raw[offs[i]:offs[i + 1]] for i in range(n)]


def same_glyph_bytes(x, y):
    """Equal up to the zero padding that aligns glyphs to 2 or 4 bytes."""
    if len(x) > len(y):
        x, y = y, x
    return y[:len(x)] == x and not y[len(x):].strip(b"\0")


def bump_font_version(font):
    """+0.001 to head.fontRevision and the same number in name ID 5 ("Version 1.002; …"), and in
    name ID 3 when it repeats that number. Nothing else in the names changes."""
    head = font["head"]
    old = round(head.fontRevision, 3)
    new = round(old + 0.001, 3)
    head.fontRevision = new
    new_s = "%.3f" % new
    changed = []
    v5 = [r for r in font["name"].names if r.nameID == 5]
    old_nums = set()
    for r in v5:
        t = r.toUnicode()
        m = re.search(r"\d+\.\d+", t)
        if m:
            old_nums.add(m.group(0))
            r.string = t[:m.start()] + new_s + t[m.end():]
            changed.append(5)
        else:
            r.string = "Version " + new_s + ("; " + t if t else "")
            changed.append(5)
    for r in font["name"].names:
        if r.nameID == 3:
            t = r.toUnicode()
            for n in old_nums:
                if re.search(r"(?<![\d.])" + re.escape(n) + r"(?![\d])", t):
                    r.string = re.sub(r"(?<![\d.])" + re.escape(n) + r"(?![\d])", new_s, t, count=1)
                    changed.append(3)
                    break
    ids = sorted(set(changed))
    return L("версия: %.3f → %s (head.fontRevision%s)") % (old, new_s, "".join(", name ID %d" % i for i in ids))
