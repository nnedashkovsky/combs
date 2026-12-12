"""Many fonts at once: the terminal side of the tool (not used by the page).

Why it works this way
---------------------
* One process per font (ProcessPoolExecutor): fonts are independent, and a CJK font with 28 000
  glyphs takes seconds, so cores matter more than anything else.
* A font is written only if the post-build comparison with its source passes. Anything else goes to
  the report with the reason, and the output folder never holds a half-good file.
* The report keeps what is needed to answer "what made this file" months later: tool and fontTools
  versions, preset, sha256 of input and output. Nothing of this is written into the font itself.
* Family check: fonts of one family (typographic family name) should get the same marks and the same
  variants; a weight that differs is reported, because in a family it is usually a drawing slip.
"""

import hashlib
import json
import os
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed

import fontTools
from fontTools.ttLib import TTFont

from . import combs


def find_fonts(inputs):
    out = []
    for p in inputs:
        p = os.path.abspath(os.path.expanduser(p))
        if os.path.isdir(p):
            for folder, dirs, names in os.walk(p):
                dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                for n in sorted(names):
                    if n.lower().endswith((".ttf", ".otf", ".woff", ".woff2")) and not n.startswith("."):
                        out.append((os.path.join(folder, n), os.path.relpath(os.path.join(folder, n), p)))
        elif os.path.isfile(p):
            out.append((p, os.path.basename(p)))
    return out


def sha(data):
    return hashlib.sha256(data).hexdigest()


def family_of(font):
    n = font["name"]
    return n.getDebugName(16) or n.getDebugName(1) or "?"


def process(src, rel, out_dir, preset, marks, kern_marks, bump_version=False, tall="center", suffix="", adjust=None):
    t0 = time.time()
    row = {"file": rel, "status": "", "reason": "", "family": "", "style": "", "added": [], "variants": [],
           "exact": 0, "estimated": 0, "notes": [], "sha_in": "", "sha_out": "", "seconds": 0}
    try:
        data = open(src, "rb").read()
        row["sha_in"] = sha(data)
        font, an = combs.analyze_bytes(data, tall, adjust)
        row["family"] = family_of(font)
        row["style"] = font["name"].getDebugName(17) or font["name"].getDebugName(2) or ""
        sel = [int(m, 16) for m in marks] if marks else combs.preset_marks(an.items, preset)
        sel = [cp for cp in sel if cp in an.items and an.items[cp]["status"] in combs.SELECTABLE]
        row["notes"] = list(an.warnings) + ["%s: %s" % (combs.MARKS[cp][0], it["note"])
                                            for cp, it in sorted(an.items.items()) if it.get("note")]
        if not sel:
            present = [cp for cp, it in an.items.items() if it["status"] == "present"]
            row["status"] = "skipped"
            row["reason"] = "нечего добавлять" + (" (метки уже есть)" if present else "")
            return row
        out, info = combs.build(data, sel, kern_marks, an=an, bump_version=bump_version, tall=tall, adjust=adjust)
        if not info["verify"]["ok"]:
            row["status"] = "failed"
            row["reason"] = "сверка: " + "; ".join(c["text"] for c in info["verify"]["checks"] if not c["ok"])
            return row
        stem, ext = os.path.splitext(rel)
        dst = os.path.join(out_dir, stem + suffix + ext)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.exists(dst) and os.path.samefile(dst, src):
            raise ValueError("выходной файл совпадает с исходным")
        open(dst, "wb").write(out)
        row["sha_out"] = sha(out)
        row["status"] = "ok"
        row["added"] = ["%04X" % cp for cp in sel]
        row["variants"] = sorted({g.split(".", 1)[1] for g in info["new_glyphs"] if "." in g})
        row["estimated"] = sum(info["estimated"].values())
        row["exact"] = info.get("exact", 0)
        row["log"] = info["log"]
    except combs.Unsupported as e:
        row["status"] = "skipped"
        row["reason"] = str(e)
    except Exception as e:  # one broken font must not stop a batch of hundreds
        row["status"] = row["status"] or "failed"
        row["reason"] = "%s: %s" % (type(e).__name__, str(e).splitlines()[0] if str(e) else "")
    finally:
        row["seconds"] = round(time.time() - t0, 2)
    return row


def family_check(rows):
    fams = defaultdict(list)
    for r in rows:
        if r["status"] == "ok":
            fams[r["family"]].append(r)
    out = []
    for fam, rs in sorted(fams.items()):
        if len(rs) < 2:
            continue
        sig = defaultdict(list)
        for r in rs:
            sig[(tuple(r["added"]), tuple(r["variants"]))].append(r)
        if len(sig) == 1:
            continue
        common = max(sig, key=lambda k: len(sig[k]))
        for k, group in sig.items():
            if k == common:
                continue
            miss = sorted(set(common[0]) - set(k[0]))
            extra = sorted(set(k[0]) - set(common[0]))
            vmiss = sorted(set(common[1]) - set(k[1]))
            vextra = sorted(set(k[1]) - set(common[1]))
            parts = []
            if miss: parts.append("нет меток " + " ".join("U+" + m for m in miss))
            if extra: parts.append("лишние метки " + " ".join("U+" + m for m in extra))
            if vmiss: parts.append("нет вариантов " + " ".join("." + v for v in vmiss))
            if vextra: parts.append("лишние варианты " + " ".join("." + v for v in vextra))
            for r in group:
                out.append({"family": fam, "file": r["file"], "style": r["style"], "diff": "; ".join(parts),
                            "majority": len(sig[common]), "total": len(rs)})
    return out


def run(inputs, out_dir, preset="as_is", marks=None, kern_marks=False, jobs=None, progress=None, bump_version=False, tall="center", suffix="", adjust=None):
    fonts = find_fonts(inputs)
    out_dir = os.path.abspath(os.path.expanduser(out_dir))
    for src, _ in fonts:
        if os.path.dirname(src) == out_dir:
            raise SystemExit("Папка результата совпадает с папкой исходников — выбери другую.")
    os.makedirs(out_dir, exist_ok=True)
    rows = []
    t0 = time.time()
    jobs = jobs or max(1, (os.cpu_count() or 2) - 1)
    with ProcessPoolExecutor(max_workers=jobs) as ex:
        futs = {ex.submit(process, src, rel, out_dir, preset, marks, kern_marks, bump_version, tall, suffix, adjust): rel for src, rel in fonts}
        for i, f in enumerate(as_completed(futs), 1):
            r = f.result()
            rows.append(r)
            if progress:
                progress(i, len(fonts), r)
    rows.sort(key=lambda r: r["file"])
    meta = {"tool": "combs", "version": combs.VERSION, "fonttools": fontTools.version, "preset": preset, "bump_version": bump_version, "tall": tall, "suffix": suffix, "adjust": adjust or [],
            "marks": marks, "kern_through_marks": kern_marks, "inputs": [os.path.abspath(i) for i in inputs],
            "out": out_dir, "date": time.strftime("%Y-%m-%d %H:%M:%S"), "jobs": jobs,
            "seconds": round(time.time() - t0, 1),
            "counts": {s: sum(1 for r in rows if r["status"] == s) for s in ("ok", "skipped", "failed")}}
    fam = family_check(rows)
    from . import report as rep
    rep.write(out_dir, meta, rows, fam)
    return meta, rows, fam
