"""Russian stress (preset ru_stress): the check of the 20 vowels and the build, on three cases.

  - PT Sans (OFL): U+0301 is there but attached to nothing; uniF401 over capitals → 20 × "attach"
  - Golos Text (OFL), plain fixture: no U+0301 at all → 20 × "add"
  - the Golos build from the line above, analysed again: all 20 work → the preset selects nothing

After each build every pair is shaped with HarfBuzz (and CoreText when tests/.build/ctshape is there):
the mark is a real glyph (not .notdef), it is positioned (non-zero offset), and the pair is exactly as
wide as the letter alone. Stress strings are made from explicit code points.

    python3 tests/test_ru_stress.py
"""
import json
import os
import subprocess
import sys

import uharfbuzz as hb

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from core import combs  # noqa: E402
import harness  # noqa: E402

ACUTE = "́"
VOWELS = "аеёиоуыэюя" \
         "АЕЁИОУЫЭЮЯ"  # аеёиоуыэюя АЕЁИОУЫЭЮЯ
assert VOWELS == combs.RU_VOWELS

fails = []


def check(ok, text):
    print(("✓ " if ok else "✗ ") + text)
    if not ok:
        fails.append(text)


def shape(data, text):
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(hb.Font(hb.Face(data)), buf)
    return buf.glyph_infos, buf.glyph_positions


def shaped_ok(data, path=None):
    """Every vowel + U+0301: a real mark glyph, positioned, adding no width (HarfBuzz, then CoreText)."""
    bad = []
    for v in VOWELS:
        gi, gp = shape(data, v + ACUTE)
        base_adv = sum(p.x_advance for p in shape(data, v)[1])
        if len(gi) != 2 or gi[1].codepoint == 0:
            bad.append(v + ": " + ("нет знака" if len(gi) == 2 else "%d глифов" % len(gi)))
        elif gp[1].x_offset == 0 and gp[1].y_offset == 0:
            bad.append(v + ": метка не сдвинута (не крепится)")
        elif sum(p.x_advance for p in gp) != base_adv:
            bad.append(v + ": ширина %d вместо %d" % (sum(p.x_advance for p in gp), base_adv))
    if path and harness.ct_tool():
        texts = [v + ACUTE for v in VOWELS] + list(VOWELS)
        r = subprocess.run([harness.ct_tool()], input=json.dumps({"font": path, "texts": texts}).encode(),
                           capture_output=True)
        ct = json.loads(r.stdout)
        for i, v in enumerate(VOWELS):
            if ct[i]["fallback"]:
                bad.append(v + ": CoreText подменяет шрифт")
            elif abs(ct[i]["adv"] - ct[len(VOWELS) + i]["adv"]) > 1:
                bad.append(v + ": CoreText ширина %g вместо %g" % (ct[i]["adv"], ct[len(VOWELS) + i]["adv"]))
    return bad


def tmp(name, data):
    d = os.path.join(HERE, ".build")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, name)
    open(p, "wb").write(data)
    return p


def case(title, path, want_now, want_plan):
    print("—", title)
    data = open(path, "rb").read()
    _, an = combs.analyze_bytes(data)
    r = combs.ru_stress(an)
    rows = r["rows"]
    check([x["ch"] for x in rows] == list(VOWELS), "20 гласных в порядке русского алфавита")
    check(all(x["now"] == want_now for x in rows), "сейчас: %s у всех 20 (%s)" % (want_now, " ".join(sorted({x["now"] for x in rows}))))
    check(all(x["plan"] == want_plan for x in rows), "план: %s у всех 20 (%s)" % (want_plan, " ".join(sorted({x["plan"] for x in rows}))))
    sel = combs.preset_marks(an.items, "ru_stress")
    if want_plan == "keep":
        check(sel == [], "пресет ничего не выбирает: сборка не нужна")
        return data
    check(sel == [0x0301], "пресет выбирает только U+0301")
    check(all("gap" in x for x in rows), "зазор посчитан для всех 20")
    check(not any(x.get("tight") for x in rows), "нет подозрительно малых зазоров (%s)" % " ".join(x["ch"] for x in rows if x.get("tight")))
    out, info = combs.build(data, sel, an=an)
    check(info["verify"]["ok"], "сверка с исходником")
    bad = shaped_ok(out, tmp(os.path.basename(path) + ".ru.ttf", out))
    check(not bad, "набор после сборки: знак есть, крепится, ширину не прибавляет" + (" — " + "; ".join(bad) if bad else ""))
    # ё typed in parts: HarfBuzz composes е + ◌̈ into ё when the font has ё
    gi, _ = shape(out, "ё́")
    gy, _ = shape(out, "ё́")
    check([g.codepoint for g in gi] == [g.codepoint for g in gy], "е + ◌̈ + ◌́ в HarfBuzz набирается как ё + ◌́")
    return out


case("PT Sans: акут есть, но не крепится", os.path.join(HERE, "fixtures", "PT_Sans-Web-Regular.ttf"), "unattached", "attach")
out = case("Golos: акута нет", os.path.join(HERE, "fixtures", "GolosText-Regular.ttf"), "no_mark", "add")
case("Golos после сборки: всё работает", tmp("golos-ru-built.ttf", out), "attached", "keep")
print("провалено: %d" % len(fails) if fails else "всё в порядке")
sys.exit(1 if fails else 0)
