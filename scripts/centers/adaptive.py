import json, statistics
from collections import defaultdict, Counter
exec(open("analyze.py").read().split("def evaluate")[0])  # fonts, CANDS
def loo(rows, c):
    out=[]
    for i,r in enumerate(rows):
        pool=[o for j,o in enumerate(rows) if j!=i and o["mark"]==r["mark"]]
        same=[o for o in pool if o["case"]==r["case"]] or pool
        if not same: continue
        off=statistics.median(o["ax"]-o["c"][c] for o in same)
        out.append((r, abs(r["c"][c]+off-r["ax"])))
    return out
wins=Counter(); E=defaultdict(list); per_letter=defaultdict(lambda: defaultdict(list))
for f in fonts:
    k=1000/f["upm"]; rows=[r for r in f["rows"] if not r["tall"] and all(c in r["c"] for c in CANDS)]
    if len(rows)<4: continue
    res={c:loo(rows,c) for c in CANDS}
    # choose per font by error on half the letters (train), score on the other half (test)
    letters=sorted({r["letter"] for r in rows}); train=set(letters[::2])
    def med(c,part): 
        v=[e for r,e in res[c] if (r["letter"] in train)==part]; return statistics.median(v) if v else 1e9
    best=min(CANDS,key=lambda c: med(c,True)); wins[best]+=1
    for r,e in res[best]:
        if r["letter"] not in train: E["adaptive"].append(e*k)
    for c in ("combs_now","advance","bbox","top_band"):
        for r,e in res[c]:
            if r["letter"] not in train: E[c].append(e*k)
            per_letter[chr(r["base_cp"])][c].append(e*k)
def s(v): return "%5.1f  %3.0f%%  p90 %5.1f  n=%d"%(statistics.median(v), sum(e<=10 for e in v)/len(v)*100, sorted(v)[int(len(v)*.9)], len(v))
print("test half of letters:")
for c in ("combs_now","top_band","bbox","advance","adaptive"): print(" %-10s"%c, s(E[c]))
print("chosen per font:", wins.most_common())
print("\nper base letter (median error, combs_now / advance / bbox):")
for L in "aoeunrgyscAOEUNRGYSC":
    d=per_letter.get(L)
    if d: print(" ",L, " / ".join("%.1f"%statistics.median(d[c]) for c in ("combs_now","advance","bbox")), "n=%d"%len(d["advance"]))
