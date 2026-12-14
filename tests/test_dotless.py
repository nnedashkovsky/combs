"""Dotless i under top marks keeps the width the font wants (Golos Text, OFL, changed in memory).

  - ı wider than i, while í ì î ï are as wide as i: the tool makes its own dotless i from i's own
    outlines, so ǐ (no ready-made letter) is as wide as í;
  - ı wider than i and í ì î ï as wide as ı (Arial Narrow does this): the font's ı is right, ǐ
    follows it.

    python3 tests/test_dotless.py
"""
import io
import os
import sys

import uharfbuzz as hb
from fontTools.ttLib import TTFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from core import combs  # noqa: E402

SRC = os.path.join(HERE, "fixtures", "GolosText-Regular.ttf")
fails = []


def check(ok, text):
    print(("✓ " if ok else "✗ ") + text)
    if not ok:
        fails.append(text)


def adv(data, text):
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(hb.Font(hb.Face(data)), buf)
    return sum(p.x_advance for p in buf.glyph_positions)


def variant(widen_accented):
    f = TTFont(SRC)
    cm = f.getBestCmap()
    dl = cm[0x0131]
    w, lsb = f["hmtx"][dl]
    f["hmtx"][dl] = (w + 80, lsb)
    if widen_accented:
        for c in "íìîï":
            if ord(c) in cm:
                g = cm[ord(c)]
                f["hmtx"][g] = (f["hmtx"][g][0] + 80, f["hmtx"][g][1])
    b = io.BytesIO()
    f.save(b)
    return b.getvalue(), f["hmtx"][cm[0x69]][0], w + 80


for widen, title in ((False, "ı шире i, а í ì î ï шириной с i"), (True, "ı шире i, и í ì î ï шириной с ı")):
    print("—", title)
    data, wi, wd = variant(widen)
    _, an = combs.analyze_bytes(data)
    own = an.dotless["i"] in an.synthetic
    check(own != widen, "бесточечная i: %s (%s)" % ("своя, из контуров i" if own else "ı шрифта", an.dotless["i"]))
    out, info = combs.build(data, combs.preset_marks(an.items, "as_is"), an=an)
    check(info["verify"]["ok"], "сверка с исходником")
    want = wd if widen else wi
    got = adv(out, "ǐ")
    check(got == want, "ǐ шириной %d (нужно %d, как у í этого шрифта)" % (got, want))
    check(adv(out, "ı") == wd, "ı шрифта не изменилась (%d)" % adv(out, "ı"))
# A variable font gets no dotless i of its own (it would not vary): the font's ı is used, even when
# it is wider than i (spile-soft_condensed_vf: ı 170, i 160 once failed with dotlessi.combs missing)
print("— вариативный шрифт, ı шире i")
f = TTFont(os.path.join(HERE, "fixtures", "GolosText-VF-test.ttf"))
dl = f.getBestCmap()[0x0131]
f["hmtx"][dl] = (f["hmtx"][dl][0] + 80, f["hmtx"][dl][1])
b = io.BytesIO()
f.save(b)
data = b.getvalue()
_, an = combs.analyze_bytes(data)
check(an.dotless["i"] == dl and not an.synthetic, "бесточечная i: ı шрифта (%s)" % an.dotless["i"])
try:
    out, info = combs.build(data, combs.preset_marks(an.items, "all"), an=an)
    check(info["verify"]["ok"], "сборка и сверка с исходником")
    buf = hb.Buffer()
    buf.add_str("i\u030C")
    buf.guess_segment_properties()
    font = hb.Font(hb.Face(out))
    hb.shape(font, buf)
    names = [font.glyph_to_string(g.codepoint) for g in buf.glyph_infos]
    check(names[0] == dl, "i + ◌̌ → %s" % " + ".join(names))
except ValueError as e:
    check(False, "сборка: %s" % str(e).split("\n")[0])
print("провалено: %d" % len(fails) if fails else "всё в порядке")
sys.exit(1 if fails else 0)
