"""Terminal entry: analyse a TTF, or build it with a preset / a list of marks.

    python3 combs_cli.py analyze Font.ttf
    python3 combs_cli.py stress Font.ttf      (Russian stress: the 20 vowels with U+0301)
    python3 combs_cli.py build Font.ufo --preset as_is   (a UFO 2 or UFO 3 source, folder or .zip: the copy gets
                                         mark glyphs, anchors and a ccmp in features.fea)
    python3 combs_cli.py build Font.designspace          (all masters at once: one set of marks, the same
                                         glyphs and anchors in each, outlines checked for compatibility)
    python3 combs_cli.py build Font.ttf --preset minimum [--kern-through-marks] [--bump-version] [--tall center|stem] [--suffix _comb] [--adjust shifts.json] [-o out.ttf]
    python3 combs_cli.py build Font.ttf --marks 0301,0308
    python3 combs_cli.py batch <файлы или папки> --out <папка> [--preset as_is] [--jobs 8]

The output keeps the file name and goes into a "combs" folder next to the input unless -o is given;
the source is never written. --bump-version adds 0.001 to the font version (head and name ID 5).
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from core import combs, batch  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["analyze", "stress", "build", "batch", "version"])
    ap.add_argument("font", nargs="*")
    ap.add_argument("--preset", default="as_is")
    ap.add_argument("--jobs", type=int)
    ap.add_argument("--marks")
    ap.add_argument("--kern-through-marks", action="store_true")
    ap.add_argument("--tall", choices=["center", "stem"], default="center",
                    help="метки над b d h k l: по центру буквы (как Brill) или над стойкой (как SF)")
    ap.add_argument("--suffix", default="", help="добавить к имени файла, например _comb; имя шрифта не меняется")
    ap.add_argument("--adjust", help="JSON со сдвигами положений меток (сохраняется со страницы)")
    ap.add_argument("--bump-version", action="store_true", help="+0.001 к версии шрифта")
    ap.add_argument("-o", "--out")
    ap.add_argument("--fea", action="store_true", help="print the generated feature code")
    a = ap.parse_args()
    try:
        adjust = combs.norm_adjust(open(a.adjust, encoding="utf-8").read()) if a.adjust else None
    except (OSError, ValueError) as e:
        sys.exit("Файл сдвигов не читается: %s" % e)
    if a.cmd == "version":
        import fontTools
        print("combs", combs.VERSION, "· fontTools", fontTools.version)
        return
    if a.cmd == "batch":
        if not a.out or not a.font:
            sys.exit("batch: нужны исходники и --out <папка>")
        marks = a.marks.split(",") if a.marks else None

        def prog(i, n, r):
            mark = {"ok": "✓", "skipped": "·", "failed": "✗"}[r["status"]]
            print("%s [%d/%d] %s %s" % (mark, i, n, r["file"], r["reason"] if r["status"] != "ok" else "+" + str(len(r["added"]))), flush=True)
        meta, rows, fam = batch.run(a.font, a.out, a.preset, marks, a.kern_through_marks, a.jobs, prog, a.bump_version, a.tall, a.suffix, adjust)
        c = meta["counts"]
        print("готово %d · пропущено %d · ошибок %d · расхождений в семействах %d · %.0f с" % (
            c["ok"], c["skipped"], c["failed"], len(fam), meta["seconds"]))
        print("→", os.path.join(meta["out"], "combs-report.html"))
        sys.exit(1 if c["failed"] else 0)
    a.font = a.font[0].rstrip("/")
    # a UFO 3 source (a .ufo folder or a .zip with one): analysed through a scratch binary,
    # written back as a copy of the source with glyphs, anchors and ccmp
    ufo_files = None
    ds_name = None  # a designspace: its file name inside ufo_files, which then hold the masters too
    try:
        if os.path.isdir(a.font) and a.font.endswith(".ufo"):
            ufo_files = combs.files_from_dir(a.font)
        elif a.font.endswith(".designspace"):
            root = os.path.dirname(os.path.abspath(a.font))
            ds_name = os.path.basename(a.font)
            ufo_files = {ds_name: open(a.font, "rb").read()}
            sources, _ = combs.parse_designspace(ufo_files[ds_name])
            for src in sources:
                fn = src["filename"].replace("\\", "/").rstrip("/")
                for p, b in combs.files_from_dir(os.path.join(root, *fn.split("/"))).items():
                    ufo_files[fn + "/" + p] = b
        elif a.font.endswith(".zip"):
            kind, _, ufo_files, ds_name = combs.project_from_zip(open(a.font, "rb").read())
        if ds_name:
            data, warns, masters, default = combs.designspace_scratch(ufo_files, ds_name)
            print("designspace: мастеров %d (%s), разбор по главному — %s; сборка — во всех" % (len(masters), ", ".join(masters), default))
        elif ufo_files is not None:
            data, warns = combs.to_ttfont(combs.Ufo(ufo_files))
        else:
            data, warns = open(a.font, "rb").read(), []
    except ValueError as e:
        sys.exit(str(e))
    for w in warns:
        print("!", w)
    if a.cmd == "analyze":
        rep = json.loads(combs.analyze_json(data, a.tall, adjust))
        print(rep["font"]["name"], "·", rep["font"]["glyphs"], "glyphs")
        way = {"advance": "середина ширины", "bbox": "середина габарита", "band": "середина верхней (нижней) полосы"}
        if rep.get("center"):
            print("расчётные якоря от:", "; ".join("%s — %s" % ({"top": "верх", "bottom": "низ"}[z], way[m])
                                                  for z, m in rep["center"].items()))
        lab = {"present": "работает", "attach": "исправим (якоря)", "extend": "исправим (докрепить)",
               "as_is": "исправим", "modified": "исправим (форма)", "none": "нечем"}
        for i in rep["items"]:
            an = i.get("anchors")
            an = " якоря %d точно / %d оценка" % (an["exact"], an["estimated"]) if an else ""
            var = " варианты " + " ".join(i["variants"]) if i["variants"] else ""
            note = "  ! " + i["note"] if i["note"] else ""
            print("U+%s %-14s %-21s %s%s%s%s" % (i["hex"], i["name"], lab[i["status"]], i["source"], var, an, note))
        return
    _, an = combs.analyze_bytes(data, a.tall, adjust)
    if a.cmd == "stress":
        r = combs.ru_stress(an)
        if not r:
            sys.exit("В шрифте нет русских гласных.")
        now = {"attached": "крепится", "unattached": "не крепится", "no_mark": "нет акута", "no_base": "нет буквы"}
        plan = {"keep": "оставить", "add": "добавить акут", "attach": "дать якоря", "none": "нечем",
                "not_planned": "не трогается"}
        print("U+0301:", r["mark"]["source"])
        for x in r["rows"]:
            pos = ""
            if "mark" in x:
                pos = " · %s · зазор %d%s" % ("по образцу" if x["mark"]["exact"] else "по расчёту", x["gap"],
                                              " — проверь" if x.get("tight") else "")
            print("  %s\u0301  %-12s → %s%s" % (x["ch"], now[x["now"]], plan[x["plan"]], pos))
        d = r["decomposed"]
        print("е + ◌̈ + ◌́:", "U+0308 есть" if d["has_0308"] else
              "U+0308 нет — CoreText (Safari, macOS) возьмёт такую ё из другого шрифта; добавить: --marks 0301,0308")
        print("гравис U+0300:", "есть" if r["grave"]["has"] else "нет (у Паратайпа тоже нет)")
        print("сборка:", "не нужна" if not combs.preset_marks(an.items, "ru_stress") else
              "./combs.sh build %s --preset ru_stress" % a.font)
        return
    marks = [int(m, 16) for m in a.marks.split(",")] if a.marks else combs.preset_marks(an.items, a.preset)
    if ufo_files is not None:
        if ds_name:
            out_files, info, _ = combs.build_designspace(ufo_files, ds_name, marks, a.kern_through_marks,
                                                         bump_version=a.bump_version, tall=a.tall, adjust=adjust)
        else:
            out_files, info, _ = combs.build_ufo(ufo_files, marks, a.kern_through_marks, bump_version=a.bump_version, tall=a.tall, adjust=adjust)
        base = os.path.basename(a.font)
        if ds_name and not a.font.endswith(".zip"):
            base = base[: -len(".designspace")]  # the copy: combs/<name>/ with the designspace and its masters
        dst = a.out or os.path.join(os.path.dirname(os.path.abspath(a.font)), "combs", base)
        if os.path.abspath(dst) == os.path.abspath(a.font):
            sys.exit("Отказ: выходной файл совпадает с исходным.")
        if dst.endswith(".zip"):
            os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
            open(dst, "wb").write(combs.zip_files(base[:-4] if base.endswith(".ufo.zip") else "Font.ufo", out_files))
        else:
            if os.path.exists(dst):
                sys.exit("Папка %s уже есть: удали её или укажи другую через -o." % dst)
            for p, b in out_files.items():
                full = os.path.join(dst, *p.split("/"))
                os.makedirs(os.path.dirname(full), exist_ok=True)
                open(full, "wb").write(b)
        for line in info["log"]:
            print("·", line)
        for c in info["verify"]["checks"]:
            print("✓" if c["ok"] else "✗", c["text"])
        print("→", dst)
        sys.exit(0 if info["verify"]["ok"] else 1)
    out, info = combs.build(data, marks, a.kern_through_marks, an=an, bump_version=a.bump_version, tall=a.tall, adjust=adjust)
    stem, ext = os.path.splitext(os.path.basename(a.font))
    dst = a.out or os.path.join(os.path.dirname(os.path.abspath(a.font)), "combs", stem + a.suffix + ext)
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    if os.path.abspath(dst) == os.path.abspath(a.font):
        sys.exit("Отказ: выходной файл совпадает с исходным.")
    open(dst, "wb").write(out)
    for line in info["log"]:
        print("·", line)
    for c in info["verify"]["checks"]:
        print("✓" if c["ok"] else "✗", c["text"])
    if a.fea:
        print(info["fea"])
    print("→", dst)
    sys.exit(0 if info["verify"]["ok"] else 1)


if __name__ == "__main__":
    main()
