"""UFO sources (UFO 3 and UFO 2, one or several masters of a designspace): read them, make a scratch
binary to analyse and check, and write the result into a copy of the source as glyphs, anchors and
ccmp — the way a type designer keeps marks in a source.

A UFO keeps no GPOS: mark and mkmk come from anchors when the font is compiled (Glyphs, fontmake,
ufo2ft). So a mark here is a glyph with an anchor "_top" (or _bottom, _ogonek, _horn) where it
attaches, a letter takes it at its anchor "top", a mark takes another at its own "top". The scratch
binary gets the same mark/mkmk from the same anchors, so the analysis and the check see what a
compiler will build. Context forms (.case, .cy, dotless i) are substitutions, not anchors: they go
into features.fea as a ccmp lookup.

The source's own habits are followed, not paralleled: the anchor names its marks already use
(_above instead of _top, say), and its kind of curves — a quadratic (TrueType) source gets quadratic
marks, a cubic one cubic marks. Anchors the source already has are never moved.

A designspace is one decision for all masters: the marks that can be made in every master, from the
same kind of source, with the same glyph names and the same anchor names everywhere; the outlines of
every new glyph are checked to be compatible across masters, or the build says which are not.

No dependencies beyond fontTools and the standard library (plistlib, xml), so it runs in the page
(Pyodide) as it does in the terminal. Unchanged files are written back byte for byte; a glyph that
gets an anchor gets only the anchor lines inserted.
"""
import io
import os
import re
import json
import plistlib
import posixpath
import statistics
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter

from fontTools.ttLib import TTFont
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.pointPen import PointToSegmentPen, SegmentToPointPen
from fontTools.pens.recordingPen import DecomposingRecordingPen, RecordingPen
from fontTools.pens.boundsPen import BoundsPen

from .i18n import *  # noqa: F401,F403
from .catalog import *  # noqa: F401,F403
from .variable import analyze_bytes  # noqa: F401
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
                    pts = [(float(p.get("x")), float(p.get("y")), p.get("type"), p.get("smooth") == "yes", p.get("name"))
                           for p in c if p.tag == "point"]
                    if len(pts) == 1 and pts[0][2] == "move" and pts[0][4]:
                        # UFO 2 keeps an anchor as a contour of one named "move" point
                        g["anchors"].append((pts[0][4], pts[0][0], pts[0][1]))
                    elif pts:
                        g["contours"].append([p[:4] for p in pts])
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
        self.version = int(meta.get("formatVersion", 0))
        if self.version not in (2, 3):
            raise ValueError(L("UFO %s: инструмент читает UFO 2 и UFO 3") % meta.get("formatVersion"))
        self.info = self.plist("fontinfo.plist") or {}
        self.lib = self.plist("lib.plist") or {}
        layers = self.plist("layercontents.plist") or [["public.default", "glyphs"]]
        self.gdir = next((d for n, d in layers if n == "public.default"), layers[0][1])
        self.contents = self.plist(self.gdir + "/contents.plist") or {}
        if not self.contents:
            n = sum(1 for f in self.files if f.startswith(self.gdir + "/") and f.endswith(".glif"))
            raise ValueError(L("В UFO нет ни одного глифа: в папке %s нет contents.plist (файлов .glif: %d). "
                               "Похоже, экспорт не закончился или папка скопирована не целиком — экспортируй UFO заново") % (self.gdir, n))
        self._glyphs = {}
        order = [n for n in self.lib.get("public.glyphOrder", []) if n in self.contents]
        self.order = order + sorted(n for n in self.contents if n not in set(order))
        # the source's kind of curves: what most of its curve points are
        kinds = Counter()
        for n in self.order[:400]:
            for c in self.glyph(n)["contours"]:
                for p in c:
                    if p[2] in ("curve", "qcurve"):
                        kinds[p[2]] += 1
        self.quadratic = kinds["qcurve"] > kinds["curve"]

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


