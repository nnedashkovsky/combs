"""UFO sources (fixtures from Golos Text, OFL): the tool writes marks as glyphs + anchors + ccmp into a
copy, the copy compiles, HarfBuzz sets it where the binary build puts the marks, and a real compiler
(ufo2ft, what fontmake runs) agrees when it is installed.

  - UFO 3, quadratic: the copy, its typesetting, a second run adds nothing, ufo2ft agrees
  - UFO 3, cubic: new marks are cubic, as the source
  - UFO 2: anchors as one-point contours, the copy reads back
  - a source whose marks call the anchor "above": new marks follow it, no parallel "top"
  - designspace, compatible masters: one glyph set, compatible outlines, ufo2ft builds a variable font
  - designspace, Golos Regular + Bold (their accents differ in points): the check says so

    python3 tests/test_ufo.py
"""
import io
import json
import os
import plistlib
import re
import sys
import tempfile

import uharfbuzz as hb
from fontTools.ttLib import TTFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from core import combs  # noqa: E402
from core.combs import ufo  # noqa: E402
import make_ufo_fixture  # noqa: E402

FX = os.path.join(HERE, "fixtures")
fails = []


def check(ok, text):
    print(("✓ " if ok else "✗ ") + text)
    if not ok:
        fails.append(text)


def shape(data, text):
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(hb.Font(hb.Face(data)), buf)
    names = TTFont(io.BytesIO(data)).getGlyphOrder()
    x, out = 0, []
    for i, p in zip(buf.glyph_infos, buf.glyph_positions):
        out.append((names[i.codepoint], x + p.x_offset, p.y_offset))
        x += p.x_advance
    return out, x


