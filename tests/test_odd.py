"""Odd fonts the corpus run found (scripts/corpus.py), rebuilt from Golos Text (OFL) so they run in CI.

Each one once crashed the tool or built a font whose marks did not work:
  - a font collection (.ttc): fontTools wanted a font number — now a clear refusal
  - post format 3, no glyph names (Arial Unicode, AppleMyungjo): read back, the new glyphs had other
    names and the hint check looked them up by the old ones
  - layout tables that name only other scripts, no DFLT and no latn (Arial Unicode): the new mark and
    ccmp features applied to no Latin letter
  - an empty comma (MGSTRLNW 0224 VF) and an empty letter (Corpus): no outline to measure
  - a glyph name with ";" (Courier New Italic: "uni1E96;"): the feature code broke on it

    python3 tests/test_odd.py
"""
import io
import os
import sys

from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.ttCollection import TTCollection
from fontTools.ttLib.tables._g_l_y_f import Glyph

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from core import combs  # noqa: E402
import harness  # noqa: E402

GOLOS = open(os.path.join(HERE, "fixtures", "GolosText-Regular.ttf"), "rb").read()
fails = []


def check(ok, text):
    print(("✓ " if ok else "✗ ") + text)
    if not ok:
        fails.append(text)


def save(t):
    b = io.BytesIO()
    t.save(b)
    return b.getvalue()


def build_ok(data, what):
    """Analyse, build every mark, check against the source; then decomposed text against the
    ready-made letters in HarfBuzz. Returns the counts."""
    try:
        _, an = combs.analyze_bytes(data)
        sel = combs.preset_marks(an.items, "all")
        out, info = combs.build(data, sel, an=an)
    except Exception as e:  # noqa: BLE001 — any exception is the failure this test is about
        check(False, "%s: %s: %s" % (what, type(e).__name__, e))
        return None
    bad = [c["text"] for c in info["verify"]["checks"] if not c["ok"]]
    check(not bad, "%s: built, check against the source passed%s" % (what, (": " + "; ".join(bad)) if bad else ""))
    return harness.marks_vs_precomposed(data, out)


base = build_ok(GOLOS, "Golos as it is")

# a collection: a clear refusal, not a crash
c = TTCollection()
c.fonts = [TTFont(io.BytesIO(GOLOS)), TTFont(io.BytesIO(GOLOS))]
b = io.BytesIO()
c.save(b)
try:
    combs.analyze_bytes(b.getvalue())
    check(False, "a .ttc is refused")
except combs.Unsupported as e:
    check("коллекция" in str(e) or "collection" in str(e), "a .ttc is refused: " + str(e)[:60] + "…")
except Exception as e:  # noqa: BLE001
    check(False, "a .ttc is refused, not %s" % type(e).__name__)

# post format 3: no glyph names in the file
t = TTFont(io.BytesIO(GOLOS))
t["post"].formatType = 3.0
r = build_ok(save(t), "post format 3 (no glyph names)")
check(r is not None and r["exact"] == base["exact"], "post format 3: decomposed text as the ready-made letters (%d)" % len(r["exact"] if r else ""))

# layout tables that name only Arabic
t = TTFont(io.BytesIO(GOLOS))
for tag in ("GSUB", "GPOS"):
    recs = t[tag].table.ScriptList.ScriptRecord
    keep = recs[-1]
    keep.ScriptTag = "arab"
    t[tag].table.ScriptList.ScriptRecord = [keep]
    t[tag].table.ScriptList.ScriptCount = 1
r = build_ok(save(t), "scripts: only arab, no DFLT and no latn")
check(r is not None and r["exact"] == base["exact"], "only arab: decomposed text as the ready-made letters (%d of %d)" % (
    len(r["exact"]) if r else 0, len(base["exact"])))

# an empty comma and an empty letter
t = TTFont(io.BytesIO(GOLOS))
cm = t.getBestCmap()
for cp in (0x2C, 0x66):  # comma, f
    t["glyf"][cm[cp]] = Glyph()
build_ok(save(t), "an empty comma and an empty f")

# a glyph name with ";" (only the post table is rewritten: every other table keeps its bytes, by id)
victim = TTFont(io.BytesIO(GOLOS)).getBestCmap()[ord("o")]  # o: a base the mark feature names
t = TTFont(io.BytesIO(GOLOS))  # only post is decompiled here
order = t.getGlyphOrder()
t.setGlyphOrder([n + ";" if n == victim else n for n in order])
t["post"].formatType = 2.0
t["post"].extraNames = []
t["post"].mapping = {}
data = save(t)
check(victim + ";" in TTFont(io.BytesIO(data)).getGlyphOrder(), "a glyph is named %s;" % victim)
build_ok(data, "a glyph name with ';'")

print("\nвсё в порядке" if not fails else "\nОШИБКИ: %d" % len(fails))
sys.exit(1 if fails else 0)