def anchor_convention(u):
    """zone -> the name the source's own marks use for it (top, above, …): the most common "_X" on
    its marks of that zone. Zones without marks keep the usual name."""
    counts = {}
    for n in u.order:
        g = u.glyph(n)
        und = [a[0][1:] for a in g["anchors"] if a[0].startswith("_") and len(a[0]) > 1]
        if not und:
            continue
        cps = g["unicodes"]
        stem = n.split(".")[0]
        if not cps and stem in u.contents:
            cps = u.glyph(stem)["unicodes"]
        zone = next((MARKS[cp][1] for cp in cps if cp in MARKS), None)
        if zone:
            for x in und:
                counts.setdefault(zone, Counter())[x] += 1
    return {z: (counts[z].most_common(1)[0][0] if z in counts else z) for z in ZONES}


# ------------------------------------------------------------------------- projects
def _project_root(names):
    """The folder of the project in a list of paths: where a .designspace is, else the shallowest .ufo."""
    names = [n for n in names if not n.endswith("/") and "__MACOSX" not in n and not n.split("/")[-1].startswith("._")]
    ds = sorted((n for n in names if n.endswith(".designspace")), key=lambda n: (n.count("/"), n))
    if ds:
        root = ds[0].rsplit("/", 1)[0] + "/" if "/" in ds[0] else ""
        return "designspace", root, ds[0][len(root):], names
    meta = sorted((n for n in names if n.endswith("metainfo.plist")), key=len)
    if not meta:
        raise ValueError(L("В архиве нет ни .ufo, ни .designspace (не найден metainfo.plist)"))
    root = meta[0][: -len("metainfo.plist")]
    return "ufo", root, None, names


def project_from_zip(data):
    """A .zip with a .ufo folder or a .designspace with its masters -> (kind, name, files under the
    project folder, designspace file name or None)."""
    z = zipfile.ZipFile(io.BytesIO(data))
    kind, root, ds, names = _project_root(z.namelist())
    files = {n[len(root):]: z.read(n) for n in names if n.startswith(root)}
    if kind == "ufo":
        return kind, (root.rstrip("/").split("/")[-1] or "Font.ufo"), files, None
    return kind, (root.rstrip("/").split("/")[-1] or ds[: -len(".designspace")]), files, ds


def files_from_zip(data):
    """A .zip with one .ufo folder in it (at the top or deeper) -> (folder name, files)."""
    kind, name, files, ds = project_from_zip(data)
    if kind != "ufo":
        raise ValueError(L("В архиве designspace, а нужен один .ufo"))
    return name, files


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


def _piecewise(maps, v):
    maps = sorted(maps)
    if not maps:
        return v
    if v <= maps[0][0]:
        return maps[0][1]
    for (a, b), (c, d) in zip(maps, maps[1:]):
        if a <= v <= c:
            return b + (d - b) * (v - a) / (c - a) if c != a else b
    return maps[-1][1]


