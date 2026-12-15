"""Estimated anchors land where the font's own designer put them (Golos Text and PT Sans, OFL).

Every accented letter the font already has (á ö Å …) is predicted from the others, as if it were
missing: its centre by each way of Analysis.center_x plus the median shift of the same mark on letters
of the same case. The way the tool chose for the font must miss by no more than the way used before
0.8.2 (middle of the top band) and by no more than 10 units per 1000 in the median. On 225 fonts the
middle of the advance missed by 4.5, the band by 7.0, the choice per font by 3.8 (docs/REFERENCES.md).

    python3 tests/test_centers.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from core import combs  # noqa: E402

FONTS = ["GolosText-Regular.ttf", "GolosText-Bold.ttf", "PT_Sans-Web-Regular.ttf"]
fails = []


def check(ok, text):
    print(("✓ " if ok else "✗ ") + text)
    if not ok:
        fails.append(text)


for fn in FONTS:
    print("—", fn)
    data = open(os.path.join(HERE, "fixtures", fn), "rb").read()
    _, an = combs.analyze_bytes(data)
    for zone in ("top", "bottom"):
        err = an.center_errors(zone)
        if not err:
            print("  %s: few measured letters, middle of the advance" % zone)
            continue
        way = an.choose_center(zone)
        line = ", ".join("%s %.1f" % (m, e) for m, e in err.items())
        check(err[way] <= err["band"] + 1e-9 and err[way] <= 10, "%s: %s chosen (%s)" % (zone, way, line))

# a variable font: every master takes the default master's way, so anchors do not jump between them
data = open(os.path.join(HERE, "fixtures", "GolosText-VF-test.ttf"), "rb").read()
_, an = combs.analyze_bytes(data)
an.anchors(combs.preset_marks(an.items, "all"))
masters = combs.master_analyses(data, an.font, an.tall, None, None, an.center)
for _, ak in masters:
    ak.anchors(combs.preset_marks(ak.items, "all"))
check(all(ak.center == an.center for _, ak in masters), "variable font: one way in %d masters (%s)" % (
    len(masters), an.center))

print("\nвсё в порядке" if not fails else "\nОШИБКИ: %d" % len(fails))
sys.exit(1 if fails else 0)
