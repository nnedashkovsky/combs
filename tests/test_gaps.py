"""An estimated mark never sits inside its letter (Golos Text and PT Sans, OFL).

Positions measured from ready-made letters repeat the font and are checked by regress.py. The ones
the tool computes have nothing to compare with, so this test sets every letter + mark pair whose
anchor was estimated with HarfBuzz and checks the boxes: a mark above starts no lower than the top of
its letter, a mark below ends no higher than its bottom. The cedilla is joined to its letter by
design and is left out. It once failed on Golos: ọ o̤ o̱ took the gap of ç (−20) and sat 20 units
inside o.

    python3 tests/test_gaps.py
"""
import os
import sys

import uharfbuzz as hb
from fontTools.pens.boundsPen import BoundsPen
from fontTools.ttLib import TTFont
import io

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from core import combs  # noqa: E402
from core.combs.catalog import MARKS, JOINED_MARKS  # noqa: E402

FONTS = ["GolosText-Regular.ttf", "PT_Sans-Web-Regular.ttf"]
fails = []


def check(ok, text):
    print(("✓ " if ok else "✗ ") + text)
    if not ok:
        fails.append(text)


for fn in FONTS:
    print("—", fn)
    data = open(os.path.join(HERE, "fixtures", fn), "rb").read()
    _, an = combs.analyze_bytes(data)
    sel = combs.preset_marks(an.items, "all")
    out, info = combs.build(data, sel, an=an)
    check(info["verify"]["ok"], "сверка с исходником")
    est = [(m, n) for (m, n), (_, exact) in an.anchors(sel).items()
           if not exact and MARKS[m][1] in ("top", "bottom") and m not in JOINED_MARKS]
    font = TTFont(io.BytesIO(out))
    gs = font.getGlyphSet()
    rev = {}
    for cp, n in font.getBestCmap().items():
        rev.setdefault(n, cp)
    hf = hb.Font(hb.Face(out))
    boxes = {}

    def box(g):
        if g not in boxes:
            p = BoundsPen(gs)
            gs[g].draw(p)
            boxes[g] = p.bounds
        return boxes[g]

    bad, n_pairs = [], 0
    for m, n in est:
        cp = rev.get(n)
        if cp is None:
            continue  # an alternate: reached only through GSUB
        text = chr(cp) + chr(m)
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(hf, buf)
        if len(buf.glyph_infos) != 2:
            continue  # composed into a ready-made letter
        (bi, bp), (mi, mp) = zip(buf.glyph_infos, buf.glyph_positions)
        if hf.glyph_to_string(bi.codepoint) != n:
            continue  # recomposed into another letter (Ś + ◌̦ → Ș + ◌́): not this anchor
        lb, mb = box(hf.glyph_to_string(bi.codepoint)), box(hf.glyph_to_string(mi.codepoint))
        if not lb or not mb:
            continue
        n_pairs += 1
        if MARKS[m][1] == "top":
            gap = mb[1] + mp.y_offset - lb[3]
        else:
            gap = lb[1] - (mb[3] + mp.y_offset)
        if gap < 0:
            bad.append("%s %d" % (text, gap))
    check(not bad, "расчётные метки не заходят в букву: %d пар%s" % (
        n_pairs, "" if not bad else " — заходят: " + ", ".join(bad[:12]) + (" …" if len(bad) > 12 else "")))

print("всё в порядке" if not fails else "ОШИБКИ: %d" % len(fails))
sys.exit(1 if fails else 0)