def parse_designspace(data):
    """-> (sources [{filename, name, location, layer}], index of the default master)."""
    root = ET.fromstring(data)
    defaults = {}
    for a in root.iter("axis"):
        maps = [(float(m.get("input")), float(m.get("output"))) for m in a.findall("map")]
        defaults[a.get("name")] = _piecewise(maps, float(a.get("default")))
    sources = []
    for s in root.iter("source"):
        loc = {d.get("name"): float(d.get("xvalue", 0)) for d in s.iter("dimension")}
        sources.append({"filename": s.get("filename"), "name": s.get("stylename") or s.get("name") or s.get("filename"),
                        "location": loc, "layer": s.get("layer")})
    if not sources:
        raise ValueError(L("В designspace нет мастеров"))
    default = next((i for i, s in enumerate(sources) if not s["layer"]
                    and all(abs(s["location"].get(k, v) - v) < 1e-6 for k, v in defaults.items())), 0)
    return sources, default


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
        if cats.get(n) == "mark" or (not cats and any(x[0].startswith("_") for x in a)):
            marks.add(n)
    # as ufo2ft does: once a source lists categories, only the glyphs listed as "base" take marks
    takes = (lambda n: cats.get(n) == "base") if cats else (lambda n: True)
    ok = {n for n in u.order if _FEA_OK.match(n)}
    classes = {}
    for n in sorted(marks & ok):
        for name, x, y in anchors[n]:
            if name.startswith("_") and len(name) > 1:
                classes.setdefault(name[1:], []).append((n, x, y))
    lines = []
    for k, ms in sorted(classes.items()):
        for n, x, y in ms:
            lines.append("markClass %s <anchor %d %d> @MC_%s;" % (_esc(n), round(x), round(y), re.sub(r"\W", "_", k)))
    base, mkmk = [], []
    for n in u.order:
        if n not in ok:
            continue
        parts = ["<anchor %d %d> mark @MC_%s" % (round(x), round(y), re.sub(r"\W", "_", name))
                 for name, x, y in anchors[n] if name in classes]
        if not parts:
            continue
        if n in marks:
            mkmk.append("    pos mark %s %s;" % (_esc(n), " ".join(parts)))
        elif takes(n):
            base.append("    pos base %s %s;" % (_esc(n), " ".join(parts)))
    if base:
        lines.append("feature mark {\n    lookup ufo_mark {\n%s\n    } ufo_mark;\n} mark;" % "\n".join(base))
    if mkmk:
        lines.append("feature mkmk {\n    lookup ufo_mkmk {\n%s\n    } ufo_mkmk;\n} mkmk;" % "\n".join(mkmk))
    bases = [n for n in u.order if n in ok and n not in marks and n != ".notdef" and takes(n)]
    gdef = "table GDEF {\n    GlyphClassDef [%s], , [%s], ;\n} GDEF;" % (
        " ".join(_esc(n) for n in bases), " ".join(_esc(n) for n in sorted(marks & ok)))
    return "\n".join(lines), gdef, marks


