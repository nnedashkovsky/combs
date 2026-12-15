"""Regression run: build every fixture and compare with tests/expected.json.

    python3 tests/regress.py            run, fail on anything worse or unexpectedly different
    python3 tests/regress.py --update   accept the current results as the new reference

What fails a run: a failed build or comparison with the source, an OTS rejection, a kern pair that moved,
an old mark that moved, fewer exact letters than before, a letter that newly renders differently, or a
change in the set of glyphs the tool adds (that one is often intended: review it, then --update).
Fixtures whose file is missing on this machine are skipped and said so.
"""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import fontTools  # noqa: E402
from core import combs  # noqa: E402
import harness  # noqa: E402

EXPECTED = os.path.join(HERE, "expected.json")


def run_one(fx):
    path = os.path.expanduser(fx["path"])
    if not os.path.isabs(path):
        path = os.path.join(HERE, path)
    if not os.path.exists(path):
        return None
    data = open(path, "rb").read()
    t0 = time.time()
    _, an = combs.analyze_bytes(data)
    sel = combs.preset_marks(an.items, fx.get("preset", "as_is"))
    r = {"sha_in": combs_sha(data), "added": ["%04X" % c for c in sel]}
    if not sel:
        r.update(new_glyphs=[], verify=True, ots=True, seconds=round(time.time() - t0, 2))
        return r
    out, info = combs.build(data, sel, an=an)
    r["seconds"] = round(time.time() - t0, 2)
    r["new_glyphs"] = info["new_glyphs"]
    r["verify"] = info["verify"]["ok"]
    r["verify_failed"] = [c["text"] for c in info["verify"]["checks"] if not c["ok"]]
    r["ots"], r["ots_msg"] = harness.ots_ok(out)
    # shapers get plain sfnt: HarfBuzz does not read WOFF/WOFF2 by itself
    data, _ = combs.unwrap(data)
    out, _ = combs.unwrap(out)
    r["marks"] = harness.marks_vs_precomposed(data, out)
    r["kern"] = harness.kern_pairs_kept(data, out)
    r["old_marks"] = harness.old_marks_kept(data, out)
    r["ct"] = harness.coretext_vs_harfbuzz(out)
    r["ct_kern"] = harness.coretext_kern_kept(data, out)
    r["width"] = harness.marks_add_width(data, out)
    r["masters"] = harness.per_master(data, out)
    return r


def combs_sha(b):
    import hashlib
    return hashlib.sha256(b).hexdigest()[:16]


