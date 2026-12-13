"""Makes tests/fixtures/GolosText-Regular.ufo.zip: Golos Text (SIL OFL 1.1) as a UFO 3 source, zipped —
the plain fixture's glyphs (contours as they are, composites as components), metrics, cmap, a
features.fea with the language systems, no marks and no anchors. Written with the tool's own UFO
writer (core/combs/ufo.py), so the fixture also checks that writer.

    python3 tests/make_ufo_fixture.py
"""
import os
import plistlib
import sys

from fontTools.pens.recordingPen import RecordingPen
from fontTools.ttLib import TTFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from core.combs import ufo  # noqa: E402

src = os.path.join(HERE, "fixtures", "GolosText-Regular.ttf")
dst = os.path.join(HERE, "fixtures", "GolosText-Regular.ufo.zip")

f = TTFont(src)
gs = f.getGlyphSet()
cmap = {}
for cp, n in f.getBestCmap().items():
    cmap.setdefault(n, []).append(cp)
order = f.getGlyphOrder()
files, contents, taken = {}, {}, set()
for n in order:
    rec = RecordingPen()
    gs[n].draw(rec)
    fn = ufo.glyph_file_name(n, taken)
    taken.add(fn)
    contents[n] = fn
    files["glyphs/" + fn] = ufo.new_glif(n, f["hmtx"][n][0], sorted(cmap.get(n, [])), rec, [])
files["glyphs/contents.plist"] = plistlib.dumps(contents)
files["metainfo.plist"] = plistlib.dumps({"creator": "combs tests/make_ufo_fixture.py", "formatVersion": 3})
files["layercontents.plist"] = plistlib.dumps([["public.default", "glyphs"]])
os2, hhea, name = f["OS/2"], f["hhea"], f["name"]
files["fontinfo.plist"] = plistlib.dumps({
    "familyName": name.getDebugName(1), "styleName": name.getDebugName(2), "unitsPerEm": f["head"].unitsPerEm,
    "ascender": hhea.ascent, "descender": hhea.descent, "xHeight": os2.sxHeight, "capHeight": os2.sCapHeight,
    "italicAngle": 0, "versionMajor": 1, "versionMinor": 0})
files["lib.plist"] = plistlib.dumps({"public.glyphOrder": order})
files["features.fea"] = b"languagesystem DFLT dflt;\nlanguagesystem latn dflt;\nlanguagesystem cyrl dflt;\n"
open(dst, "wb").write(ufo.zip_files("GolosText-Regular.ufo", files))
print("→", dst, os.path.getsize(dst) // 1024, "KB,", len(order), "glyphs")