def write_dir(files, root):
    for p, b in files.items():
        full = os.path.join(root, *p.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        open(full, "wb").write(b)
    return root


try:  # the real compiler, when it is there
    import ufo2ft
    import ufoLib2
except Exception:  # noqa: BLE001
    ufo2ft = None

PAIRS_BASES = "aeiouAEIOUnNcCszаеиоуАЕИОУ"

# ---------------------------------------------------------------- UFO 3, quadratic
print("— UFO 3, квадратичный")
name, files = combs.files_from_zip(open(os.path.join(FX, "GolosText-Regular.ufo.zip"), "rb").read())
src, warns = combs.to_ttfont(combs.Ufo(files))
check(not warns, "исходный UFO собирается во временный шрифт")
_, an = combs.analyze_bytes(src)
sel = combs.preset_marks(an.items, "as_is")
check(len(sel) > 10, "есть что добавить: %d меток" % len(sel))
out_files, info, copy = combs.build_ufo(files, sel)
for c in info["verify"]["checks"]:
    check(c["ok"], "сверка копии: " + c["text"])
cu = combs.Ufo(out_files)
types = {p[2] for g in info["new_glyphs"] for c in cu.glyph(g)["contours"] for p in c}
check("qcurve" in types and "curve" not in types, "новые метки квадратичные, как исходник (%s)" % " ".join(sorted(t or "off" for t in types)))
binary, _ = combs.build(src, sel)
texts = [b + chr(m) for m in sel for b in PAIRS_BASES if combs.in_languages(ord(b), m)]
worst, bad = 0, []
for t in texts:
    a, wa = shape(binary, t)
    b, wb = shape(copy, t)
    if [g for g, _, _ in a] != [g for g, _, _ in b] or wa != wb:
        bad.append(t)
        continue
    worst = max([worst] + [max(abs(p[1] - q[1]), abs(p[2] - q[2])) for p, q in zip(a, b)])
check(not bad, "копия выбирает те же глифы и ширины, что бинарная сборка (%d пар)%s" % (len(texts), (" — " + " ".join(bad[:10])) if bad else ""))
check(worst <= 25, "метки встают там же, расхождение до %d ед." % worst)
loose = [v for v in combs.RU_VOWELS if all(p[1:] == (shape(copy, v)[1], 0) for p in shape(copy, v + "́")[0][1:])]
check(not loose, "русские ударения крепятся в копии" + (" — " + "".join(loose) if loose else ""))
_, an2 = combs.analyze_bytes(copy)
again = combs.preset_marks(an2.items, "as_is")
check(not again, "повторный прогон по копии ничего не добавляет%s" % ((": " + " ".join("U+%04X" % c for c in again)) if again else ""))
if ufo2ft:
    with tempfile.TemporaryDirectory() as d:
        real = io.BytesIO()
        ufo2ft.compileTTF(ufoLib2.Font.open(write_dir(out_files, os.path.join(d, "copy.ufo"))), removeOverlaps=False).save(real)
        real = real.getvalue()
    diff = [t for t in texts if shape(real, t) != shape(copy, t)]
    check(not diff, "ufo2ft (fontmake) собирает копию так же, как модель инструмента (%d пар)%s" % (len(texts), (" — " + " ".join(diff[:10])) if diff else ""))
else:
    print("· ufo2ft не установлен — сверка с настоящим компилятором пропущена")

# a second run on the copy, with a mark the first did not add: the old combs lookups stay, the new
# ones get free names, the copy still compiles with its features (i + ◌̏ goes to dotless i)
of_r, info_r, copy_r = combs.build_ufo(out_files, [0x030F])
check(info_r["verify"]["ok"], "второй прогон по копии с новой меткой: сверка")
check(b"combs_ccmp_2" in of_r["features.fea"] or 0x030F not in [cp for cp in sel], "имена новых лукапов не совпадают со старыми")
o, _ = shape(copy_r, "i\u030F")
check(o[0][0] != "i" and (o[1][1], o[1][2]) != (shape(copy_r, "i")[1], 0), "i + двойной гравис крепится после второго прогона")

# ---------------------------------------------------------------- UFO 3, cubic
print("— UFO 3, кубический")
name, files_c = combs.files_from_zip(open(os.path.join(FX, "GolosText-Regular-cubic.ufo.zip"), "rb").read())
src_c, _ = combs.to_ttfont(combs.Ufo(files_c))
_, an_c = combs.analyze_bytes(src_c)
of_c, info_c, copy_c = combs.build_ufo(files_c, combs.preset_marks(an_c.items, "as_is"))
check(info_c["verify"]["ok"], "сверка копии")
uc = combs.Ufo(of_c)
types = {p[2] for g in info_c["new_glyphs"] for c in uc.glyph(g)["contours"] for p in c}
check("curve" in types and "qcurve" not in types, "новые метки кубические, как исходник (%s)" % " ".join(sorted(t or "off" for t in types)))

# ---------------------------------------------------------------- UFO 2
print("— UFO 2")
files2 = {p: b for p, b in files.items() if p != "layercontents.plist"}
files2["metainfo.plist"] = plistlib.dumps({"creator": "test", "formatVersion": 2})
for p in list(files2):
    if p.endswith(".glif"):
        files2[p] = files2[p].replace(b'format="2"', b'format="1"')
of2, info2, copy2 = combs.build_ufo(files2, sel)
check(info2["verify"]["ok"], "сверка копии UFO 2")
u2 = combs.Ufo(of2)
a_txt = of2["glyphs/" + u2.contents["a"]].decode()
check('type="move" name="top"' in a_txt and "<anchor" not in a_txt, "якоря в UFO 2 — контуры из одной точки")
check(dict((n, (x, y)) for n, x, y in u2.glyph("a")["anchors"]) == dict((n, (x, y)) for n, x, y in cu.glyph("a")["anchors"]),
      "якоря UFO 2 читаются обратно и совпадают с UFO 3")
_, an3 = combs.analyze_bytes(copy2)
check(not combs.preset_marks(an3.items, "as_is"), "повторный прогон по копии UFO 2 ничего не добавляет")

# ---------------------------------------------------------------- the source's own anchor names
print("— свои имена якорей в исходнике")
named = {}
for p, b in out_files.items():
    if p.endswith(".glif"):
        b = re.sub(rb'name="(_?)top"', rb'name="\1above"', b)
    named[p] = b
cont = plistlib.loads(named["glyphs/contents.plist"])
fn = cont.pop("uni0302")
fncase = cont.pop("uni0302.case", None)
named = {p: b for p, b in named.items() if p not in ("glyphs/" + fn, "glyphs/%s" % fncase)}
named["glyphs/contents.plist"] = plistlib.dumps(cont)
lib = plistlib.loads(named["lib.plist"])
lib["public.glyphOrder"] = [g for g in lib["public.glyphOrder"] if g not in ("uni0302", "uni0302.case")]
lib["public.openTypeCategories"].pop("uni0302", None)
lib["public.openTypeCategories"].pop("uni0302.case", None)
named["lib.plist"] = plistlib.dumps(lib)
named["features.fea"] = named["features.fea"].split(b"\n# combs")[0] + b"\n"
un = combs.Ufo(named)
check(ufo.anchor_convention(un)["top"] == "above", "соглашение исходника прочитано: верхний якорь — above")
srcn, _ = combs.to_ttfont(un)
_, ann = combs.analyze_bytes(srcn)
ofn, infon, copyn = combs.build_ufo(named, [0x0302])
check(infon["verify"]["ok"], "сверка копии")
un2 = combs.Ufo(ofn)
names302 = {n for n, _, _ in un2.glyph("uni0302")["anchors"]}
tops = [g for g in un2.order if "top" in {n for n, _, _ in un2.glyph(g)["anchors"]}]
check("_above" in names302 and "_top" not in names302, "новая метка получила _above (%s)" % " ".join(sorted(names302)))
check(not tops, "параллельных якорей top нет%s" % ((": " + " ".join(tops[:8])) if tops else ""))
o, _ = shape(copyn, "n\u0302")  # no ready-made n with circumflex: the pair goes through the anchors
check(len(o) == 2 and (o[1][1], o[1][2]) != (shape(copyn, "n")[1], 0), "n + циркумфлекс крепится через above")

# ---------------------------------------------------------------- designspace
print("— designspace, совместимые мастера")
data = open(os.path.join(FX, "GolosText.designspace.zip"), "rb").read()
z, infod, copyd = combs.build_ufo_json(data, sel)
infod = json.loads(infod)
for c in infod["verify"]["checks"]:
    check(c["ok"], "сверка: " + c["text"])
if ufo2ft:
    with tempfile.TemporaryDirectory() as d:
        kind, nm, fs, ds = combs.project_from_zip(z)
        write_dir(fs, d)
        from fontTools.designspaceLib import DesignSpaceDocument
        doc = DesignSpaceDocument.fromfile(os.path.join(d, ds))
        doc.loadSourceFonts(ufoLib2.Font.open)
        try:
            vf = ufo2ft.compileVariableTTF(doc)
            check("gvar" in vf and "GPOS" in vf, "ufo2ft (fontmake) собирает из копии вариативный шрифт")
        except Exception as e:  # noqa: BLE001
            check(False, "ufo2ft собирает из копии вариативный шрифт: %s" % str(e)[:200])

print("— designspace, Golos Regular + Bold (акценты несовместимы по точкам)")
ds_bad = {}
for style in ("Regular", "Bold"):
    for p, b in make_ufo_fixture.ufo_files(os.path.join(FX, "GolosText-%s.ttf" % style)).items():
        ds_bad["GolosText-%s.ufo/%s" % (style, p)] = b
ds_bad["G.designspace"] = (b'<?xml version="1.0"?><designspace format="4.1"><axes><axis tag="wght" name="Weight" minimum="400" maximum="700" default="400"/></axes>'
                           b'<sources><source filename="GolosText-Regular.ufo" name="Regular"><location><dimension name="Weight" xvalue="400"/></location></source>'
                           b'<source filename="GolosText-Bold.ufo" name="Bold"><location><dimension name="Weight" xvalue="700"/></location></source></sources></designspace>')
_, infob, _ = ufo.build_designspace(ds_bad, "G.designspace", sel)
compat = next(c for c in infob["verify"]["checks"] if "совместимы" in c["text"])
check(not compat["ok"] and "источник" in compat["text"], "несовместимость найдена и объяснена: " + compat["text"][:160])
check(not infob["verify"]["ok"], "такая копия не считается готовой")

print("провалено: %d" % len(fails) if fails else "всё в порядке")
sys.exit(1 if fails else 0)