def compare(fid, cur, exp):
    bad, notes = [], []
    if not cur.get("verify", True):
        bad.append("сверка с исходником: " + "; ".join(cur.get("verify_failed", [])))
    if not cur.get("ots", True):
        bad.append("OTS: " + cur.get("ots_msg", ""))
    if cur.get("kern", {}).get("moved"):
        bad.append("кернинг сдвинулся: " + cur["kern"]["moved"])
    if cur.get("old_marks", {}).get("moved"):
        bad.append("старые метки сдвинулись: " + cur["old_marks"]["moved"])
    ct = cur.get("ct")
    if ct:
        if ct["differ"]:
            bad.append("CoreText ставит иначе, чем HarfBuzz: " + ct["differ"][:120])
        if ct["glyphs"]:
            bad.append("CoreText выбирает другие знаки: " + ct["glyphs"][:120])
        if ct["fallback"]:
            bad.append("CoreText подменяет шрифт: " + ct["fallback"][:120])
        if ct["unattached"]:
            notes.append("метка ни к чему не крепится (ни в исходнике, ни у нас), CoreText ставит её по своей прикидке: %d — %s"
                         % (len(ct["unattached"].split()), ct["unattached"][:80]))
    for loc, mm in (cur.get("masters") or {}).items():
        em_ = ((exp or {}).get("masters") or {}).get(loc, {})
        if len(mm["exact"]) + len(mm["near"]) + len(mm["width_only"]) < len(em_.get("exact", "")) + len(em_.get("near", "")) + len(em_.get("width_only", "")):
            bad.append("мастер %s: совпадений с готовыми буквами меньше, чем в эталоне" % loc)
        worse_ = sorted(set(mm["differ"]) - set(em_.get("differ", ""))) if em_ else []
        if worse_:
            bad.append("мастер %s: новые расхождения: %s" % (loc, "".join(worse_)))
        if mm.get("ct") and (mm["ct"]["differ"] or mm["ct"]["glyphs"]):
            bad.append("мастер %s: CoreText ставит иначе, чем HarfBuzz: %s" % (loc, (mm["ct"]["differ"] + " " + mm["ct"]["glyphs"])[:120]))
    if (cur.get("width") or {}).get("wider"):
        bad.append("метка прибавляет ширину букве: " + cur["width"]["wider"][:120])
    if cur.get("ct_kern", {}) and cur["ct_kern"].get("moved"):
        bad.append("CoreText: кернинг сдвинулся: " + cur["ct_kern"]["moved"])
    if exp is None:
        notes.append("нет эталона — запусти с --update")
        return bad, notes
    if exp.get("sha_in") != cur.get("sha_in"):
        notes.append("исходный файл другой, чем при записи эталона")
    if cur.get("added") != exp.get("added"):
        bad.append("набор меток изменился: было %s, стало %s" % (
            " ".join(exp.get("added", [])), " ".join(cur.get("added", []))))
    if cur.get("new_glyphs") != exp.get("new_glyphs"):
        bad.append("набор добавляемых знаков изменился: было %s, стало %s" % (
            " ".join(exp.get("new_glyphs", [])), " ".join(cur.get("new_glyphs", []))))
    cm, em = cur.get("marks", {}), exp.get("marks", {})
    if len(cm.get("exact", "")) < len(em.get("exact", "")):
        bad.append("точных букв меньше: %d вместо %d" % (len(cm.get("exact", "")), len(em.get("exact", ""))))
    worse = sorted(set(cm.get("differ", "")) - set(em.get("differ", "")) - set(em.get("untestable", "")))
    if worse:
        bad.append("новые расхождения: " + "".join(worse))
    better = sorted(set(em.get("differ", "")) - set(cm.get("differ", "")))
    if better:
        notes.append("стало лучше: " + "".join(better) + " — можно обновить эталон")
    return bad, notes


def main():
    update = "--update" in sys.argv
    fixtures = json.load(open(os.path.join(HERE, "fixtures.json"), encoding="utf-8"))
    # fonts that may not be named in public (client fonts): their paths live in an untracked file
    local = os.path.join(HERE, "fixtures.local.json")
    if os.path.exists(local):
        fixtures += json.load(open(local, encoding="utf-8"))
    expected = json.load(open(EXPECTED, encoding="utf-8")) if os.path.exists(EXPECTED) else {}
    results = dict(expected.get("fixtures", {}))
    failed = 0
    print("combs %s · fontTools %s" % (combs.VERSION, fontTools.version))
    for fx in fixtures:
        cur = run_one(fx)
        if cur is None:
            print("·  %-17s пропущен: нет файла %s" % (fx["id"], fx["path"]))
            continue
        bad, notes = compare(fx["id"], cur, expected.get("fixtures", {}).get(fx["id"]))
        m = cur.get("marks", {})
        ct = cur.get("ct")
        summary = "точно %d · ≤2 ед. %d · ширина %d · иначе %d · kern %d пар · %s · %.1f с" % (
            len(m.get("exact", "")), len(m.get("near", "")), len(m.get("width_only", "")), len(m.get("differ", "")),
            cur.get("kern", {}).get("pairs", 0),
            ("CoreText %d/%d" % (ct["same"], ct["checked"])) if ct else "CoreText —", cur.get("seconds", 0))
        if cur.get("masters"):
            summary += " · мастера: " + ", ".join("%s точно %d%s" % (k, len(v["exact"]), (" (только ширина %d)" % len(v["width_only"])) if v["width_only"] else "")
                                                for k, v in cur["masters"].items())
        mark = "✓" if not bad else "✗"
        print("%s  %-17s %s" % (mark, fx["id"], summary))
        for b in bad:
            print("     ✗ " + b)
        for n in notes:
            print("     · " + n)
        if bad and not update:
            failed += 1
        results[fx["id"]] = cur
    if update:
        json.dump({"version": combs.VERSION, "fonttools": fontTools.version, "date": time.strftime("%Y-%m-%d"),
                   "fixtures": results}, open(EXPECTED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("эталон обновлён →", EXPECTED)
        return 0
    print("провалено: %d" % failed if failed else "всё в порядке")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
