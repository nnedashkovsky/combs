"""Which centre of a letter predicts where the designer put a top mark?

For every precomposed letter with a top mark (as combs measures it: the mark's bottom-centre in base
coordinates), compute candidate centres of the base letter and predict the anchor x as
  centre + median offset of the OTHER samples of the same font and case (leave one out).
Error = |predicted - real|, in units per 1000 upm.
"""
import sys, os, math, json, statistics, glob
from multiprocessing import Pool

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from fontTools.ttLib import TTFont
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.statisticsPen import StatisticsPen
from fontTools.pens.boundsPen import BoundsPen

MARK_ZONE_TOP = "top"


def flatten(glyphset, name, steps=12):
    pen = DecomposingRecordingPen(glyphset)
    glyphset[name].draw(pen)
    polys, cur = [], []
    last = None
    for op, args in pen.value:
        if op == "moveTo":
            if cur:
                polys.append(cur)
            cur = [args[0]]
            last = args[0]
        elif op == "lineTo":
            cur.append(args[0]); last = args[0]
        elif op == "curveTo":
            p0 = last; p1, p2, p3 = args
            for i in range(1, steps + 1):
                t = i / steps; u = 1 - t
                cur.append((u**3*p0[0]+3*u*u*t*p1[0]+3*u*t*t*p2[0]+t**3*p3[0],
                            u**3*p0[1]+3*u*u*t*p1[1]+3*u*t*t*p2[1]+t**3*p3[1]))
            last = p3
        elif op == "qCurveTo":
            pts = list(args)
            if pts[-1] is None:  # closed quadratic contour without on-curve points
                pts = pts[:-1]
                on = ((pts[-1][0]+pts[0][0])/2, (pts[-1][1]+pts[0][1])/2)
                last = on; cur = [on]
                pts = pts + [on]
            p0 = last
            offs, end = pts[:-1], pts[-1]
            for k, c in enumerate(offs):
                e = end if k == len(offs) - 1 else ((c[0]+offs[k+1][0])/2, (c[1]+offs[k+1][1])/2)
                for i in range(1, steps + 1):
                    t = i / steps; u = 1 - t
                    cur.append((u*u*p0[0]+2*u*t*c[0]+t*t*e[0], u*u*p0[1]+2*u*t*c[1]+t*t*e[1]))
                p0 = e
            last = end
        elif op in ("closePath", "endPath"):
            if cur:
                polys.append(cur)
            cur = []
    if cur:
        polys.append(cur)
    return polys


def spans(polys, y):
    """Filled x-intervals at height y (nonzero winding)."""
    xs = []
    for P in polys:
        n = len(P)
        for i in range(n):
            (x0, y0), (x1, y1) = P[i], P[(i + 1) % n]
            if (y0 <= y < y1) or (y1 <= y < y0):
                x = x0 + (y - y0) * (x1 - x0) / (y1 - y0)
                xs.append((x, 1 if y1 > y0 else -1))
    xs.sort()
    out, w, start = [], 0, None
    for x, d in xs:
        nw = w + d
        if w == 0 and nw != 0:
            start = x
        elif w != 0 and nw == 0:
            out.append((start, x))
        w = nw
    return out


