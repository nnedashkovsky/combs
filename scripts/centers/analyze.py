import json, statistics, sys
from collections import defaultdict

res = [r for r in json.load(open(sys.argv[1] if len(sys.argv) > 1 else "raw.json")) if "rows" in r and r["rows"]]
# one copy per design: same name, same sample count
seen, fonts = set(), []
for r in res:
    k = (r["name"].strip(), len(r["rows"]))
    if k in seen:
        continue
    seen.add(k)
    fonts.append(r)

CANDS = ["combs_now", "top_band", "ink_top_band", "top_extremum", "bbox", "advance", "centroid",
         "centroid_top_half", "mix_bbox_centroid"]
SYM = set("oOcCeEuUnNmMvVwWxXyYzZsSHIhiIlL") | set("оОсСеЕпПиИнНмМ")
ASYM = set("aArRgGfFtTjJ") | set("аАгГ")


def evaluate(mode):
    """mode 'mark': offsets from the other samples of the same mark and case (as combs);
    'all': from every other sample of the case; 'raw': no offset."""
    errs = defaultdict(lambda: defaultdict(list))
    for f in fonts:
        k = 1000 / f["upm"]
        rows = [r for r in f["rows"] if not r["tall"]]
        for i, r in enumerate(rows):
            for c in CANDS:
                if c not in r["c"]:
                    continue
                if mode == "raw":
                    off = 0
                else:
                    pool = [o for j, o in enumerate(rows) if j != i and c in o["c"]
                            and (mode == "all" or o["mark"] == r["mark"])]
                    same = [o for o in pool if o["case"] == r["case"]]
                    use = same or pool
                    if not use:
                        continue
                    off = statistics.median(o["ax"] - o["c"][c] for o in use)
                e = abs(r["c"][c] + off - r["ax"]) * k
                groups = ["all", r["case"], "italic" if f["italic"] else "upright"]
                if r["letter"] and unicodedata_base(r) in SYM:
                    groups.append("symmetric")
                if unicodedata_base(r) in ASYM:
                    groups.append("asymmetric")
                for g in groups:
                    errs[g][c].append(e)
    return errs


def unicodedata_base(r):
    return chr(r["base_cp"])


def table(errs, title):
    print("\n##", title)
    order = ["all", "lower", "upper", "upright", "italic", "symmetric", "asymmetric"]
    print("%-20s" % "centre", "  ".join("%-17s" % g for g in order))
    for c in CANDS:
        cells = []
        for g in order:
            v = errs[g].get(c, [])
            if not v:
                cells.append("%-17s" % "-")
                continue
            med = statistics.median(v)
            within = sum(1 for e in v if e <= 10) / len(v) * 100
            p90 = sorted(v)[int(len(v) * 0.9)]
            cells.append("%-17s" % ("%4.1f %3.0f%% %5.1f" % (med, within, p90)))
        print("%-20s" % c, "  ".join(cells))
    print("cells: median error / share within 10 u / 90th percentile, per 1000 upm; n =",
          {g: len(errs[g]["combs_now"]) for g in order})


print("fonts:", len(fonts), "italic:", sum(f["italic"] for f in fonts), "samples:", sum(len(f["rows"]) for f in fonts))
for mode, t in (("mark", "offset = median of the same mark, same case (how combs does it)"),
                ("all", "offset = median of all top marks, same case"),
                ("raw", "no offset: the centre itself")):
    table(evaluate(mode), t)
