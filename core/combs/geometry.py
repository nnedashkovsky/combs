"""Outlines as lists of points: reading them from glyf/CFF, comparing, cutting, moving, SVG paths."""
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



# --------------------------------------------------------------------------------------------
# Outline helpers: a shape is a list of contours, a contour is (points tuple, flags tuple)
# --------------------------------------------------------------------------------------------


OFF_CUBIC = 2  # flag of a cubic (CFF) control point; 0 is a quadratic one, 1 a point on the curve


def cff_contours(font, name):
    return pen_contours(font.getGlyphSet(), name)


def pen_contours(glyphset, name):
    """CFF outlines in the same form as TrueType ones: points of each contour in drawing order, with
    flags 1 (on the curve) and OFF_CUBIC (control points of a curveTo). A contour that closes with a
    curve back to its start does not repeat the start point."""
    from fontTools.pens.recordingPen import DecomposingRecordingPen
    pen = DecomposingRecordingPen(glyphset)  # composites (á = a + ´) come out as plain contours
    glyphset[name].draw(pen)
    out, pts, fl = [], [], []

    def close():
        if pts:
            if len(pts) > 1 and pts[-1] == pts[0] and fl[-1] == 1:
                pts.pop()
                fl.pop()
            out.append((tuple(pts), tuple(fl)))
    for op, args in pen.value:
        if op == "moveTo":
            close()
            pts, fl = [], []
            pts.append(tuple(int(round(v)) for v in args[0]))
            fl.append(1)
        elif op == "lineTo":
            pts.append(tuple(int(round(v)) for v in args[0]))
            fl.append(1)
        elif op == "curveTo":
            for k, a in enumerate(args):
                pts.append(tuple(int(round(v)) for v in a))
                fl.append(1 if k == len(args) - 1 else OFF_CUBIC)
        elif op == "qCurveTo":
            for k, a in enumerate(args):
                if a is None:
                    continue
                pts.append(tuple(int(round(v)) for v in a))
                fl.append(1 if k == len(args) - 1 else 0)
        elif op in ("closePath", "endPath"):
            close()
            pts, fl = [], []
    close()
    return out


def glyph_contours(font, name):
    if "glyf" not in font:
        return cff_contours(font, name)
    glyf = font["glyf"]
    g = glyf[name]
    if g.numberOfContours == 0:
        return []
    coords, ends, flags = g.getCoordinates(glyf)
    out, start = [], 0
    for e in ends:
        pts = tuple((int(round(x)), int(round(y))) for x, y in coords[start:e + 1])
        fl = tuple(f & 1 for f in flags[start:e + 1])
        out.append((pts, fl))
        start = e + 1
    return out


def bbox(shape):
    xs = [x for pts, _ in shape for x, _ in pts]
    ys = [y for pts, _ in shape for _, y in pts]
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def ink_bbox(shape):
    """Bounding box of on-curve points and off-curve points alike is good enough for TrueType
    quadratic outlines drawn with extrema; exactness does not depend on it because the same
    rule is used for every copy of a shape."""
    return bbox(shape)


def shift(shape, dx, dy):
    return [(tuple((x + dx, y + dy) for x, y in pts), fl) for pts, fl in shape]


def mirror_x(shape, axis2):
    # x -> axis2 - x; reverse points to keep contour direction
    return [(tuple((axis2 - x, y) for x, y in reversed(pts)), tuple(reversed(fl))) for pts, fl in shape]


def flip_y(shape, axis2):
    return [(tuple((x, axis2 - y) for x, y in reversed(pts)), tuple(reversed(fl))) for pts, fl in shape]


def scale(shape, s, cx, cy):
    return [(tuple((int(round(cx + (x - cx) * s)), int(round(cy + (y - cy) * s))) for x, y in pts), fl)
            for pts, fl in shape]


def ref_point(shape, zone):
    """The point of a mark that the anchor sits on: bottom-centre for marks above, top-centre for
    marks below and the ogonek, bottom-left for the horn."""
    x0, y0, x1, y1 = ink_bbox(shape)
    cx = (x0 + x1) // 2
    if zone == "top":
        return cx, y0
    if zone == "horn":
        return x0, y0
    return cx, y1


