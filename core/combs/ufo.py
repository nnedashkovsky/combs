"""UFO 3 sources: read one, make a scratch binary from it to analyse and check, and write the result into
a copy of the source as glyphs, anchors and ccmp — the way a type designer keeps marks in a source.

A UFO keeps no GPOS: mark and mkmk come from anchors when the font is compiled (Glyphs, fontmake,
ufo2ft). So a mark here is a glyph with an anchor "_top" (or _bottom, _ogonek, _horn) where it
attaches, a letter takes it at its anchor "top", a mark takes another at its own "top". The scratch
binary gets the same mark/mkmk from the same anchors, so the analysis and the check see what a
compiler will build. Context forms (.case, .cy, dotless i) are substitutions, not anchors: they go
into features.fea as a ccmp lookup.

One anchor of a kind per letter, as in a source: where the tool measured several positions for one
letter (one per mark), the measured ones win, then the median. Anchors the source already has are
never moved.

No dependencies beyond fontTools and the standard library (plistlib, xml), so it runs in the page
(Pyodide) as it does in the terminal. Unchanged files are written back byte for byte; a glyph that
gets an anchor gets only the anchor lines inserted.
"""
import io
import os
import re
import json
import plistlib
import statistics
import tempfile
import zipfile
import xml.etree.ElementTree as ET

from fontTools.ttLib import TTFont
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.pens.pointPen import PointToSegmentPen, SegmentToPointPen
from fontTools.pens.recordingPen import DecomposingRecordingPen, RecordingPen
from fontTools.pens.boundsPen import BoundsPen

from .i18n import *  # noqa: F401,F403
from .catalog import *  # noqa: F401,F403
from .build import build  # noqa: F401

ZONES = ("top", "bottom", "ogonek", "horn")


# ---------------------------------------------------------------------------------- reading
def parse_glif(data):
    root = ET.fromstring(data)
    g = {"name": root.get("name"), "format": root.get("format", "2"), "width": 0, "unicodes": [],
         "contours": [], "components": [], "anchors": []}
    for el in root:
        if el.tag == "advance":
            g["width"] = float(el.get("width", 0))
        elif el.tag == "unicode":
            g["unicodes"].append(int(el.get("hex"), 16))
        elif el.tag == "anchor":
            g["anchors"].append((el.get("name") or "", float(el.get("x", 0)), float(el.get("y", 0))))
        elif el.tag == "outline":
            for c in el:
                if c.tag == "contour":
                    pts = [(float(p.get("x")), float(p.get("y")), p.get("type"), p.get("smooth") == "yes")
                           for p in c if p.tag == "point"]
                    if pts:
                        g["contours"].append(pts)
                elif c.tag == "component":
                    t = tuple(float(c.get(k, d)) for k, d in (("xScale", 1), ("xyScale", 0), ("yxScale", 0),
                                                              ("yScale", 1), ("xOffset", 0), ("yOffset", 0)))
                    g["components"].append((c.get("base"), t))
    return g


class _Glyph:
    """A glyph of the UFO as fontTools pens expect it: .draw(pen), components through the set."""

    def __init__(self, g):
        self.g = g
        self.width = g["width"]

    def draw(self, pen):
        pp = PointToSegmentPen(pen)
        for c in self.g["contours"]:
            pp.beginPath()
            for x, y, t, sm in c:
                pp.addPoint((x, y), segmentType=t if t not in (None, "offcurve") else None, smooth=sm)
            pp.endPath()
        for base, t in self.g["components"]:
            pen.addComponent(base, t)


class Ufo:
    def __init__(self, files):
        """files: path inside the .ufo folder (posix) -> bytes."""
        self.files = dict(files)
        meta = self.plist("metainfo.plist")
        if meta is None:
            raise ValueError(L("Это не UFO: нет metainfo.plist"))
        if int(meta.get("formatVersion", 0)) < 3:
            raise ValueError(L("UFO %s: открой исходник в редакторе и сохрани как UFO 3") % meta.get("formatVersion"))
        self.info = self.plist("fontinfo.plist") or {}
        self.lib = self.plist("lib.plist") or {}
        layers = self.plist("layercontents.plist") or [["public.default", "glyphs"]]
        self.gdir = layers[0][1]
        self.contents = self.plist(self.gdir + "/contents.plist") or {}
        if not self.contents:
            n = sum(1 for f in self.files if f.startswith(self.gdir + "/") and f.endswith(".glif"))
            raise ValueError(L("В UFO нет ни одного глифа: в папке %s нет contents.plist (файлов .glif: %d). "
                               "Похоже, экспорт не закончился или папка скопирована не целиком — экспортируй UFO заново") % (self.gdir, n))
        self._glyphs = {}
        order = [n for n in self.lib.get("public.glyphOrder", []) if n in self.contents]
        self.order = order + sorted(n for n in self.contents if n not in set(order))

    def plist(self, path):
        b = self.files.get(path)
        return plistlib.loads(b) if b is not None else None

    def glyph(self, name):
        if name not in self._glyphs:
            self._glyphs[name] = parse_glif(self.files[self.gdir + "/" + self.contents[name]])
        return self._glyphs[name]

    def glyphset(self):
        return {n: _Glyph(self.glyph(n)) for n in self.order}

    def features(self):
        b = self.files.get("features.fea")
        return b.decode("utf-8") if b else ""


