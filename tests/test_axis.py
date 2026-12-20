"""The letter's axis, moved by hand (PT Sans, OFL).

Estimated marks hang from one x per letter and zone, each with its own shift. A rule
{"mark": "*", "zone": "top", "group": "cp:006F", "dx": 12} moves the top axis of o: every estimated
top mark on o moves by 12, the marks measured from ready-made letters (ó ö) stay where the font has
them, the bottom marks follow until the bottom axis gets a move of its own. The sheet draws the axis
where the marks hang from.

    python3 tests/test_axis.py
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from core import combs  # noqa: E402
from core.combs.catalog import MARKS  # noqa: E402

DATA = open(os.path.join(HERE, "fixtures", "PT_Sans-Web-Regular.ttf"), "rb").read()
TOP = {"mark": "*", "zone": "top", "group": "cp:006F", "dx": 12}
BOTTOM = {"mark": "*", "zone": "bottom", "group": "cp:006F", "dx": -5}
fails = []


def check(ok, text):
    print(("✓ " if ok else "✗ ") + text)
    if not ok:
        fails.append(text)


def anchors(adjust):
    _, an = combs.analyze_bytes(DATA, adjust=adjust)
    return an.anchors(combs.preset_marks(an.items, "all"))


a0, a1, a2 = anchors(None), anchors([TOP]), anchors([TOP, BOTTOM])
on_o = sorted(k for k in a0 if k[1] == "o" and MARKS[k[0]][1] in ("top", "bottom"))
moved = {k: a1[k][0][0] - a0[k][0][0] for k in on_o}
est_top = [k for k in on_o if MARKS[k[0]][1] == "top" and not a0[k][1]]
meas = [k for k in on_o if a0[k][1]]
bottom = [k for k in on_o if MARKS[k[0]][1] == "bottom" and not a0[k][1]]
check(est_top and all(moved[k] == 12 for k in est_top), "top axis +12: %d estimated top marks on o moved by 12" % len(est_top))
check(meas and all(moved[k] == 0 for k in meas), "%d measured marks on o stay (ó ö …)" % len(meas))
check(bottom and all(moved[k] == 12 for k in bottom), "%d bottom marks follow the top axis" % len(bottom))
check(all(a2[k][0][0] - a0[k][0][0] == -5 for k in bottom) and all(a2[k][0][0] - a0[k][0][0] == 12 for k in est_top),
      "the bottom axis moved on its own (-5), the top one stays +12")
check(all(a1[k][0][1] == a0[k][0][1] for k in on_o), "the axis moves only sideways: heights unchanged")
other = [k for k in a0 if k[1] == "n"]
check(all(a1[k] == a0[k] for k in other), "other letters untouched")

# the sheet: the axis is drawn where the estimated marks hang from, moved with the rule
for adj, d in ((None, 0), ([TOP], 12)):
    p = json.loads(combs.proof_json(DATA, [0x030A], adjust=adj, with_glyphs=False))
    at = p["marks"][0]["at"][str(ord("o"))]
    _, an = combs.analyze_bytes(DATA)
    x0, _ = an.axis_line("o", "top", ord("o"))
    check(abs(at[6][0] - (x0 + d)) < 0.6, "sheet: axis of o at %.1f (%+d)" % (at[6][0], d))

# a dy on an axis rule is dropped, a wrong zone is refused
check(combs.norm_adjust([dict(TOP, dy=30)])[0]["dy"] == 0, "an axis has no vertical move")
try:
    combs.norm_adjust([dict(TOP, zone="left")])
    check(False, "a wrong zone is refused")
except ValueError:
    check(True, "a wrong zone is refused")

print("\nвсё в порядке" if not fails else "\nОШИБКИ: %d" % len(fails))
sys.exit(1 if fails else 0)
