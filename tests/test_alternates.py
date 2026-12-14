"""Marks attach to the alternates GSUB swaps letters for (Golos Text, OFL, changed in memory).

Bouncy and handwritten fonts swap letters for alternates by default (calt: b → b.ss02), so text shows
glyphs the cmap never names. Here b, H and i get an alternate drawn 40 units higher, swapped in by
calt; after the build every mark, above or below, must sit on the alternate 40 units higher than on
the letter, and
i's alternate must still become dotless i before a top mark.

    python3 tests/test_alternates.py
"""
import copy
import io
import os
import sys

import uharfbuzz as hb
from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.ttLib import TTFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from core import combs  # noqa: E402

SRC = os.path.join(HERE, "fixtures", "GolosText-Regular.ttf")
UP = 40
fails = []


def check(ok, text):
    print(("✓ " if ok else "✗ ") + text)
    if not ok:
        fails.append(text)


def source():
    f = TTFont(SRC)
    cm = f.getBestCmap()
    f.getGlyphOrder()
    glyf = f["glyf"]
    pairs = []
    for ch in "bHi":
        n = cm[ord(ch)]
        a = n + ".alt"
        g = copy.deepcopy(glyf[n])
        g.expand(glyf)
        if g.isComposite():
            g.components = [copy.copy(c) for c in g.components]
            for c in g.components:
                c.y += UP
        else:
            g.coordinates.translate((0, UP))
        glyf[a] = g  # also appends the name to glyf's glyph order
        f["hmtx"][a] = f["hmtx"][n]
        pairs.append((n, a))
    order = list(glyf.glyphOrder)
    f.setGlyphOrder(order)
    f["maxp"].numGlyphs = len(order)
    fea = "languagesystem DFLT dflt;\nlanguagesystem latn dflt;\nfeature calt {\n%s\n} calt;\n" % "\n".join(
        "    sub \\%s by \\%s;" % p for p in pairs)
    addOpenTypeFeaturesFromString(f, fea, tables=["GSUB"])
    b = io.BytesIO()
    f.save(b)
    return b.getvalue()


def shape(data, text, calt=True):
    font = hb.Font(hb.Face(data))
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(font, buf, {"calt": calt})
    return [(font.glyph_to_string(i.codepoint), p.x_offset, p.y_offset)
            for i, p in zip(buf.glyph_infos, buf.glyph_positions)]


data = source()
_, an = combs.analyze_bytes(data)
check(set(an.alternates().get("b", ())) == {"b.alt"}, "альтернаты из GSUB: b → %s" % an.alternates().get("b"))
marks = combs.preset_marks(an.items, "all")
out, info = combs.build(data, marks, an=an)
for text in ("b\u0300", "b\u0307", "b\u0323", "H\u0300", "H\u0301", "H\u0323"):
    on, off = shape(out, text), shape(out, text, calt=False)
    if len(on) != 2 or len(off) != 2:
        check(False, "%s: набралось одним глифом (%s)" % (text, on))
        continue
    dy = on[1][2] - off[1][2]
    dx = on[1][1] - off[1][1]
    want = UP  # the whole alternate is 40 higher, its bottom too
    check(on[0][0].endswith(".alt") and abs(dy - want) <= 2 and abs(dx) <= 2,
          "%s на альтернате %s: метка сдвинута на (%d, %d), ждём (0, %d)" % (text, on[0][0], dx, dy, want))
# i̋ has no ready-made letter, so HarfBuzz does not compose it into one before shaping
r = shape(out, "i\u030b")
check(r[0][0] == an.dotless["i"] and r[1][2] != 0, "i.alt + ◌̋ → бесточечная i (%s)" % r[0][0])

print()
if fails:
    print("Не в порядке: %d" % len(fails))
    sys.exit(1)
print("всё в порядке")
