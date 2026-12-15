import json, statistics
from collections import defaultdict, Counter
exec(open("analyze.py").read().split("def evaluate")[0])
def loo(rows, c):
    out=[]
    for i,r in enumerate(rows):
        pool=[o for j,o in enumerate(rows) if j!=i and o["mark"]==r["mark"]]
        same=[o for o in pool if o["case"]==r["case"]] or pool
        if not same: continue
        off=statistics.median(o["ax"]-o["c"][c] for o in same)
        out.append((r, abs(r["c"][c]+off-r["ax"])))
    return out
SETS={"3":("advance","bbox","combs_now"),"2":("advance","bbox"),"all":CANDS}
for name,C in SETS.items():
  for margin in (0,1,2):
   for minn in (4,8):
    E=[];W=Counter()
    for f in fonts:
        k=1000/f["upm"]; rows=[r for r in f["rows"] if not r["tall"] and all(c in r["c"] for c in CANDS)]
        if len(rows)<2: continue
        letters=sorted({r["letter"] for r in rows}); train=set(letters[::2])
        tr=[r for r in rows if r["letter"] in train]
        # choose on train only (honest)
        best="advance"
        if len(tr)>=minn:
            sc={c:statistics.median([e*k for _,e in loo(tr,c)] or [1e9]) for c in C}
            cand=min(C,key=sc.get)
            if sc[cand] < sc["advance"]-margin: best=cand
        W[best]+=1
        for r,e in loo(rows,best):
            if r["letter"] not in train: E.append(e*k)
    print("%-4s m%d n%d  med %.2f  <=10 %.0f%%  p90 %.1f"%(name,margin,minn,statistics.median(E),sum(e<=10 for e in E)/len(E)*100,sorted(E)[int(len(E)*.9)]), dict(W))
