"""Makes the UFO fixtures from Golos Text (SIL OFL 1.1), written with the tool's own UFO writer
(core/combs/ufo.py), so the fixtures also check that writer:

  GolosText-Regular.ufo.zip        UFO 3, quadratic outlines (from the TrueType fixture), no marks
  GolosText-Regular-cubic.ufo.zip  UFO 3, cubic outlines (from the CFF fixture), no marks
  GolosText.designspace.zip        a designspace with two masters, Regular and Wide (wdth 100–115):
                                   Wide is Regular stretched by 15%, so the two are compatible point
                                   for point (Golos Regular and Bold as fixtures are not: their
                                   accents differ in points — tests use that pair for the failure)

Each keeps the glyphs (contours as they are, composites as components), metrics, cmap and a
features.fea with the language systems; no marks and no anchors.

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

FX = os.path.join(HERE, "fixtures")


def ufo_files(src, wide=1.0):
    """wide: stretch everything horizontally (outlines, widths), which keeps the outlines compatible
    with the plain ones: a second master for a designspace."""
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
        if wide != 1:
            # contours stretched; a component keeps its own scale (its glyph is stretched already) and
            # only its offset moves
            out = []
            for op, args in rec.value:
                if op == "addComponent":
                    base, t = args
                    out.append((op, (base, (t[0], t[1], t[2], t[3], t[4] * wide, t[5]))))
                elif op in ("moveTo", "lineTo", "curveTo", "qCurveTo"):
                    out.append((op, tuple(None if p is None else (p[0] * wide, p[1]) for p in args)))
                else:
                    out.append((op, args))
            rec.value = out
        fn = ufo.glyph_file_name(n, taken)
        taken.add(fn)
        contents[n] = fn
        files["glyphs/" + fn] = ufo.new_glif(n, round(f["hmtx"][n][0] * wide), sorted(cmap.get(n, [])), rec, [])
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
    return files


def save(name, data):
    dst = os.path.join(FX, name)
    open(dst, "wb").write(data)
    print("→", dst, os.path.getsize(dst) // 1024, "KB")


def main():
    save("GolosText-Regular.ufo.zip", ufo.zip_files("GolosText-Regular.ufo", ufo_files(os.path.join(FX, "GolosText-Regular.ttf"))))
    save("GolosText-Regular-cubic.ufo.zip", ufo.zip_files("GolosText-Regular.ufo", ufo_files(os.path.join(FX, "GolosText-Regular.otf"))))
    ds = {}
    for style, wide in (("Regular", 1.0), ("Wide", 1.15)):
        files = ufo_files(os.path.join(FX, "GolosText-Regular.ttf"), wide)
        if wide != 1:
            info = plistlib.loads(files["fontinfo.plist"])
            info["styleName"] = style
            files["fontinfo.plist"] = plistlib.dumps(info)
        for p, b in files.items():
            ds["GolosText-%s.ufo/%s" % (style, p)] = b
    ds["GolosText.designspace"] = b"""<?xml version='1.0' encoding='UTF-8'?>
    <designspace format="4.1">
      <axes>
        <axis tag="wdth" name="Width" minimum="100" maximum="115" default="100"/>
      </axes>
      <sources>
        <source filename="GolosText-Regular.ufo" name="Regular" familyname="Golos Text" stylename="Regular">
          <location><dimension name="Width" xvalue="100"/></location>
        </source>
        <source filename="GolosText-Wide.ufo" name="Wide" familyname="Golos Text" stylename="Wide">
          <location><dimension name="Width" xvalue="115"/></location>
        </source>
      </sources>
    </designspace>
    """
    save("GolosText.designspace.zip", ufo.zip_files("GolosText", ds))


if __name__ == "__main__":
    main()