def candidates(font, gs, name, h, ital, upm):
    polys = flatten(gs, name)
    if not polys:
        return None
    pts = [p for P in polys for p in P]
    xmin = min(p[0] for p in pts); xmax = max(p[0] for p in pts)
    ymin = min(p[1] for p in pts); ymax = max(p[1] for p in pts)
    tan = math.tan(math.radians(-ital)) if ital else 0.0
    c = {}
    adv = font["hmtx"][name][0]
    # slant-corrected: an x measured at height yc is moved to the x-height middle line... we instead
    # compare at the anchor height later; keep (x, y) pairs
    c["advance"] = (adv / 2, h / 2)
    c["bbox"] = ((xmin + xmax) / 2, (ymin + ymax) / 2)
    # combs today: points (here: curve) in the top quarter of h
    band = max(20, h * 0.25)
    sel = [p[0] for p in pts if p[1] >= ymax - band]
    c["top_band"] = ((min(sel) + max(sel)) / 2, ymax - band / 2)
    # combs exact: control points too
    # topmost point of the curve (flat tops: middle of the flat part)
    top = [p[0] for p in pts if p[1] >= ymax - 0.5]
    c["top_extremum"] = ((min(top) + max(top)) / 2, ymax)
    # area centroids by scanlines
    step = max(1.0, upm / 400)
    A = Ax = Ay = 0.0
    At = Axt = Ayt = 0.0
    Ab = Axb = 0.0
    y = ymin + step / 2
    thr = ymax - h * 0.5   # top half of the letter's height zone
    thr_b = ymax - band
    while y < ymax:
        for a, b in spans(polys, y):
            w = b - a
            A += w; Ax += w * (a + b) / 2; Ay += w * y
            if y >= thr:
                At += w; Axt += w * (a + b) / 2; Ayt += w * y
            if y >= thr_b:
                Ab += w; Axb += w * (a + b) / 2
        y += step
    if A == 0:
        return None
    c["centroid"] = (Ax / A, Ay / A)
    if At:
        c["centroid_top_half"] = (Axt / At, Ayt / At)
    if Ab:
        c["ink_top_band"] = (Axb / Ab, ymax - band / 2)
    # mean of centroid and bbox
    c["mix_bbox_centroid"] = ((c["bbox"][0] + c["centroid"][0]) / 2, (c["bbox"][1] + c["centroid"][1]) / 2)
    return c, tan


def one_font(path):
    try:
        from core import combs
        data = open(path, "rb").read()
        font = TTFont(path, fontNumber=0)
        if "fvar" in font:
            pass  # default instance only
        fam = " ".join(str(font["name"].getDebugName(i) or "") for i in (1, 4))
        skip = [w.lower() for w in os.environ.get("COMBS_SKIP", "").split(",") if w]
        if any(w in fam.lower() or w in path.lower() for w in skip):
            return None
        _, an = combs.analyze_bytes(data)
        gs = font.getGlyphSet()
        upm = font["head"].unitsPerEm
        ital = getattr(font["post"], "italicAngle", 0) or 0
        rows = []
        cache = {}
        for mcp, ss in an.samples.items():
            for s in ss:
                if s["zone"] != "top" or s.get("outlier") or s["ctx"][2] == "alt":
                    continue
                base = s["base"]
                if base in an.synthetic:
                    continue
                case = "upper" if chr(s["base_cp"]).isupper() else "lower"
                tall = an.tall_lower(base, s["base_cp"])
                h = an.ch if (case == "upper" or tall) else an.xh
                key = (base, h)
                if key not in cache:
                    cache[key] = candidates(font, gs, base, h, ital, upm)
                cc = cache[key]
                if not cc:
                    continue
                c, tan = cc
                c = dict(c)
                zc, zb = an.zone_center(base, "top", s["base_cp"])
                c["combs_now"] = (zc, zb[3] - max(20, h * 0.25) / 2)
                ax, ay = s["anchor"]
                # every candidate moved along the slant to the anchor height
                pred = {k: v[0] + tan * (ay - v[1]) for k, v in c.items()}
                rows.append({"letter": chr(s["letter"]), "base_cp": s["base_cp"], "mark": mcp, "case": case,
                             "tall": tall, "ax": ax, "c": pred})
        return {"path": path, "name": fam, "upm": upm, "italic": bool(ital), "rows": rows}
    except Exception as e:
        return {"path": path, "error": repr(e)[:200]}


if __name__ == "__main__":
    paths = [l.strip() for l in open(sys.argv[1]) if l.strip()]
    with Pool(8) as p:
        res = [r for r in p.imap_unordered(one_font, paths, chunksize=1) if r]
    json.dump(res, open(os.path.join(os.path.dirname(__file__), "raw.json"), "w"), ensure_ascii=False)
    print("fonts", len(res), "errors", sum(1 for r in res if "error" in r),
          "samples", sum(len(r.get("rows", [])) for r in res))