def files_from_zip(data):
    """A .zip with one .ufo folder in it (at the top or deeper) -> (folder name, files)."""
    z = zipfile.ZipFile(io.BytesIO(data))
    names = [n for n in z.namelist() if not n.endswith("/") and "__MACOSX" not in n]
    meta = sorted((n for n in names if n.endswith("metainfo.plist")), key=len)
    if not meta:
        raise ValueError(L("В архиве нет папки .ufo (не найден metainfo.plist)"))
    root = meta[0][: -len("metainfo.plist")]
    files = {n[len(root):]: z.read(n) for n in names if n.startswith(root)}
    return (root.rstrip("/").split("/")[-1] or "Font.ufo"), files


def files_from_dir(path):
    files = {}
    for d, _, fs in os.walk(path):
        for f in fs:
            full = os.path.join(d, f)
            files[os.path.relpath(full, path).replace(os.sep, "/")] = open(full, "rb").read()
    return files


def zip_files(name, files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(files):
            z.writestr(name + "/" + p, files[p])
    return b.getvalue()


# ---------------------------------------------------------------- the scratch binary
def _esc(n):
    return "\\" + n


_FEA_OK = re.compile(r"^[A-Za-z_.][A-Za-z0-9_.\-]{0,62}$")


def anchor_fea(u):
    """mark / mkmk from the anchors, as a compiler makes them, and GDEF classes."""
    marks, anchors = set(), {}
    cats = u.lib.get("public.openTypeCategories", {})
    for n in u.order:
        a = u.glyph(n)["anchors"]
        anchors[n] = a
        if cats.get(n) == "mark" or (n not in cats and any(x[0].startswith("_") for x in a)):
            marks.add(n)
    ok = {n for n in u.order if _FEA_OK.match(n)}
    classes = {}
    for n in sorted(marks & ok):
        for name, x, y in anchors[n]:
            if name.startswith("_") and len(name) > 1:
                classes.setdefault(name[1:], []).append((n, x, y))
    lines = []
    for k, ms in sorted(classes.items()):
        for n, x, y in ms:
            lines.append("markClass %s <anchor %d %d> @MC_%s;" % (_esc(n), round(x), round(y), k))
    base, mkmk = [], []
    for n in u.order:
        if n not in ok:
            continue
        parts = ["<anchor %d %d> mark @MC_%s" % (round(x), round(y), name)
                 for name, x, y in anchors[n] if name in classes]
        if not parts:
            continue
        if n in marks:
            mkmk.append("    pos mark %s %s;" % (_esc(n), " ".join(parts)))
        else:
            base.append("    pos base %s %s;" % (_esc(n), " ".join(parts)))
    if base:
        lines.append("feature mark {\n    lookup ufo_mark {\n%s\n    } ufo_mark;\n} mark;" % "\n".join(base))
    if mkmk:
        lines.append("feature mkmk {\n    lookup ufo_mkmk {\n%s\n    } ufo_mkmk;\n} mkmk;" % "\n".join(mkmk))
    bases = [n for n in u.order if n in ok and n not in marks and n != ".notdef"]
    gdef = "table GDEF {\n    GlyphClassDef [%s], , [%s], ;\n} GDEF;" % (
        " ".join(_esc(n) for n in bases), " ".join(_esc(n) for n in sorted(marks & ok)))
    return "\n".join(lines), gdef, marks


def to_ttfont(u):
    """The UFO as a CFF OpenType font in memory: outlines (components decomposed), cmap, metrics, the
    source's features.fea, and mark/mkmk/GDEF from its anchors. Returns (bytes, warnings)."""
    warnings = []
    gs = u.glyphset()
    order = list(u.order)
    if ".notdef" not in order:
        order.insert(0, ".notdef")
    else:
        order.remove(".notdef")
        order.insert(0, ".notdef")
    upm = int(u.info.get("unitsPerEm", 1000))
    cmap, charstrings, metrics = {}, {}, {}
    for n in order:
        if n == ".notdef" and n not in gs:
            pen = T2CharStringPen(upm // 2, None)
            charstrings[n] = pen.getCharString()
            metrics[n] = (upm // 2, 0)
            continue
        g = gs[n]
        for cp in g.g["unicodes"]:
            cmap.setdefault(cp, n)
        rec = DecomposingRecordingPen(gs)
        rec.skipMissingComponents = True
        g.draw(rec)
        w = int(round(g.width))
        pen = T2CharStringPen(w, None)
        rec.replay(pen)
        charstrings[n] = pen.getCharString()
        bp = BoundsPen(None)
        rec.replay(bp)
        metrics[n] = (w, int(round(bp.bounds[0])) if bp.bounds else 0)
    fam = u.info.get("familyName") or "UFO"
    sty = u.info.get("styleName") or "Regular"
    ps = (u.info.get("postscriptFontName") or (fam + "-" + sty)).replace(" ", "")
    asc = int(u.info.get("ascender", upm * 0.75))
    desc = int(u.info.get("descender", -upm * 0.25))
    fb = FontBuilder(upm, isTTF=False)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap(cmap)
    fb.setupCFF(ps, {"FullName": fam + " " + sty}, charstrings, {})
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=asc, descent=desc)
    fb.setupNameTable({"familyName": fam, "styleName": sty, "fullName": fam + " " + sty, "psName": ps})
    fb.setupOS2(sTypoAscender=asc, sTypoDescender=desc, usWinAscent=max(asc, 0), usWinDescent=abs(min(desc, 0)),
                sxHeight=int(u.info.get("xHeight", upm * 0.5)), sCapHeight=int(u.info.get("capHeight", upm * 0.7)))
    fb.setupPost(italicAngle=float(u.info.get("italicAngle", 0)))
    fb.setupMaxp()
    font = fb.font
    from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
    marks_fea, gdef, _ = anchor_fea(u)
    src = u.features()
    # includes in features.fea are resolved against the UFO's folder, as compilers do
    tmp = tempfile.mkdtemp(prefix="combs-ufo-")
    for p, b in u.files.items():
        if p.endswith(".fea"):
            full = os.path.join(tmp, *p.split("/"))
            os.makedirs(os.path.dirname(full), exist_ok=True)
            open(full, "wb").write(b)
    fea_path = os.path.join(tmp, "features.fea")
    own_gdef = re.search(r"\btable\s+GDEF\b", src) is not None
    text = src + "\n" + marks_fea + "\n" + ("" if own_gdef else gdef) + "\n"
    try:
        addOpenTypeFeaturesFromString(font, text, filename=fea_path)
    except Exception as e:  # the source's own features do not build alone: keep ours, say so
        warnings.append(L("features.fea исходника не собирается (%s) — разбор и проверка без его фич") % str(e).split("\n")[0][:200])
        font = fb.font
        for t in ("GSUB", "GPOS", "GDEF"):
            if t in font:
                del font[t]
        addOpenTypeFeaturesFromString(font, marks_fea + "\n" + gdef + "\n", filename=fea_path)
    b = io.BytesIO()
    font.save(b)
    return b.getvalue(), warnings


# ---------------------------------------------------------------------------------- writing
class _GlifPen:
    """Point pen that writes GLIF <contour> elements."""

    def __init__(self):
        self.out = []

    def beginPath(self, identifier=None, **kw):
        self.out.append("    <contour>")

    def endPath(self):
        self.out.append("    </contour>")

    def addPoint(self, pt, segmentType=None, smooth=False, name=None, identifier=None, **kw):
        a = ' x="%s" y="%s"' % (_num(pt[0]), _num(pt[1]))
        if segmentType:
            a += ' type="%s"' % segmentType
        if smooth:
            a += ' smooth="yes"'
        self.out.append("      <point%s/>" % a)

    def addComponent(self, base, transformation, identifier=None, **kw):
        a = ""
        for k, v, d in zip(("xScale", "xyScale", "yxScale", "yScale", "xOffset", "yOffset"), transformation, (1, 0, 0, 1, 0, 0)):
            if v != d:
                a += ' %s="%s"' % (k, _num(v))
        self.out.append('    <component base="%s"%s/>' % (base, a))


def _num(v):
    v = round(v, 3)
    return str(int(v)) if v == int(v) else repr(v)


def _anchor_xml(name, x, y, indent="  "):
    return '%s<anchor x="%s" y="%s" name="%s"/>' % (indent, _num(x), _num(y), name)


def new_glif(name, width, unicodes, rec, anchors):
    pen = _GlifPen()
    rec.replay(SegmentToPointPen(pen))
    lines = ["<?xml version='1.0' encoding='UTF-8'?>", '<glyph name="%s" format="2">' % name,
             '  <advance width="%s"/>' % _num(width)]
    lines += ['  <unicode hex="%04X"/>' % cp for cp in unicodes]
    lines += [_anchor_xml(n, x, y) for n, x, y in anchors]
    if pen.out:
        lines += ["  <outline>"] + pen.out + ["  </outline>"]
    lines.append("</glyph>")
    return ("\n".join(lines) + "\n").encode("utf-8")


def add_anchors(data, anchors):
    """Insert <anchor> lines into a GLIF, leaving every other byte as it was."""
    text = data.decode("utf-8")
    m = re.search(r"<anchor\b", text) or re.search(r"<outline\b", text) or re.search(r"<lib\b", text) or re.search(r"</glyph>", text)
    pos = text.rfind("\n", 0, m.start()) + 1
    indent = re.match(r"[ \t]*", text[pos:]).group(0) or "  "
    ins = "".join(_anchor_xml(n, x, y, indent) + "\n" for n, x, y in anchors)
    text = text[:pos] + ins + text[pos:]
    text = re.sub(r'(<glyph\b[^>]*\bformat=")1(")', r"\g<1>2\2", text, count=1)
    return text.encode("utf-8")


_ILLEGAL = set('"*+/:<>?[\\]|') | {chr(i) for i in range(32)} | {"\x7f"}
_RESERVED = {"con", "prn", "aux", "clock$", "nul", "com1", "com2", "com3", "com4", "com5", "com6", "com7",
             "com8", "com9", "lpt1", "lpt2", "lpt3", "a:-z:"}


def glyph_file_name(name, taken):
    """The UFO 3 user-name-to-file-name rule: illegal characters become _, a capital is followed
    by _, a leading dot becomes _, clashes (case-insensitively) get a number."""
    s = "".join("_" if c in _ILLEGAL else (c + "_" if c != c.lower() else c) for c in name)
    if s.startswith("."):
        s = "_" + s[1:]
    parts = [("_" + p) if p.lower() in _RESERVED else p for p in s.split(".")]
    s = ".".join(parts)[:250]
    base, i = s, 0
    low = {t.lower() for t in taken}
    while (s + ".glif").lower() in low:
        i += 1
        s = "%s%015d" % (base, i)
    return s + ".glif"


def _median(pts):
    return round(statistics.median(p[0] for p in pts)), round(statistics.median(p[1] for p in pts))


def ufo_anchors(u, U):
    """The tool's per-mark positions as a source keeps them: one anchor of a kind per letter and a
    per-mark offset on the mark itself. The tool measures where each mark lands on each letter
    (A: grave at 260, acute at 410, circumflex at 335); a letter has one "top". The offset between a
    mark's position and the letter's top is nearly the same on every letter, so it goes into the
    mark's "_top", and every pair lands where the tool put it, give or take the spread of that
    offset. A letter's top the source already has stays and the offsets are taken from it.
    Returns {glyph: {anchor name: (x, y)}} of anchors to add, and the largest miss in units."""
    have = {g: {n: (x, y) for n, x, y in u.glyph(g)["anchors"]} for g in u.order}
    pos = {}  # (base, zone) -> {mark cp: (x, y)}
    for base, zone, x, y, ex, m in U["bases"]:
        pos.setdefault((base, zone), {})[m] = (x, y)
    top = {}
    for (base, zone), per in pos.items():
        top[(base, zone)] = have.get(base, {}).get(zone) or _median(list(per.values()))
    delta = {}  # mark cp -> its offset from the letter's anchor
    for (base, zone), per in pos.items():
        tx, ty = top[(base, zone)]
        for m, (x, y) in per.items():
            delta.setdefault(m, []).append((x - tx, y - ty))
    delta = {m: _median(v) for m, v in delta.items()}
    want, miss = {}, 0
    for (base, zone), (tx, ty) in top.items():
        if zone not in have.get(base, {}):
            want.setdefault(base, {})[zone] = (tx, ty)
        for m, (x, y) in pos[(base, zone)].items():
            dx, dy = delta[m]
            miss = max(miss, abs(tx + dx - x), abs(ty + dy - y))
    for g, (zone, rx, ry, m) in U["marks"].items():
        dx, dy = delta.get(m, (0, 0))
        if "_" + zone not in have.get(g, {}):
            want.setdefault(g, {})["_" + zone] = (round(rx - dx), round(ry - dy))
    # a mark takes the next mark at its own anchor: where the upper mark's position, less its offset, is
    for g, vals in U["mkmk"].items():
        zone = U["marks"].get(g, [None])[0]
        if zone and zone not in have.get(g, {}):
            want.setdefault(g, {})[zone] = _median([(x - delta.get(m, (0, 0))[0], y - delta.get(m, (0, 0))[1]) for m, x, y in vals])
    return want, miss


def build_ufo(files, selected, kern_ignore_marks=False, choices=None, bump_version=False, tall="center", adjust=None):
    """files of a UFO 3 -> (files of the copy, info, scratch binary of the copy for checking)."""
    u = Ufo(files)
    src, warns = to_ttfont(u)
    out, info = build(src, selected, kern_ignore_marks, choices=choices, bump_version=False, tall=tall, adjust=adjust)
    U = info.pop("ufo")
    ot = TTFont(io.BytesIO(out))
    ogs = ot.getGlyphSet()
    src_cmap = set(TTFont(io.BytesIO(src)).getBestCmap())
    out_cmap = ot.getBestCmap()
    rev = {}
    for cp, n in out_cmap.items():
        if cp not in src_cmap:
            rev.setdefault(n, []).append(cp)
    new = list(info["new_glyphs"])
    files = dict(files)
    log = []
    # anchors: marks where they attach, letters where they take marks, marks where they take marks
    want, miss = ufo_anchors(u, U)
    added_anchors = 0
    touched = []
    taken = set(u.contents.values())
    contents = dict(u.contents)
    for g in new:
        rec = RecordingPen()
        ogs[g].draw(rec)
        anchors = sorted((n, x, y) for n, (x, y) in want.get(g, {}).items())
        added_anchors += len(anchors)
        fn = glyph_file_name(g, taken)
        taken.add(fn)
        contents[g] = fn
        files[u.gdir + "/" + fn] = new_glif(g, ot["hmtx"][g][0], sorted(rev.get(g, [])), rec, anchors)
    for g, a in sorted(want.items()):
        if g in new or g not in u.contents:
            continue
        have = {n for n, _, _ in u.glyph(g)["anchors"]}
        add = sorted((n, x, y) for n, (x, y) in a.items() if n not in have)
        if not add:
            continue
        p = u.gdir + "/" + u.contents[g]
        files[p] = add_anchors(files[p], add)
        added_anchors += len(add)
        touched.append(g)
    files[u.gdir + "/contents.plist"] = plistlib.dumps(contents)
    # lib: glyph order, and marks as marks (the compiler's GDEF)
    lib = dict(u.lib)
    if "public.glyphOrder" in lib:
        lib["public.glyphOrder"] = list(lib["public.glyphOrder"]) + [g for g in new if g not in lib["public.glyphOrder"]]
    cats = dict(lib.get("public.openTypeCategories", {}))
    for g in U["marks"]:
        cats[g] = "mark"
    lib["public.openTypeCategories"] = cats
    files["lib.plist"] = plistlib.dumps(lib)
    # ccmp: context forms and dotless i, the only part that is not anchors
    fea = U["fea"]
    ccmp = re.search(r"feature ccmp \{.*?\} ccmp;", fea, re.S)
    used = set(re.findall(r"lookup (combs_\w+);", ccmp.group(0))) if ccmp else set()
    blocks = [b for b in re.findall(r"lookup (combs_\w+) \{.*?\} \1;", fea, re.S)]
    blocks = [m.group(0) for m in re.finditer(r"lookup (combs_\w+) \{.*?\} \1;", fea, re.S)
              if m.group(1) in used and m.group(1) != "combs_ccmp"]
    if ccmp:
        add = ("\n# combs %s: forms of the added marks in context (.case, .cy, dotless i).\n"
               "# mark and mkmk are built from the anchors by the compiler.\n" % VERSION) + "\n".join(blocks + [ccmp.group(0)]) + "\n"
        files["features.fea"] = (u.features() + add).encode("utf-8")
        log.append(L("features.fea: + ccmp (%d lookup) — формы меток в контексте") % (len(blocks) + 1))
    if bump_version:
        info_pl = dict(u.info)
        info_pl["versionMinor"] = int(info_pl.get("versionMinor", 0)) + 1
        files["fontinfo.plist"] = plistlib.dumps(info_pl)
        log.append(L("версия: %s.%03d") % (info_pl.get("versionMajor", 0), info_pl["versionMinor"]))
    log.insert(0, L("UFO: +%d глифов (%s), +%d якорей, якоря добавлены в %d глифов исходника, контуры и старые якоря не тронуты")
               % (len(new), ", ".join(new), added_anchors, len(touched)))
    log.insert(1, L("якоря: у буквы одна точка на все метки одного места (top, bottom…), сдвиг каждой метки — в её _top; "
                    "от расчёта инструмента это расходится не больше чем на %d ед.") % miss)
    # check: the copy compiles the way a compiler would and keeps the source's glyphs as they were
    checks = []
    ok_build = True
    try:
        out2, w2 = to_ttfont(Ufo(files))
        checks.append({"ok": not w2 or bool(warns), "text": L("копия UFO собирается: глифы, features.fea, mark/mkmk из якорей")})
    except Exception as e:
        out2, ok_build = None, False
        checks.append({"ok": False, "text": L("копия UFO не собирается: %s") % str(e)[:200]})
    same = True
    for name, fn in u.contents.items():
        p = u.gdir + "/" + fn
        a, b = files[p], u.files[p]
        if a != b:
            stripped = re.sub(r"[ \t]*<anchor [^>]*/>\n", "", a.decode("utf-8"))
            orig = re.sub(r"[ \t]*<anchor [^>]*/>\n", "", b.decode("utf-8"))
            stripped = re.sub(r'(<glyph\b[^>]*\bformat=")2(")', r"\g<1>1\2", stripped, count=1) if 'format="1"' in orig else stripped
            if stripped != orig:
                same = False
    checks.append({"ok": same, "text": L("глифы исходника не изменились, кроме добавленных якорей")})
    old_anchors_kept = all(set((n, x, y) for n, x, y in u.glyph(g)["anchors"]) <= set(parse_glif(files[u.gdir + "/" + u.contents[g]])["anchors"])
                           for g in touched)
    checks.append({"ok": old_anchors_kept, "text": L("якоря исходника на месте")})
    missing = [g for g in new if g not in contents]
    checks.append({"ok": not missing, "text": L("все новые глифы записаны (%d)") % len(new)})
    other = sorted(set(files) - set(u.files) - {u.gdir + "/" + contents[g] for g in new})
    checks.append({"ok": not other, "text": L("лишних файлов нет")})
    verify = {"ok": all(c["ok"] for c in checks) and ok_build, "checks": checks}
    # of the binary build's log only what tells about the marks: tables of the scratch font do not concern the source
    keep = [x for x in info["log"] if not re.match(r"(glyf|hmtx|cmap|GDEF|GSUB|GPOS|OS/2|post|head|kern|удалена|хинты|без хинтов|формат|кернинг)", x)]
    info = dict(info, log=log + warns + keep,
                verify=verify, ufo=True)
    return files, info, out2


# ------------------------------------------------------------------------ entry points
def ufo_scratch_zip(data):
    """For the page: a zipped UFO -> (folder name, scratch binary to analyse, warnings as JSON)."""
    name, files = files_from_zip(data)
    b, w = to_ttfont(Ufo(files))
    return name, b, json.dumps(w, ensure_ascii=False)


def zip_from_list(name, items):
    """For the page: a folder picked or dropped, as [(path inside it, bytes)] -> a zip."""
    files = {}
    for p, b in items:
        p = p.replace("\\", "/")
        if "/" in p and p.split("/")[0].endswith(".ufo"):
            p = p.split("/", 1)[1]
        files[p] = bytes(b)
    return zip_files(name, files)


def build_ufo_json(data, selected, kern_ignore_marks=False, choices=None, bump_version=False, tall="center",
                   adjust=None):
    name, files = files_from_zip(data)
    out_files, info, check = build_ufo(files, selected, kern_ignore_marks, choices, bump_version, tall, adjust)
    return zip_files(name, out_files), json.dumps(info, ensure_ascii=False), check
