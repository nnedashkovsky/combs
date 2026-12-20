"""Run the tool over many fonts: no crash, no hang, and either the check passes or a clear refusal.

    python3 scripts/corpus.py FONT_OR_FOLDER... [-j 8] [--timeout 120] [--skip WORD]... [-o report.json]

Every font goes through the terminal path in its own process: analysis, then a build with the
"all" preset and the check against the source. A font ends as one of
  ok        built, the check passed (or nothing to add)
  refused   a clear message to the user (ValueError: not a font we can take, no outlines…)
  failed    built, but the check against the source did not pass
  crash     any other exception: a bug
  timeout   longer than --timeout seconds: a hang or something far too slow
--skip WORD (repeatable): fonts with WORD in the path or the name table are skipped — fonts that must
not be run (a client's, say).
"""
import argparse
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
EXT = (".ttf", ".otf", ".woff", ".woff2", ".ttc", ".otc")

ONE = r'''
import json, sys, time, traceback
sys.path.insert(0, ROOT)
from core import combs
path = sys.argv[1]
SKIP = json.loads(sys.argv[2])
t0 = time.time()
r = {"path": path}
try:
    from fontTools.ttLib import TTFont
    data = open(path, "rb").read()
    try:
        f = TTFont(path, fontNumber=0, lazy=True)
        name = " ".join(str(f["name"].getDebugName(i) or "") for i in (1, 2)) if "name" in f else ""
    except Exception:
        name = ""
    r["name"] = name.strip()
    if any(w in name.lower() for w in SKIP):
        r["status"] = "skipped"
    else:
        _, an = combs.analyze_bytes(data)
        sel = combs.preset_marks(an.items, "all")
        r["marks"] = len(sel)
        if not sel:
            r["status"] = "ok"
        else:
            out, info = combs.build(data, sel, an=an)
            bad = [c["text"] for c in info["verify"]["checks"] if not c["ok"]]
            r["status"] = "failed" if bad else "ok"
            r["failed"] = bad
            r["glyphs"] = len(info["new_glyphs"])
except ValueError as e:
    r["status"] = "refused"
    r["message"] = str(e)[:300]
except Exception as e:
    r["status"] = "crash"
    tb = traceback.extract_tb(e.__traceback__)
    r["message"] = "%s: %s" % (type(e).__name__, str(e)[:200])
    r["where"] = ["%s:%d %s" % (fr.filename.split("core/")[-1], fr.lineno, fr.name) for fr in tb[-3:]]
r["seconds"] = round(time.time() - t0, 1)
print(json.dumps(r, ensure_ascii=False))
'''.replace("ROOT", repr(os.path.abspath(ROOT)))


def fonts(args):
    for a in args:
        a = os.path.expanduser(a)
        if os.path.isdir(a):
            for d, _, fs in os.walk(a):
                for f in sorted(fs):
                    if f.lower().endswith(EXT):
                        yield os.path.join(d, f)
        elif a.lower().endswith(EXT):
            yield a


def run(path, timeout, skip):
    if any(w in path.lower() for w in skip):
        return {"path": path, "status": "skipped"}
    t0 = time.time()
    try:
        p = subprocess.run([sys.executable, "-c", ONE, path, json.dumps(skip)], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"path": path, "status": "timeout", "seconds": timeout}
    line = (p.stdout.strip().splitlines() or [""])[-1]
    try:
        return json.loads(line)
    except ValueError:
        return {"path": path, "status": "crash", "message": (p.stderr.strip().splitlines() or ["no output"])[-1][:300],
                "seconds": round(time.time() - t0, 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("-j", type=int, default=8)
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("-o", default=None)
    ap.add_argument("--skip", action="append", default=[], help="skip fonts with this word in the path or name")
    a = ap.parse_args()
    paths = list(dict.fromkeys(fonts(a.paths)))
    res = []
    with ThreadPoolExecutor(a.j) as ex:
        skip = [w.lower() for w in a.skip]
        for i, r in enumerate(ex.map(lambda p: run(p, a.timeout, skip), paths), 1):
            res.append(r)
            if r["status"] in ("crash", "timeout", "failed"):
                print("%-8s %s  %s" % (r["status"], os.path.basename(r["path"]),
                                       r.get("message") or "; ".join(r.get("failed", []))[:200]), flush=True)
    count = {}
    for r in res:
        count[r["status"]] = count.get(r["status"], 0) + 1
    print("fonts %d: %s" % (len(res), ", ".join("%s %d" % kv for kv in sorted(count.items()))))
    if a.o:
        json.dump(res, open(a.o, "w"), ensure_ascii=False, indent=1)
    sys.exit(1 if count.get("crash") or count.get("timeout") else 0)


if __name__ == "__main__":
    main()
