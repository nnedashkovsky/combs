"""Mark shapes from the editor: drafts and shapes drawn by hand (Golos Text and PT Sans, OFL).

A font with no hook above (Vietnamese ả) is offered drafts made of its own glyphs: the top of "?"
without its dot, and the ogonek turned over. A draft is never chosen by itself. Picked, it makes the
mark buildable: anchors on every letter, the check against the source passes, and in HarfBuzz the
hook sits above o. A shape drawn on the page comes in the shifts JSON ("shapes") and is used as is,
in a TTF and in a UFO copy; a broken one is refused; a variable font is offered neither (one outline
cannot follow the masters).

    python3 tests/test_shapes.py
"""
import io
import json
import os
import sys

import uharfbuzz as hb
from fontTools.ttLib import TTFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from core import combs  # noqa: E402

FX = os.path.join(HERE, "fixtures")
fails = []


def check(ok, text):
    print(("✓ " if ok else "✗ ") + text)
    if not ok:
        fails.append(text)


def hook_over_o(out):
    """o + U+0309 in HarfBuzz: two glyphs, the hook's ink starts above the top of o."""
    buf = hb.Buffer()
    buf.add_str("o\u0309")
    buf.guess_segment_properties()
    hb.shape(hb.Font(hb.Face(out)), buf)
    t = TTFont(io.BytesIO(out))
    names, gs = t.getGlyphOrder(), t.getGlyphSet()
    from fontTools.pens.boundsPen import BoundsPen
    if len(buf.glyph_infos) != 2:
        return False, "%d glyphs" % len(buf.glyph_infos)
    (o, m), (po, pm) = buf.glyph_infos, buf.glyph_positions
    bo, bm = BoundsPen(gs), BoundsPen(gs)
    gs[names[o.codepoint]].draw(bo)
    gs[names[m.codepoint]].draw(bm)
    gap = bm.bounds[1] + pm.y_offset - bo.bounds[3]
    return gap > 0, "gap %d" % gap


for fn in ("GolosText-Regular.ttf", "PT_Sans-Web-Regular.ttf"):
    print("—", fn)
    data = open(os.path.join(FX, fn), "rb").read()
    _, an = combs.analyze_bytes(data)
    it = an.items[0x0309]
    ids = [s["id"] for s in it.get("sources", [])]
    check(it["status"] == "none" and "draft:question" in ids, "no hook in the font: drafts offered, none chosen (%s)" % ", ".join(ids))
    check(0x0309 not in combs.preset_marks(an.items, "all"), "a draft is not taken by the presets")
    for sid in ids:
        _, an = combs.analyze_bytes(data)
        an.choose(0x0309, sid)
        out, info = combs.build(data, [0x0309], an=an, choices={0x0309: sid})
        ok, why = hook_over_o(out)
        check(info["verify"]["ok"] and ok, "%s: built, check passed, hook above o (%s)" % (sid, why))

    # a shape from the editor: the top of "?" at a third of its size, in the shifts JSON
    q = json.loads(combs.glyph_shape_json(data, "?"))
    tops = sorted(q["contours"], key=lambda c: -max(p[1] for p in c))[:1]
    small = [[[round(x / 3), round(y / 3), f] for x, y, f in c] for c in tops]
    adj = json.dumps({"rules": [], "shapes": {"0309": small}})
    _, an = combs.analyze_bytes(data, adjust=adj)
    check(an.items[0x0309]["status"] == "modified" and an.items[0x0309].get("chosen") == "custom", "a drawn shape is used by itself")
    out, info = combs.build(data, [0x0309], adjust=adj)
    ok, why = hook_over_o(out)
    check(info["verify"]["ok"] and ok, "drawn shape: built, check passed, hook above o (%s)" % why)
    pv = json.loads(combs.shape_preview_json(data, 0x0309, json.dumps(small)))
    check("preview" in pv and pv["estimated"] > 100, "editor preview: %s letters" % pv.get("estimated"))

# broken shapes are refused with a message
for bad, what in (({"0309": [[[0, 0, 1], [10, 10, 1]]]}, "two points"), ({"0309": [[[0, 0, 0], [9, 0, 0], [9, 9, 0]]]}, "no point on the curve"),
                  ({"0041": [[[0, 0, 1], [9, 0, 1], [9, 9, 1]]]}, "not a mark")):
    try:
        combs.analyze_bytes(open(os.path.join(FX, "GolosText-Regular.ttf"), "rb").read(), adjust={"shapes": bad})
        check(False, "refused: " + what)
    except ValueError as e:
        check(True, "refused: %s (%s)" % (what, str(e)[:50]))

# a variable font: neither drafts nor drawn shapes
data = open(os.path.join(FX, "GolosText-VF-test.ttf"), "rb").read()
_, an = combs.analyze_bytes(data, adjust={"shapes": {"0309": small}})
check(an.items[0x0309]["status"] == "none" and not an.items[0x0309].get("sources"), "variable font: no drafts, the drawn shape refused")

# a UFO copy takes the drawn shape
name, files = combs.files_from_zip(open(os.path.join(FX, "GolosText-Regular.ufo.zip"), "rb").read())
out_files, info, copy = combs.build_ufo(files, [0x0309], adjust={"rules": [], "shapes": {"0309": small}})
u = combs.Ufo(out_files)
check(info["verify"]["ok"] and "uni0309" in u.contents, "UFO copy: uni0309 drawn from the shape, check passed")

print("\nвсё в порядке" if not fails else "\nОШИБКИ: %d" % len(fails))
sys.exit(1 if fails else 0)