def to_ttfont(u):
    """The UFO as a font in memory: TrueType when the source is quadratic, CFF when it is cubic, so the
    marks cut from it keep its kind of curves; components decomposed, cmap, metrics, the source's
    features.fea, and mark/mkmk/GDEF from its anchors. Returns (bytes, warnings)."""
    warnings = []
    gs = u.glyphset()
    order = list(u.order)
    if ".notdef" in order:
        order.remove(".notdef")
    order.insert(0, ".notdef")
    upm = int(u.info.get("unitsPerEm", 1000))
    cmap, outlines, metrics = {}, {}, {}
    for n in order:
        if n == ".notdef" and n not in gs:
            outlines[n] = TTGlyphPen(None).glyph() if u.quadratic else T2CharStringPen(upm // 2, None).getCharString()
            metrics[n] = (upm // 2, 0)
            continue
        g = gs[n]
        for cp in g.g["unicodes"]:
            cmap.setdefault(cp, n)
        rec = DecomposingRecordingPen(gs)
        rec.skipMissingComponents = True
        g.draw(rec)
        w = int(round(g.width))
        if u.quadratic:
            pen = TTGlyphPen(None)
            rec.replay(Cu2QuPen(pen, 1.0, reverse_direction=False))
            outlines[n] = pen.glyph()
        else:
            pen = T2CharStringPen(w, None)
            rec.replay(pen)
            outlines[n] = pen.getCharString()
        bp = BoundsPen(None)
        rec.replay(bp)
        metrics[n] = (w, int(round(bp.bounds[0])) if bp.bounds else 0)
    fam = u.info.get("familyName") or "UFO"
    sty = u.info.get("styleName") or "Regular"
    ps = (u.info.get("postscriptFontName") or (fam + "-" + sty)).replace(" ", "")
    asc = int(u.info.get("ascender", upm * 0.75))
    desc = int(u.info.get("descender", -upm * 0.25))
    fb = FontBuilder(upm, isTTF=u.quadratic)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap(cmap)
    if u.quadratic:
        fb.setupGlyf(outlines)
    else:
        fb.setupCFF(ps, {"FullName": fam + " " + sty}, outlines, {})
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


def _anchor_xml(name, x, y, indent="  ", version=3):
    if version == 2:
        return '%s<contour>\n%s  <point x="%s" y="%s" type="move" name="%s"/>\n%s</contour>' % (
            indent, indent, _num(x), _num(y), name, indent)
    return '%s<anchor x="%s" y="%s" name="%s"/>' % (indent, _num(x), _num(y), name)


def new_glif(name, width, unicodes, rec, anchors, version=3):
    pen = _GlifPen()
    rec.replay(SegmentToPointPen(pen))
    lines = ["<?xml version='1.0' encoding='UTF-8'?>", '<glyph name="%s" format="%d">' % (name, 1 if version == 2 else 2),
             '  <advance width="%s"/>' % _num(width)]
    lines += ['  <unicode hex="%04X"/>' % cp for cp in unicodes]
    if version == 2:
        out = pen.out + [_anchor_xml(n, x, y, "    ", 2) for n, x, y in anchors]
    else:
        lines += [_anchor_xml(n, x, y) for n, x, y in anchors]
        out = pen.out
    if out:
        lines += ["  <outline>"] + out + ["  </outline>"]
    lines.append("</glyph>")
    return ("\n".join(lines) + "\n").encode("utf-8")


def add_anchors(data, anchors, version=3):
    """Insert anchors into a GLIF, leaving every other byte as it was: <anchor> lines in UFO 3, one-point
    contours at the end of the outline in UFO 2."""
    text = data.decode("utf-8")
    if version == 2:
        m = re.search(r"</outline>", text)
        if m:
            pos = text.rfind("\n", 0, m.start()) + 1
            indent = (re.match(r"[ \t]*", text[pos:]).group(0) or "  ") + "  "
            ins = "".join(_anchor_xml(n, x, y, indent, 2) + "\n" for n, x, y in anchors)
        else:
            m = re.search(r"<lib\b", text) or re.search(r"</glyph>", text)
            pos = text.rfind("\n", 0, m.start()) + 1
            ins = "  <outline>\n" + "".join(_anchor_xml(n, x, y, "    ", 2) + "\n" for n, x, y in anchors) + "  </outline>\n"
        return (text[:pos] + ins + text[pos:]).encode("utf-8")
    m = re.search(r"<anchor\b", text) or re.search(r"<outline\b", text) or re.search(r"<lib\b", text) or re.search(r"</glyph>", text)
    pos = text.rfind("\n", 0, m.start()) + 1
    indent = re.match(r"[ \t]*", text[pos:]).group(0) or "  "
    ins = "".join(_anchor_xml(n, x, y, indent) + "\n" for n, x, y in anchors)
    text = text[:pos] + ins + text[pos:]
    text = re.sub(r'(<glyph\b[^>]*\bformat=")1(")', r"\g<1>2\2", text, count=1)
    return text.encode("utf-8")


def _strip_anchors(text):
    """A GLIF without anchors of either kind, to tell added anchors from any other change."""
    text = re.sub(r"[ \t]*<anchor [^>]*/>\n", "", text)
    text = re.sub(r'[ \t]*<contour>\s*<point [^>]*type="move"[^>]*name="[^"]*"[^>]*/>\s*</contour>\n', "", text)
    text = re.sub(r"[ \t]*<outline>\s*</outline>\n", "", text)
    return re.sub(r'(<glyph\b[^>]*\bformat=")[12](")', r"\g<1>X\2", text, count=1)


_ILLEGAL = set('"*+/:<>?[\\]|') | {chr(i) for i in range(32)} | {"\x7f"}
_RESERVED = {"con", "prn", "aux", "clock$", "nul", "com1", "com2", "com3", "com4", "com5", "com6", "com7",
             "com8", "com9", "lpt1", "lpt2", "lpt3", "a:-z:"}


def glyph_file_name(name, taken):
    """The UFO user-name-to-file-name rule: illegal characters become _, a capital is followed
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


def ufo_anchors(u, U, conv):
    """The tool's per-mark positions as a source keeps them: one anchor of a kind per letter and a
    per-mark offset on the mark itself. The tool measures where each mark lands on each letter
    (A: grave at 260, acute at 410, circumflex at 335); a letter has one "top". The offset between a
    mark's position and the letter's top is nearly the same on every letter, so it goes into the
    mark's "_top", and every pair lands where the tool put it, give or take the spread of that
    offset. A letter's anchor the source already has stays and the offsets are taken from it.
    Names follow the source (conv: zone -> its anchor name).
    Returns {glyph: {anchor name: (x, y)}} of anchors to add, and the largest miss in units."""
    have = {g: {n: (x, y) for n, x, y in u.glyph(g)["anchors"]} for g in u.order}
    pos = {}  # (base, name) -> {mark cp: (x, y)}
    for base, zone, x, y, ex, m in U["bases"]:
        pos.setdefault((base, conv[zone]), {})[m] = (x, y)
    top = {}
    for (base, name), per in pos.items():
        top[(base, name)] = have.get(base, {}).get(name) or _median(list(per.values()))
    delta = {}  # mark cp -> its offset from the letter's anchor
    for (base, name), per in pos.items():
        tx, ty = top[(base, name)]
        for m, (x, y) in per.items():
            delta.setdefault(m, []).append((x - tx, y - ty))
    delta = {m: _median(v) for m, v in delta.items()}
    want, miss = {}, 0
    for (base, name), (tx, ty) in top.items():
        if name not in have.get(base, {}):
            want.setdefault(base, {})[name] = (tx, ty)
        for m, (x, y) in pos[(base, name)].items():
            dx, dy = delta[m]
            miss = max(miss, abs(tx + dx - x), abs(ty + dy - y))
    for g, (zone, rx, ry, m) in U["marks"].items():
        dx, dy = delta.get(m, (0, 0))
        if "_" + conv[zone] not in have.get(g, {}):
            want.setdefault(g, {})["_" + conv[zone]] = (round(rx - dx), round(ry - dy))
    # a mark takes the next mark at its own anchor: where the upper mark's position, less its offset, is
    for g, vals in U["mkmk"].items():
        zone = U["marks"].get(g, [None])[0]
        if zone and conv[zone] not in have.get(g, {}):
            want.setdefault(g, {})[conv[zone]] = _median([(x - delta.get(m, (0, 0))[0], y - delta.get(m, (0, 0))[1]) for m, x, y in vals])
    return want, miss


def build_ufo(files, selected, kern_ignore_marks=False, choices=None, bump_version=False, tall="center", adjust=None,
              force_variants=None, center=None):
    """files of a UFO -> (files of the copy, info, scratch binary of the copy for checking)."""
    u = Ufo(files)
    conv = anchor_convention(u)
    src, warns = to_ttfont(u)
    out, info = build(src, selected, kern_ignore_marks, choices=choices, bump_version=False, tall=tall, adjust=adjust,
                      force_variants=force_variants, center=center)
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
    want, miss = ufo_anchors(u, U, conv)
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
        files[u.gdir + "/" + fn] = new_glif(g, ot["hmtx"][g][0], sorted(rev.get(g, [])), rec, anchors, u.version)
    for g, a in sorted(want.items()):
        if g in new or g not in u.contents:
            continue
        have = {n for n, _, _ in u.glyph(g)["anchors"]}
        add = sorted((n, x, y) for n, (x, y) in a.items() if n not in have)
        if not add:
            continue
        p = u.gdir + "/" + u.contents[g]
        files[p] = add_anchors(files[p], add, u.version)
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
    # with a category list, a compiler takes marks only on glyphs listed as base: every letter that
    # has or gets an anchor for marks is one, unless the source says otherwise
    for g, a in want.items():
        if g not in cats and any(not n.startswith("_") for n in a):
            cats[g] = "base"
    for g in u.order:
        if g not in cats and any(not n.startswith("_") for n, _, _ in u.glyph(g)["anchors"]):
            cats[g] = "base"
    lib["public.openTypeCategories"] = cats
    files["lib.plist"] = plistlib.dumps(lib)
    # ccmp: context forms and dotless i, the only part that is not anchors
    fea = U["fea"]
    ccmp = re.search(r"feature ccmp \{.*?\} ccmp;", fea, re.S)
    used = set(re.findall(r"lookup (combs_\w+);", ccmp.group(0))) if ccmp else set()
    blocks = [m.group(0) for m in re.finditer(r"lookup (combs_\w+) \{.*?\} \1;", fea, re.S)
              if m.group(1) in used and m.group(1) != "combs_ccmp"]
    add = ""
    if ccmp:
        # a source that went through the tool before already has combs_* lookups: the new ones get
        # free names, the old ones stay as they are (two lookups of one name do not compile)
        taken_l = set(re.findall(r"\blookup\s+([A-Za-z_][\w.]*)\s*\{", u.features()))
        ren = {}
        for name in sorted(set(re.findall(r"\blookup\s+(combs_\w+)", "\n".join(blocks + [ccmp.group(0)])))):
            k, new_name = 1, name
            while new_name in taken_l:
                k += 1
                new_name = "%s_%d" % (name, k)
            if new_name != name:
                ren[name] = new_name
        if ren:
            rx = re.compile(r"\b(%s)\b" % "|".join(map(re.escape, sorted(ren, key=len, reverse=True))))
            blocks = [rx.sub(lambda m: ren[m.group(1)], b) for b in blocks]
            ccmp_text = rx.sub(lambda m: ren[m.group(1)], ccmp.group(0))
        else:
            ccmp_text = ccmp.group(0)
        add = ("\n# combs %s: forms of the added marks in context (.case, .cy, dotless i).\n"
               "# mark and mkmk are built from the anchors by the compiler.\n" % VERSION) + "\n".join(blocks + [ccmp_text]) + "\n"
        files["features.fea"] = (u.features() + add).encode("utf-8")
        log.append(L("features.fea: + ccmp (%d lookup) — формы меток в контексте") % (len(blocks) + 1))
    if bump_version:
        info_pl = dict(u.info)
        info_pl["versionMinor"] = int(info_pl.get("versionMinor", 0)) + 1
        files["fontinfo.plist"] = plistlib.dumps(info_pl)
        log.append(L("версия: %s.%03d") % (info_pl.get("versionMajor", 0), info_pl["versionMinor"]))
    log.insert(0, L("UFO %d: +%d глифов (%s), +%d якорей, якоря добавлены в %d глифов исходника, контуры и старые якоря не тронуты")
               % (u.version, len(new), ", ".join(new), added_anchors, len(touched)))
    names = ", ".join("%s → %s" % (z, conv[z]) for z in ZONES if conv[z] != z)
    log.insert(1, L("якоря: у буквы одна точка на все метки одного места, сдвиг каждой метки — в её якоре с подчёркиванием; "
                    "от расчёта инструмента это расходится не больше чем на %d ед.") % miss
               + ((L("; имена якорей как в исходнике: ") + names) if names else ""))
    log.insert(2, L("кривые как в исходнике: %s") % (L("квадратичные (TrueType)") if u.quadratic else L("кубические (PostScript)")))
    # check: the copy compiles the way a compiler would and keeps the source's glyphs as they were
    checks = []
    ok_build = True
    try:
        out2, w2 = to_ttfont(Ufo(files))
        checks.append({"ok": not w2 or bool(warns), "text": L("копия UFO собирается: глифы, features.fea, mark/mkmk из якорей")
                       + (" — " + w2[0] if w2 and not warns else "")})
    except Exception as e:
        out2, ok_build = None, False
        checks.append({"ok": False, "text": L("копия UFO не собирается: %s") % str(e)[:200]})
    same = True
    for name, fn in u.contents.items():
        p = u.gdir + "/" + fn
        a, b = files[p], u.files[p]
        if a != b and _strip_anchors(a.decode("utf-8")) != _strip_anchors(b.decode("utf-8")):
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
    info = dict(info, log=log + warns + keep, verify=verify, ufo=True, touched=touched,
                fea=add.strip() or L("в features.fea ничего не добавлено: mark и mkmk соберёт компилятор из якорей"))
    return files, info, out2


# --------------------------------------------------------------------------- designspace
def _master_files(files, fn):
    fn = posixpath.normpath(fn).rstrip("/")
    pre = fn + "/"
    return {p[len(pre):]: b for p, b in files.items() if p.startswith(pre)}, pre


def _sig(glif):
    g = parse_glif(glif)
    return ([(len(c), tuple(p[2] or "off" for p in c)) for c in g["contours"]], [c[0] for c in g["components"]])


def designspace_scratch(files, ds):
    """The default master's scratch binary (what the page analyses and shows), and the masters' names."""
    sources, d = parse_designspace(files[ds])
    mf, _ = _master_files(files, sources[d]["filename"])
    b, w = to_ttfont(Ufo(mf))
    return b, w, [s["name"] for s in sources if not s["layer"]], sources[d]["name"]


def build_designspace(files, ds, selected, kern_ignore_marks=False, choices=None, bump_version=False, tall="center", adjust=None):
    """All masters at once: one set of marks, made in every master from its own outlines, with the same
    glyphs and anchor names everywhere, and outlines compatible for interpolation."""
    sources, d = parse_designspace(files[ds])
    masters, skipped = [], []
    for i, s in enumerate(sources):
        if s["layer"]:
            skipped.append(s["name"])  # a sparse master in another layer of a UFO: not handled yet
            continue
        mf, pre = _master_files(files, s["filename"])
        if not mf:
            raise ValueError(L("Мастер %s: нет папки %s рядом с designspace") % (s["name"], s["filename"]))
        masters.append((i == d, s["name"], pre, mf))
    masters.sort(key=lambda m: not m[0])  # the default first: its decisions lead
    # only the marks every master can make
    can = None
    for _, name, _, mf in masters:
        src, _ = to_ttfont(Ufo(mf))
        _, an = analyze_bytes(src, tall, adjust)
        ok = {cp for cp in selected if an.items.get(cp, {}).get("status") in SELECTABLE}
        can = ok if can is None else can & ok
    common = [cp for cp in selected if cp in can]
    dropped = [cp for cp in selected if cp not in can]
    out = dict(files)
    results = []
    force = None
    center = None  # the default master's way of centring estimated anchors, kept in the others
    for is_def, name, pre, mf in masters:
        of, info, check = build_ufo(mf, common, kern_ignore_marks, choices, bump_version, tall, adjust, force, center)
        center = center or info.get("center")
        if force is None:
            # the default master decides which forms (.case, .cy…) each mark gets; the others follow
            force = {cp: [] for cp in common}
            for g in info["new_glyphs"]:
                m = re.match(r"uni([0-9A-F]{4})(\..+)$", g)
                if m and int(m.group(1), 16) in force:
                    force[int(m.group(1), 16)].append(m.group(2))
        for p in set(mf) - set(of):
            out.pop(pre + p, None)
        for p, b in of.items():
            out[pre + p] = b
        results.append((name, of, info, check, Ufo(of)))
    # the same glyphs, compatible outlines, the same anchor names, the same ccmp, in every master
    checks = []
    base_name, _, base_info, base_check, bu = results[0]
    new = set(base_info["new_glyphs"])
    diff_new = [n for n, _, i, _, _ in results[1:] if set(i["new_glyphs"]) != new]
    checks.append({"ok": not diff_new, "text": L("во всех мастерах добавлены одни и те же глифы (%d)") % len(new)
                   + ((L(" — иначе в: ") + ", ".join(diff_new)) if diff_new else "")})
    incompatible = []
    src_of = {}
    try:
        _, an0 = analyze_bytes(to_ttfont(Ufo(masters[0][3]))[0], tall, adjust)
        src_of = {cp: an0.items[cp]["source"] for cp in common if cp in an0.items}
    except Exception:  # only for the message
        pass
    for g in sorted(new):
        sig = _sig(bu.files[bu.gdir + "/" + bu.contents[g]]) if g in bu.contents else None
        for n, _, _, _, uu in results[1:]:
            if g in uu.contents and _sig(uu.files[uu.gdir + "/" + uu.contents[g]]) != sig:
                m = re.match(r"uni([0-9A-F]{4})", g)
                why = src_of.get(int(m.group(1), 16), "") if m else ""
                incompatible.append("%s (%s%s)" % (g, n, (L("; источник: ") + why) if why else ""))
    checks.append({"ok": not incompatible, "text": L("контуры новых глифов совместимы между мастерами")
                   + ((L(" — несовместимы: ") + ", ".join(incompatible[:12])
                       + L(". Метка вырезается из букв каждого мастера: проверь, совместимы ли в мастерах сами эти буквы и их акценты")) if incompatible else "")})
    names_diff = []
    for g in sorted(set(bu.order) | new):
        sets = [frozenset(a[0] for a in uu.glyph(g)["anchors"]) for _, _, _, _, uu in results if g in uu.contents]
        if len(set(sets)) > 1:
            names_diff.append(g)
    checks.append({"ok": not names_diff, "text": L("у каждого глифа одни и те же якоря во всех мастерах")
                   + ((L(" — разные у: ") + ", ".join(names_diff[:12])) if names_diff else "")})
    tail = [(uu.features().split("# combs", 1) + [""])[1] for _, _, _, _, uu in results]
    checks.append({"ok": len(set(tail)) == 1, "text": L("ccmp в features.fea одинаковый во всех мастерах")})
    for n, _, i, _, _ in results:
        bad = [c["text"] for c in i["verify"]["checks"] if not c["ok"]]
        checks.append({"ok": not bad, "text": L("мастер %s: ") % n + (L("сверка пройдена") if not bad else "; ".join(bad))})
    verify = {"ok": all(c["ok"] for c in checks), "checks": checks}
    log = [L("designspace: %d мастеров (%s), главный — %s; набор меток общий для всех") % (len(results), ", ".join(r[0] for r in results), base_name)]
    if dropped:
        log.append(L("не во всех мастерах есть из чего сделать: %s — эти метки не добавлены нигде, чтобы мастера остались совместимыми")
                   % " ".join("U+%04X" % c for c in dropped))
    if skipped:
        log.append(L("мастера в отдельных слоях UFO пропущены: %s") % ", ".join(skipped))
    info = dict(base_info, log=log + base_info["log"], verify=verify, masters=[r[0] for r in results], dropped=dropped)
    return out, info, base_check


# ------------------------------------------------------------------------ entry points
def ufo_scratch_zip(data):
    """For the page: a zipped UFO or designspace -> (name, scratch binary to analyse, warnings as JSON)."""
    kind, name, files, ds = project_from_zip(data)
    if kind == "designspace":
        b, w, masters, default = designspace_scratch(files, ds)
        w = [L("designspace: мастеров %d (%s); на странице — главный, %s; сборка — во всех") % (len(masters), ", ".join(masters), default)] + w
        return name + " (designspace)", b, json.dumps(w, ensure_ascii=False)
    b, w = to_ttfont(Ufo(files))
    return name, b, json.dumps(w, ensure_ascii=False)


def zip_from_list(name, items):
    """For the page: a folder picked or dropped, as [(path inside it, bytes)] -> a zip. One .ufo folder
    loses its own name in the paths; a designspace keeps the paths of its masters."""
    items = [(p.replace("\\", "/"), bytes(b)) for p, b in items]
    tops = {p.split("/")[0] for p, _ in items}
    strip = len(tops) == 1 and next(iter(tops)).endswith(".ufo") and not any(p.endswith(".designspace") for p, _ in items)
    files = {(p.split("/", 1)[1] if strip and "/" in p else p): b for p, b in items}
    return zip_files(name, files)


def build_ufo_json(data, selected, kern_ignore_marks=False, choices=None, bump_version=False, tall="center",
                   adjust=None):
    kind, name, files, ds = project_from_zip(data)
    if kind == "designspace":
        out_files, info, check = build_designspace(files, ds, selected, kern_ignore_marks, choices, bump_version, tall, adjust)
    else:
        out_files, info, check = build_ufo(files, selected, kern_ignore_marks, choices, bump_version, tall, adjust)
    return zip_files(name, out_files), json.dumps(info, ensure_ascii=False), check
