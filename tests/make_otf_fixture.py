"""Makes tests/fixtures/GolosText-Regular.otf: Golos Text (SIL OFL 1.1) with CFF outlines instead of glyf,
so the CFF path of the tool is tested on a font with no combining marks. The quadratic outlines are
converted to cubic exactly (T2CharStringPen); every other table is kept, TrueType hinting dropped.

    python3 tests/make_otf_fixture.py
"""
import os

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.ttLib import TTFont

HERE = os.path.dirname(os.path.abspath(__file__))
src = os.path.join(HERE, "fixtures", "GolosText-Regular.ttf")
dst = os.path.join(HERE, "fixtures", "GolosText-Regular.otf")

font = TTFont(src)
gs = font.getGlyphSet()
order = font.getGlyphOrder()
charstrings = {}
for n in order:
    pen = T2CharStringPen(font["hmtx"][n][0], gs)
    gs[n].draw(pen)
    charstrings[n] = pen.getCharString()
ps = font["name"].getDebugName(6) or "GolosText-Regular"
fb = FontBuilder(font=font)
fb.isTTF = False  # the source is TrueType; the result is not
fb.setupCFF(ps, {"FullName": font["name"].getDebugName(4) or ps}, charstrings, {})
for t in ("glyf", "loca", "fpgm", "prep", "cvt ", "gasp", "hdmx", "LTSH", "DSIG"):
    if t in font:
        del font[t]
font["maxp"].tableVersion = 0x00005000
font.sfntVersion = "OTTO"
font["post"].formatType = 3.0
font.save(dst)
print("→", dst, os.path.getsize(dst) // 1024, "KB")