def same_contour(a, b, dx, dy, tol):
    pa, fa = a
    pb, fb = b
    if len(pa) != len(pb) or fa != fb:
        return False
    return all(abs(xa - xb - dx) <= tol and abs(ya - yb - dy) <= tol for (xa, ya), (xb, yb) in zip(pa, pb))


def subtract(whole, part, tol=1):
    """Find the offset at which every contour of `part` occurs in `whole`; return (dx, dy, rest)."""
    if not part:
        return None
    first = part[0]
    for cand in whole:
        if len(cand[0]) != len(first[0]) or cand[1] != first[1]:
            continue
        dx = cand[0][0][0] - first[0][0][0]
        dy = cand[0][0][1] - first[0][0][1]
        used = set()
        ok = True
        for pc in part:
            hit = None
            for i, wc in enumerate(whole):
                if i not in used and same_contour(wc, pc, dx, dy, tol):
                    hit = i
                    break
            if hit is None:
                ok = False
                break
            used.add(hit)
        if ok:
            return dx, dy, [c for i, c in enumerate(whole) if i not in used]
    return None


def same_shape(a, b, tol=2):
    if len(a) != len(b):
        return False
    used = set()
    for ca in a:
        hit = None
        for i, cb in enumerate(b):
            if i not in used and same_contour(ca, cb, 0, 0, tol):
                hit = i
                break
        if hit is None:
            return False
        used.add(hit)
    return True


def cubic_segments(pts, fl):
    """A cubic contour as (start, [(kind, points)…]) beginning at a point on the curve."""
    s = fl.index(1)
    P = list(pts[s:] + pts[:s])
    F = list(fl[s:] + fl[:s])
    segs, i, n = [], 1, len(P)
    while i <= n:
        if i < n and F[i] == OFF_CUBIC:
            c1, c2 = P[i], P[(i + 1) % n]
            end = P[(i + 2) % n] if i + 2 <= n else P[0]
            segs.append(("C", (c1, c2, end)))
            i += 3
        else:
            segs.append(("L", ((P[i] if i < n else P[0]),)))
            i += 1
    return P[0], segs


def svg_d(shape, dx=0, dy=0):
    """Contours as an SVG path (y up; the page flips it): TrueType quadratic or CFF cubic."""
    parts = []
    for pts, fl in shape:
        n = len(pts)
        if n == 0:
            continue
        if OFF_CUBIC in fl:
            st, segs = cubic_segments(tuple((x + dx, y + dy) for x, y in pts), fl)
            d = ["M%g %g" % st]
            for kind, ps in segs:
                d.append(kind + " ".join("%g %g" % q for q in ps))
            parts.append(" ".join(d) + "Z")
            continue
        P = [(x + dx, y + dy) for x, y in pts]
        if not any(fl):
            m = ((P[-1][0] + P[0][0]) / 2, (P[-1][1] + P[0][1]) / 2)
            seq = [(m, 1)] + list(zip(P, fl))
        else:
            s = fl.index(1)
            seq = list(zip(P[s:] + P[:s], fl[s:] + fl[:s]))
        start = seq[0][0]
        d = ["M%g %g" % start]
        i = 1
        m = len(seq)
        while i <= m:
            p, on = seq[i % m] if i < m else (start, 1)
            if on:
                d.append("L%g %g" % p)
                i += 1
            else:
                nxt, non = (seq[i + 1] if i + 1 < m else (start, 1))
                if non:
                    d.append("Q%g %g %g %g" % (p[0], p[1], nxt[0], nxt[1]))
                    i += 2
                else:
                    mid = ((p[0] + nxt[0]) / 2, (p[1] + nxt[1]) / 2)
                    d.append("Q%g %g %g %g" % (p[0], p[1], mid[0], mid[1]))
                    i += 1
        d.append("Z")
        parts.append("".join(d))
    return " ".join(parts)
