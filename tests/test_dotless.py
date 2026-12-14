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
# A variable font: a dotless i cut out of i's outlines would not vary. When the font's í is a
# composite of its ı and an accent, the dotless i under new marks is í without the accent: offsets,
# width and variations as in í at every master (spile-soft_condensed_vf: ı 170, i and í 160, and
# í 110 against i 100 at the narrow master; it once failed with dotlessi.combs missing).
print("— вариативный шрифт, ı шире i, í составная из ı и акута")
f = TTFont(os.path.join(HERE, "fixtures", "GolosText-VF-test.ttf"))
dl = f.getBestCmap()[0x0131]
f["hmtx"][dl] = (f["hmtx"][dl][0] + 80, f["hmtx"][dl][1])
b = io.BytesIO()
f.save(b)
data = b.getvalue()
_, an = combs.analyze_bytes(data)
syn = an.dotless["i"]
check(an.synthetic.get(syn) == "iacute", "бесточечная i: %s = %s без акцента" % (syn, an.synthetic.get(syn)))
try:
    out, info = combs.build(data, combs.preset_marks(an.items, "all"), an=an)
    check(info["verify"]["ok"], "сборка и сверка с исходником")
    font = hb.Font(hb.Face(out))
    for wght in (400, 550, 700):
        font.set_variations({"wght": wght})
        res = {}
        for t in ("í", "ǐ", "\u0456\u0301"):
            buf = hb.Buffer()
            buf.add_str(t)
            buf.guess_segment_properties()
            hb.shape(font, buf)
            res[t] = (sum(p.x_advance for p in buf.glyph_positions), font.glyph_to_string(buf.glyph_infos[0].codepoint))
        want = res["í"][0]
        bad = {t: v for t, v in res.items() if t != "í" and (v[0] != want or v[1] != syn)}
        check(not bad, "wght %d: ǐ і́ на %s шириной с í (%d)%s" % (wght, syn, want, (": " + repr(bad)) if bad else ""))
except ValueError as e:
    check(False, "сборка: %s" % str(e).split("\n")[0])
print("провалено: %d" % len(fails) if fails else "всё в порядке")
sys.exit(1 if fails else 0)
