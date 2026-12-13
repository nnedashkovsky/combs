"""UFO 3 source (tests/fixtures/GolosText-Regular.ufo.zip, Golos Text, OFL): the tool writes marks as
glyphs + anchors + ccmp into a copy, the copy compiles, and HarfBuzz sets it where the binary build
puts the marks.

    python3 tests/test_ufo.py
"""
import io
import os
import sys

import uharfbuzz as hb
from fontTools.ttLib import TTFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from core import combs  # noqa: E402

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
    names = TTFont(io.BytesIO(data)).getGlyphOrder()
    x, out = 0, []
    for i, p in zip(buf.glyph_infos, buf.glyph_positions):
        out.append((names[i.codepoint], x + p.x_offset, p.y_offset))
        x += p.x_advance
    return out, x


name, files = combs.files_from_zip(open(os.path.join(HERE, "fixtures", "GolosText-Regular.ufo.zip"), "rb").read())
src, warns = combs.to_ttfont(combs.Ufo(files))
check(not warns, "исходный UFO собирается во временный шрифт")
_, an = combs.analyze_bytes(src)
sel = combs.preset_marks(an.items, "as_is")
check(len(sel) > 10, "есть что добавить: %d меток" % len(sel))
out_files, info, copy = combs.build_ufo(files, sel)
for c in info["verify"]["checks"]:
    check(c["ok"], "сверка копии: " + c["text"])
binary, _ = combs.build(src, sel)

# the same pairs in the binary build and in the compiled copy: glyphs the same, marks within the
# spread of the per-mark offset (one anchor per letter in a source)
texts = [b + chr(m) for m in sel for b in "aeiouAEIOUnNcCszаеиоуАЕИОУ" if combs.in_languages(ord(b), m)]
worst, bad = 0, []
for t in texts:
    a, wa = shape(binary, t)
    b, wb = shape(copy, t)
    if [g for g, _, _ in a] != [g for g, _, _ in b] or wa != wb:
        bad.append(t)
        continue
    worst = max([worst] + [max(abs(p[1] - q[1]), abs(p[2] - q[2])) for p, q in zip(a, b)])
check(not bad, "копия выбирает те же глифы и ширины, что бинарная сборка (%d пар)%s" % (len(texts), (" — " + " ".join(bad[:10])) if bad else ""))
check(worst <= 25, "метки встают там же, расхождение до %d ед." % worst)
# every Russian stressed vowel attaches in the copy
loose = [v for v in combs.RU_VOWELS if (lambda r: len(r) == 2 and r[1][1:] == (shape(copy, v)[1], 0))(shape(copy, v + "́")[0])]
check(not loose, "русские ударения крепятся в копии" + (" — " + "".join(loose) if loose else ""))
# a second run on the copy adds nothing
_, an2 = combs.analyze_bytes(copy)
again = combs.preset_marks(an2.items, "as_is")
check(not again, "повторный прогон по копии ничего не добавляет%s" % ((": " + " ".join("U+%04X" % c for c in again)) if again else ""))
print("провалено: %d" % len(fails) if fails else "всё в порядке")
sys.exit(1 if fails else 0)
