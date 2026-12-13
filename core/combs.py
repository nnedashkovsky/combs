"""Combining marks for a finished static TrueType font.

The tool takes a TTF that has accented letters but no combining marks (U+0300…) and adds them so that
decomposed text (macOS file names, text copied from PDFs, Vietnamese typed with combining keyboards)
renders the way the font's own precomposed letters do.

Why it is built this way
------------------------
* The font's own precomposed letters are the ground truth. `é` already says what the acute looks like
  and where it sits over `e`. So the mark's outline is *extracted*: the contours of `é` minus the
  contours of `e` (after finding the offset at which `e` sits inside `é`). Works the same for
  composite and for outline-drawn letters, because composites are decomposed first. The anchors are
  measured from the same match, which is why decomposed text reproduces the precomposed letters
  exactly, unit for unit.
* A mark may look different over capitals or over Cyrillic letters (`й` often has its own breve).
  Shapes are grouped per context (script x case); a context whose shape differs from the Latin
  lowercase one gets its own glyph (`.case`, `.cy`, ...) and a contextual substitution in `ccmp`.
* Every mark has its own mark class in GPOS, so each base can carry a different anchor per mark.
  That costs a little size and buys exactness: a font that puts the acute 20 units further right
  than the grave keeps doing so.
* Bases without a precomposed letter for a mark get *estimated* anchors: the centre of the top (or
  bottom) zone of the ink plus the median offset the font itself uses for that mark and case. The
  report says which anchors are measured and which are estimated.
* "As is" means the contours are copied without changing a point (extracted, a spacing accent, the
  dot of `i`, the same shape moved under the letter). "Modified" means a new shape made from the
  font's own parts (mirror, flip, doubled, scaled). The second group is off by default.
* Existing tables are extended, never rebuilt: new glyphs go to the end of the glyph order, so no
  glyph id changes; new lookups are appended; features get our lookups added in every script and
  language system the font already has. Tables that list every glyph and cannot be extended cheaply
  (hdmx, LTSH) are dropped, as is DSIG, which any change invalidates.

The module is pure fontTools so it runs both in the terminal and in the browser under Pyodide.
"""

import io
import re
import json
import statistics
import unicodedata
from collections import Counter, defaultdict

from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables import otTables as ot
from fontTools.ttLib.tables._g_l_y_f import Glyph, GlyphCoordinates
from fontTools.ttLib.tables import ttProgram

# ---------------------------------------------------------------------------------------------
# Language of messages: the page sets LANG ("en" or "ru"); the terminal stays Russian
# ---------------------------------------------------------------------------------------------
LANG = "ru"
EN = {
    " (та же форма)": " (same shape)",
    " без юникода": " without a code point",
    " — в разложенном тексте там будет обычная метка": " — decomposed text gets the regular mark there",
    "%s: +%d lookup, фичи %s во всех языковых системах (%d)": "%s: +%d lookups, features %s in all language systems (%d)",
    "%s: создана таблица (%d lookup)": "%s: table created (%d lookups)",
    "), но ни к чему не крепится — добавятся только якоря, рисунок не меняется": "), but attached to nothing — only anchors are added, the drawing stays",
    ": отличаются ": ": differ ",
    "DSIG — цифровая подпись, после любой правки недействительна": "DSIG — digital signature, invalid after any change",
    "GDEF: новые метки добавлены в класс Mark": "GDEF: new marks added to the Mark class",
    "GDEF: создана; буквы — Base, новые метки — Mark": "GDEF: created; letters — Base, new marks — Mark",
    "LTSH — посимвольная таблица растра, без записей для новых знаков; необязательная": "LTSH — per-glyph raster table with no entries for new glyphs; optional",
    "OS/2: добавлены биты диапазонов юникода %s": "OS/2: Unicode range bits added %s",
    "OTF с CID-ключами (CJK) пока не поддерживается.": "CID-keyed OTF (CJK) is not supported yet.",
    "cmap: +%d юникодов в %d подтаблицах": "cmap: +%d code points in %d subtables",
    "glyf/hmtx: +%d знаков в конце списка (ширина 0): %s": "glyf/hmtx: +%d glyphs at the end of the list (width 0): %s",
    "hdmx — посимвольные ширины для растра, без записей для новых знаков; необязательная": "hdmx — per-glyph raster widths with no entries for new glyphs; optional",
    "head.flags как в исходнике": "head.flags as in the source",
    "kern: в шрифте кернинг только в старой таблице kern — %d пар скопированы в GPOS (фича kern), чтобы Windows не потерял кернинг; таблица kern оставлена как была": "kern: the font kerns only in the old kern table — %d pairs copied to GPOS (kern feature) so Windows keeps the kerning; the kern table is left as it was",
    "В шрифте есть таблицы, которые перечисляют каждый знак и не дописываются: %s. Такие шрифты пока не поддерживаются.": "The font has tables that list every glyph and cannot be extended: %s. Such fonts are not supported yet.",
    "В шрифте уже есть метки (%s). Новые метки встанут на буквы, но стопки «старая метка + новая» отдельно не настраиваются.": "The font already has marks (%s). New marks will sit on letters, but stacks of an old and a new mark are not tuned separately.",
    "Вариативный OTF (CFF2). Пока поддерживаются статичные TTF и OTF и вариативные TTF.": "Variable OTF (CFF2). Supported for now: static TTF and OTF, and variable TTF.",
    "Вариативный шрифт без gvar — такой пока не поддерживается.": "A variable font without gvar is not supported yet.",
    "Весь Latin Extended-A: польский, венгерский, румынский, турецкий, балтийские и др. Плюс й и ё.": "All of Latin Extended-A: Polish, Hungarian, Romanian, Turkish, Baltic and more. Plus й and ё.",
    "Всё без изменений": "Everything as is",
    "Всё возможное": "Everything possible",
    "Всё, что можно перенести из шрифта как есть.": "Everything that can be taken from the font as it is.",
    "Вьетнамский": "Vietnamese",
    "Для U+%04X нет источника %s": "No source %s for U+%04X",
    "Западная Европа и чешский: французский, немецкий, испанский, португальский, итальянский, скандинавские, чешский. Плюс ё через диэрезис. Этого хватает для имён файлов на Mac и текста из PDF.": "Western Europe and Czech: French, German, Spanish, Portuguese, Italian, Scandinavian, Czech. Plus ё via the diaeresis. Enough for Mac file names and text from PDFs.",
    "Как есть и с изменениями.": "As is and modified.",
    "Латиница Европы": "European Latin",
    "Минимальный минимум": "Bare minimum",
    "Нет ни glyf, ни CFF: это не шрифт с контурами.": "Neither glyf nor CFF: this is not an outline font.",
    "Нет пресета %r; есть: %s": "No preset %r; available: %s",
    "Русские ударения": "Russian stress",
    "Как у Паратайпа (PT Sans, PT Serif, PT Mono): ударение — только акут U+0301 после гласной. Проверка 20 гласных — на «Обзоре». Гравис U+0300 и диэрезис U+0308 — по желанию там же.": "As ParaType does it (PT Sans, PT Serif, PT Mono): stress is the acute U+0301 after the vowel, nothing else. The check of the 20 vowels is on the Overview. Grave U+0300 and diaeresis U+0308 are optional, there too.",
    "Ничего не выбрано.": "Nothing selected.",
    "Ошибка в сгенерированных фичах: %s\n%s": "Error in the generated features: %s\n%s",
    "Пять тонов, ă â ê ô ơ ư и стопки меток.": "Five tones, ă â ê ô ơ ư and stacked marks.",
    "Сдвиг: нет группы %r": "Shift: no group %r",
    "без хинтов: %s — в шрифте нет хинтованного знака с точно такими контурами (форма изменена, собрана из частей или вынута из составного знака)": "no hints: %s — the font has no hinted glyph with exactly these outlines (the shape is modified, assembled, or cut out of a composite)",
    "вариативный шрифт, мастеров: %d; новые метки — составные знаки из %s, поэтому меняются по мастерам вместе с ними; якоря посчитаны в каждом мастере, %d координат меняются (дельты в GDEF); метка над меткой — по основному мастеру": "variable font, masters: %d; new marks are composites of %s, so they vary with them; anchors measured at every master, %d coordinates vary (deltas in GDEF); mark-on-mark follows the default master",
    "вариативный шрифт: нет отдельного знака с этой формой, а форма, вынутая из буквы или изменённая, не будет меняться по мастерам": "variable font: no separate glyph with this shape, and a shape cut out of a letter or modified would not vary across masters",
    "вариации старых знаков (gvar) не изменились%s": "variations of old glyphs (gvar) unchanged%s",
    "версия шрифта: %.3f → %.3f": "font version: %.3f → %.3f",
    "версия: %.3f → %s (head.fontRevision%s)": "version: %.3f → %s (head.fontRevision%s)",
    "все буквы": "all letters",
    "греческий": "Greek",
    "два acute": "two acutes",
    "два grave": "two graves",
    "две точки dotaccent": "two dots from dotaccent",
    "диэрезис под буквой": "diaeresis below the letter",
    "добавлен %s без юникода — контуры %s без точки, для ccmp (%s + верхняя метка)": "added %s without a code point — outlines of %s without the dot, for ccmp (%s + top mark)",
    "докреплены к остальным буквам метки, которые крепились не ко всем: %s (старые крепления, рисунок и ширина не менялись)": "marks attached to only some letters now reach the rest: %s (old attachments, drawing and width unchanged)",
    "зеркальный acute": "mirrored acute",
    "зеркальный grave": "mirrored grave",
    "знак ": "glyph ",
    "извлечено из ": "taken from ",
    "кернинг через метки: в шрифте нет GPOS-кернинга": "kerning through marks: the font has no GPOS kerning",
    "кернинг через метки: флаг IgnoreMarks у %d lookup кернинга": "kerning through marks: IgnoreMarks flag on %d kerning lookups",
    "кириллица": "Cyrillic",
    "кольцо под буквой": "ring below the letter",
    "латиница": "Latin",
    "макрон под буквой": "macron below the letter",
    "новые юникоды на месте (%d)": "new code points present (%d)",
    "особая форма в ": "special form in ",
    "оставлены как были: %s — исходники хинтинга VTT; при отрисовке не используются, но новых знаков в них нет: если открывать шрифт в VTT, их надо пересобрать": "left as they were: %s — VTT hinting sources; not used for rendering, but they lack the new glyphs: rebuild them if you open the font in VTT",
    "остальные таблицы скопированы байт в байт (%s)%s": "other tables copied byte for byte (%s)%s",
    "перевёрнутое breve": "flipped breve",
    "перевёрнутое inverted breve": "flipped inverted breve",
    "перевёрнутый caron": "flipped caron",
    "перевёрнутый circumflex": "flipped circumflex",
    "пробельный акцент ": "spacing accent ",
    "прописные": "uppercase",
    "ручные сдвиги: правил %d, сдвинуто положений %d (только посчитанные; снятые с готовых букв не трогаются)": "manual shifts: %d rules, %d positions moved (estimated only; measured ones stay)",
    "слито с буквой в ": "fused with the letter in ",
    "старые знаки на своих местах (%d)": "old glyphs in their places (%d)",
    "старые знаки не изменились — байт в байт, с хинтами (%d)%s": "old glyphs unchanged — byte for byte, hints included (%d)%s",
    "старые юникоды на месте": "old code points present",
    "строчные": "lowercase",
    "строчные с выносным": "lowercase with ascender",
    "точка (как dotaccent)": "dot (as dotaccent)",
    "точка i": "dot of i",
    "у новых меток ширина 0": "new marks have width 0",
    "удалена ": "removed ",
    "уже есть (": "already in the font (",
    "уже есть (%s) и крепится к %d буквам; докрепится к %s — старые крепления, рисунок и ширина не меняются": "already in the font (%s), attached to %d letters; will also attach to %s — old attachments, drawing and width stay",
    "уже есть в шрифте (": "already in the font (",
    "уменьшенная запятая": "reduced comma",
    "упакован обратно в %s и читается (%d КБ)": "packed back into %s and readable (%d KB)",
    "формат: %s на входе — %s на выходе; сверка выше — на распакованном шрифте": "format: %s in — %s out; the checks above ran on the unpacked font",
    "хинты новых меток совпадают с хинтами исходных знаков (%d)": "hints of new marks match the source glyphs (%d)",
    "хинты перенесены на %d из %d новых меток: %s — те же контуры и положение, что у знака шрифта, программа скопирована как есть": "hints transferred to %d of %d new marks: %s — same outlines and position as the font's glyph, program copied as is",
    "хинты: составные метки вариативного шрифта используют хинты знаков, на которые ссылаются": "hints: composite marks of a variable font use the hints of the glyphs they reference",
    "ширина метки %d, не 0: ширину не меняю, движки обнулят её по классу Mark в GDEF": "mark width %d, not 0: width left as is, engines zero it by the GDEF Mark class",
    "свои формы этих меток, которые шрифт подставляет сам, тоже получили якоря и класс Mark: %s (свои ccmp-варианты не добавлялись)": "the font's own forms of these marks, which it swaps in by itself, also got anchors and the Mark class: %s (no ccmp variants of ours added)",
    "ширины и поля старых знаков не изменились": "widths and sidebearings of old glyphs unchanged",
    "якоря и позиционирование для меток, которые уже были, но ни к чему не крепились: %s (рисунок и ширина не менялись)": "anchors and positioning for marks that existed but were attached to nothing: %s (drawing and width unchanged)"
}


def L(s):
    return EN.get(s, s) if LANG == "en" else s

VERSION = "0.8.0"

# --------------------------------------------------------------------------------------------
# Catalog
# --------------------------------------------------------------------------------------------

# cp: (short name, zone, spacing accents that carry the same shape)
MARKS = {
    0x0300: ("grave", "top", [0x0060, 0x02CB]),
    0x0301: ("acute", "top", [0x00B4, 0x02CA]),
    0x0302: ("circumflex", "top", [0x02C6]),
    0x0303: ("tilde", "top", [0x02DC]),
    0x0304: ("macron", "top", [0x00AF, 0x02C9]),
    0x0306: ("breve", "top", [0x02D8]),
    0x0307: ("dotaccent", "top", [0x02D9]),
    0x0308: ("dieresis", "top", [0x00A8]),
    0x0309: ("hookabove", "top", []),
    0x030A: ("ring", "top", [0x02DA]),
    0x030B: ("hungarumlaut", "top", [0x02DD]),
    0x030C: ("caron", "top", [0x02C7]),
    0x030F: ("doublegrave", "top", []),
    0x0311: ("breveinverted", "top", []),
    0x031B: ("horn", "horn", []),
    0x0323: ("dotbelow", "bottom", []),
    0x0324: ("dieresisbelow", "bottom", []),
    0x0325: ("ringbelow", "bottom", []),
    0x0326: ("commaaccent", "bottom", []),
    0x0327: ("cedilla", "bottom", [0x00B8]),
    0x0328: ("ogonek", "ogonek", [0x02DB]),
    0x0331: ("macronbelow", "bottom", [0x02CD]),
}

PRESETS = [
    {"id": "minimum", "title": "Минимальный минимум",
     "about": "Западная Европа и чешский: французский, немецкий, испанский, португальский, итальянский, "
              "скандинавские, чешский. Плюс ё через диэрезис. Этого хватает для имён файлов на Mac и текста из PDF.",
     "marks": [0x0300, 0x0301, 0x0302, 0x0303, 0x0308, 0x030A, 0x030C, 0x0327]},
    {"id": "europe", "title": "Латиница Европы",
     "about": "Весь Latin Extended-A: польский, венгерский, румынский, турецкий, балтийские и др. Плюс й и ё.",
     "marks": [0x0300, 0x0301, 0x0302, 0x0303, 0x0304, 0x0306, 0x0307, 0x0308, 0x030A, 0x030B, 0x030C,
               0x0326, 0x0327, 0x0328]},
    {"id": "vietnamese", "title": "Вьетнамский",
     "about": "Пять тонов, ă â ê ô ơ ư и стопки меток.",
     "marks": [0x0300, 0x0301, 0x0302, 0x0303, 0x0306, 0x0309, 0x0323, 0x031B]},
    {"id": "ru_stress", "title": "Русские ударения",
     "about": "Как у Паратайпа (PT Sans, PT Serif, PT Mono): ударение — только акут U+0301 после гласной. "
              "Проверка 20 гласных — на «Обзоре». Гравис U+0300 и диэрезис U+0308 — по желанию там же.",
     "marks": [0x0301]},
    {"id": "as_is", "title": "Всё без изменений", "about": "Всё, что можно перенести из шрифта как есть.",
     "marks": "as_is"},
    {"id": "all", "title": "Всё возможное", "about": "Как есть и с изменениями.", "marks": "all"},
]

# Unicode decomposes ķ ļ ņ ŗ ģ with the cedilla (U+0327), and so does decomposed text. Many fonts draw
# a comma there instead (ģ: a turned comma above). Decomposition is followed as Unicode says; if the
# font's drawing under these letters differs from its ç, the cedilla gets a ".comma" variant for them.
COMMA_BASES = set("gGkKlLnNrR")
SKIP_PRECOMPOSED = set()

DERIVED = [
    # (target, source, operation, explanation)
    (0x0300, 0x0301, "mirror", "зеркальный acute"),
    (0x0301, 0x0300, "mirror", "зеркальный grave"),
    (0x030C, 0x0302, "vflip", "перевёрнутый circumflex"),
    (0x0302, 0x030C, "vflip", "перевёрнутый caron"),
    (0x0311, 0x0306, "vflip", "перевёрнутое breve"),
    (0x0306, 0x0311, "vflip", "перевёрнутое inverted breve"),
    (0x030B, 0x0301, "double", "два acute"),
    (0x030F, 0x0300, "double", "два grave"),
    (0x0308, 0x0307, "pair", "две точки dotaccent"),
    (0x0326, "comma", "comma", "уменьшенная запятая"),
]


LATIN = [(0x0041, 0x024F), (0x0250, 0x02AF), (0x1D00, 0x1DBF), (0x1E00, 0x1EFF), (0x2C60, 0x2C7F),
         (0xA720, 0xA7FF), (0xAB30, 0xAB6F), (0xFB00, 0xFB06)]


# statuses a mark can be added with; "attach" = the mark glyph exists but nothing positions it,
# "extend" = it is positioned on some letters only (hhsans: Turkish letters) and gets the rest
SELECTABLE = ("as_is", "modified", "attach", "extend")
AS_IS = ("as_is", "attach", "extend")


class Unsupported(ValueError):
    """A font format the tool does not handle yet (variable, CFF): skipped, not failed."""


def script_of(cp):
    """latn / cyrl / grek, or "other": letters of other scripts (CJK ideographs are letters too)
    get no anchors, otherwise a CJK font would get 28 000 bases per mark."""
    if 0x0400 <= cp <= 0x052F or 0x1C80 <= cp <= 0x1C8F or 0x2DE0 <= cp <= 0x2DFF or 0xA640 <= cp <= 0xA69F:
        return "cyrl"
    if 0x0370 <= cp <= 0x03FF or 0x1F00 <= cp <= 0x1FFF:
        return "grek"
    if any(a <= cp <= b for a, b in LATIN):
        return "latn"
    return "other"


def case_of(cp):
    return "upper" if unicodedata.category(chr(cp)) in ("Lu", "Lt") else "lower"


# letters whose dot gives way to a mark above: Latin i j, Cyrillic і ј
DOTTED = {0x69: "i", 0x6A: "j", 0x456: "i", 0x458: "j"}

SCRIPT_SUFFIX = {"latn": "", "cyrl": ".cy", "grek": ".grek"}


# letters whose caron is the vertical, apostrophe-like one in ď ľ ť Ľ: not a regular caron, so in
# decomposed text it is a variant of its own (".alt"), swapped in by ccmp after these letters
CARON_ALT_BASES = set("dlLt")
GROUP_BASES = {"comma": COMMA_BASES, "alt": CARON_ALT_BASES}


def ctx_of(base_cp, mark_cp):
    """Context a mark is drawn in: script, case, and a group: the comma for the cedilla under ķ ļ ņ,
    the vertical caron of ď ľ ť Ľ."""
    grp = ""
    if mark_cp == 0x0327 and chr(base_cp) in COMMA_BASES:
        grp = "comma"
    elif mark_cp == 0x030C and chr(base_cp) in CARON_ALT_BASES:
        grp = "alt"
    return (script_of(base_cp), case_of(base_cp), grp)


def suffix_of(ctx):
    return SCRIPT_SUFFIX[ctx[0]] + (".case" if ctx[1] == "upper" else "") + (("." + ctx[2]) if ctx[2] else "")

# --------------------------------------------------------------------------------------------
# Outline helpers: a shape is a list of contours, a contour is (points tuple, flags tuple)
# --------------------------------------------------------------------------------------------


OFF_CUBIC = 2  # flag of a cubic (CFF) control point; 0 is a quadratic one, 1 a point on the curve


def cff_contours(font, name):
    return pen_contours(font.getGlyphSet(), name)


def pen_contours(glyphset, name):
    """CFF outlines in the same form as TrueType ones: points of each contour in drawing order, with
    flags 1 (on the curve) and OFF_CUBIC (control points of a curveTo). A contour that closes with a
    curve back to its start does not repeat the start point."""
    from fontTools.pens.recordingPen import DecomposingRecordingPen
    pen = DecomposingRecordingPen(glyphset)  # composites (á = a + ´) come out as plain contours
    glyphset[name].draw(pen)
    out, pts, fl = [], [], []

    def close():
        if pts:
            if len(pts) > 1 and pts[-1] == pts[0] and fl[-1] == 1:
                pts.pop()
                fl.pop()
            out.append((tuple(pts), tuple(fl)))
    for op, args in pen.value:
        if op == "moveTo":
            close()
            pts, fl = [], []
            pts.append(tuple(int(round(v)) for v in args[0]))
            fl.append(1)
        elif op == "lineTo":
            pts.append(tuple(int(round(v)) for v in args[0]))
            fl.append(1)
        elif op == "curveTo":
            for k, a in enumerate(args):
                pts.append(tuple(int(round(v)) for v in a))
                fl.append(1 if k == len(args) - 1 else OFF_CUBIC)
        elif op == "qCurveTo":
            for k, a in enumerate(args):
                if a is None:
                    continue
                pts.append(tuple(int(round(v)) for v in a))
                fl.append(1 if k == len(args) - 1 else 0)
        elif op in ("closePath", "endPath"):
            close()
            pts, fl = [], []
    close()
    return out


def glyph_contours(font, name):
    if "glyf" not in font:
        return cff_contours(font, name)
    glyf = font["glyf"]
    g = glyf[name]
    if g.numberOfContours == 0:
        return []
    coords, ends, flags = g.getCoordinates(glyf)
    out, start = [], 0
    for e in ends:
        pts = tuple((int(round(x)), int(round(y))) for x, y in coords[start:e + 1])
        fl = tuple(f & 1 for f in flags[start:e + 1])
        out.append((pts, fl))
        start = e + 1
    return out


def bbox(shape):
    xs = [x for pts, _ in shape for x, _ in pts]
    ys = [y for pts, _ in shape for _, y in pts]
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def ink_bbox(shape):
    """Bounding box of on-curve points and off-curve points alike is good enough for TrueType
    quadratic outlines drawn with extrema; exactness does not depend on it because the same
    rule is used for every copy of a shape."""
    return bbox(shape)


def shift(shape, dx, dy):
    return [(tuple((x + dx, y + dy) for x, y in pts), fl) for pts, fl in shape]


def mirror_x(shape, axis2):
    # x -> axis2 - x; reverse points to keep contour direction
    return [(tuple((axis2 - x, y) for x, y in reversed(pts)), tuple(reversed(fl))) for pts, fl in shape]


def flip_y(shape, axis2):
    return [(tuple((x, axis2 - y) for x, y in reversed(pts)), tuple(reversed(fl))) for pts, fl in shape]


def scale(shape, s, cx, cy):
    return [(tuple((int(round(cx + (x - cx) * s)), int(round(cy + (y - cy) * s))) for x, y in pts), fl)
            for pts, fl in shape]


def ref_point(shape, zone):
    """The point of a mark that the anchor sits on: bottom-centre for marks above, top-centre for
    marks below and the ogonek, bottom-left for the horn."""
    x0, y0, x1, y1 = ink_bbox(shape)
    cx = (x0 + x1) // 2
    if zone == "top":
        return cx, y0
    if zone == "horn":
        return x0, y0
    return cx, y1


def same_contour(a, b, dx, dy, tol):
    pa, fa = a
    pb, fb = b
    if len(pa) != len(pb) or fa != fb:
        return False
    return all(abs(xa - xb - dx) <= tol and abs(ya - yb - dy) <= tol for (xa, ya), (xb, yb) in zip(pa, pb))


def subtract(whole, part, tol=1):
    """Find the offset at which every contour of `part` occurs in `whole`; return (dx, dy, rest)."""
    if not part:
        return None
    first = part[0]
    for cand in whole:
        if len(cand[0]) != len(first[0]) or cand[1] != first[1]:
            continue
        dx = cand[0][0][0] - first[0][0][0]
        dy = cand[0][0][1] - first[0][0][1]
        used = set()
        ok = True
        for pc in part:
            hit = None
            for i, wc in enumerate(whole):
                if i not in used and same_contour(wc, pc, dx, dy, tol):
                    hit = i
                    break
            if hit is None:
                ok = False
                break
            used.add(hit)
        if ok:
            return dx, dy, [c for i, c in enumerate(whole) if i not in used]
    return None


def same_shape(a, b, tol=2):
    if len(a) != len(b):
        return False
    used = set()
    for ca in a:
        hit = None
        for i, cb in enumerate(b):
            if i not in used and same_contour(ca, cb, 0, 0, tol):
                hit = i
                break
        if hit is None:
            return False
        used.add(hit)
    return True


def cubic_segments(pts, fl):
    """A cubic contour as (start, [(kind, points)…]) beginning at a point on the curve."""
    s = fl.index(1)
    P = list(pts[s:] + pts[:s])
    F = list(fl[s:] + fl[:s])
    segs, i, n = [], 1, len(P)
    while i <= n:
        if i < n and F[i] == OFF_CUBIC:
            c1, c2 = P[i], P[(i + 1) % n]
            end = P[(i + 2) % n] if i + 2 <= n else P[0]
            segs.append(("C", (c1, c2, end)))
            i += 3
        else:
            segs.append(("L", ((P[i] if i < n else P[0]),)))
            i += 1
    return P[0], segs


def svg_d(shape, dx=0, dy=0):
    """Contours as an SVG path (y up; the page flips it): TrueType quadratic or CFF cubic."""
    parts = []
    for pts, fl in shape:
        n = len(pts)
        if n == 0:
            continue
        if OFF_CUBIC in fl:
            st, segs = cubic_segments(tuple((x + dx, y + dy) for x, y in pts), fl)
            d = ["M%g %g" % st]
            for kind, ps in segs:
                d.append(kind + " ".join("%g %g" % q for q in ps))
            parts.append(" ".join(d) + "Z")
            continue
        P = [(x + dx, y + dy) for x, y in pts]
        if not any(fl):
            m = ((P[-1][0] + P[0][0]) / 2, (P[-1][1] + P[0][1]) / 2)
            seq = [(m, 1)] + list(zip(P, fl))
        else:
            s = fl.index(1)
            seq = list(zip(P[s:] + P[:s], fl[s:] + fl[:s]))
        start = seq[0][0]
        d = ["M%g %g" % start]
        i = 1
        m = len(seq)
        while i <= m:
            p, on = seq[i % m] if i < m else (start, 1)
            if on:
                d.append("L%g %g" % p)
                i += 1
            else:
                nxt, non = (seq[i + 1] if i + 1 < m else (start, 1))
                if non:
                    d.append("Q%g %g %g %g" % (p[0], p[1], nxt[0], nxt[1]))
                    i += 2
                else:
                    mid = ((p[0] + nxt[0]) / 2, (p[1] + nxt[1]) / 2)
                    d.append("Q%g %g %g %g" % (p[0], p[1], mid[0], mid[1]))
                    i += 1
        d.append("Z")
        parts.append("".join(d))
    return " ".join(parts)


# --------------------------------------------------------------------------------------------
# Analysis
# --------------------------------------------------------------------------------------------


class Analysis:
    def __init__(self, font, location=None):
        self.font = font
        # a variable font read at one master: outlines and widths come interpolated from the
        # glyph set, everything else (cmap, GPOS, names) is the same font
        self.location = location
        self.gs = font.getGlyphSet(location=location, normalized=True) if location else None
        self.cmap = font.getBestCmap() or {}
        self.rev = {}
        for cp, n in sorted(self.cmap.items()):
            self.rev.setdefault(n, cp)
        self.order = font.getGlyphOrder()
        self.upm = font["head"].unitsPerEm
        self.cache = {}
        os2 = font["OS/2"] if "OS/2" in font else None
        self.xh = getattr(os2, "sxHeight", 0) or self._height("x")
        self.ch = getattr(os2, "sCapHeight", 0) or self._height("H")
        self.italic = font["post"].italicAngle if "post" in font else 0
        # top marks on b d h k l without a ready-made letter: "center" of the advance (Brill) or
        # over the "stem" (SF: ḃ ḋ ḣ ĥ)
        self.tall = "center"
        self.adjust = []  # manual shifts of estimated anchors, see apply_adjust()
        self.adjusted = set()
        self.cache = {}
        self.warnings = []
        self.notes = []
        g = self.glyph_for
        names = set(self.order)
        self.attached = attached_marks(font)
        self.covered, self.mkmk_glyphs = mark_coverage(font)
        self.dotless = {"i": g(0x0131) or next((n for n in ("dotlessi", "idotless", "uni0131") if n in names), None),
                        "j": g(0x0237) or next((n for n in ("dotlessj", "jdotless", "uni0237") if n in names), None)}

        # No dotless i/j in the font: if i is a stem plus a separate dot, the stem alone is a dotless i
        # made of the font's own contours. It is added without a code point, for ccmp only.
        self.synthetic = {}
        for k in ("i", "j"):
            n = self.cmap.get(ord(k))
            if self.dotless[k] or not n:
                continue
            c = self.contours(n)
            body = [ct for ct in c if min(y for _, y in ct[0]) <= self.xh * 0.8]
            if body and len(body) < len(c):
                name = "dotless" + k
                while name in names:
                    name += ".combs"
                self.cache[name] = body
                self.synthetic[name] = n
                self.dotless[k] = name

    def advance(self, name):
        n = self.synthetic.get(name, name)
        if self.gs is not None:
            return int(round(self.gs[n].width))
        return self.font["hmtx"][n][0]

    def glyph_for(self, cp):
        return self.cmap.get(cp)

    def _height(self, ch):
        n = self.cmap.get(ord(ch))
        if not n:
            return int(self.upm * (0.5 if ch == "x" else 0.7))
        b = bbox(self.contours(n))
        return b[3] if b else 0

    def contours(self, name):
        if name not in self.cache:
            self.cache[name] = pen_contours(self.gs, name) if self.gs is not None else glyph_contours(self.font, name)
        return self.cache[name]

    # ---- 1. measure the precomposed letters ----

    def collect(self):
        """For every precomposed letter in the font: which base, which mark, where the mark sits and
        what it looks like. Result: self.samples[mark_cp] = list of dicts."""
        self.samples = defaultdict(list)
        self.stack_samples = []  # (lower mark cp, base glyph of the inner letter, P name, ref of upper mark rel. inner origin)
        self.merged = defaultdict(list)  # mark cp -> letters where the mark is fused with the base
        self.mark_ref_in = {}  # precomposed glyph name -> {mark cp: (ref, zone, shape)}
        for cp in sorted(self.cmap):
            if cp in SKIP_PRECOMPOSED:
                continue
            dec = unicodedata.decomposition(chr(cp))
            if not dec or dec.startswith("<"):
                continue
            parts = [int(h, 16) for h in dec.split()]
            if len(parts) != 2:
                continue
            base_cp, mark_cp = parts
            if script_of(base_cp) == "other":
                continue
            if mark_cp not in MARKS:
                continue
            pname = self.cmap[cp]
            bname = self.cmap.get(base_cp)
            if not bname:
                continue
            zone = MARKS[mark_cp][1]
            # i and j lose their dot under a top mark
            gbase = bname
            dk = DOTTED.get(base_cp)
            if zone == "top" and dk and self.dotless.get(dk):
                gbase = self.dotless[dk]
            whole = self.contours(pname)
            part = self.contours(gbase)
            m = subtract(whole, part)
            if m is None and gbase != bname:
                m = subtract(whole, self.contours(bname))
                gbase = bname
            if m is None or not m[2]:
                self.merged[mark_cp].append(chr(cp))
                continue
            dx, dy, rest = m
            ref = ref_point(rest, zone)
            rel = (ref[0] - dx, ref[1] - dy)  # where the mark's ref point lands, in base coordinates
            norm = shift(rest, -ref[0], -ref[1])
            bcp = self.rev.get(gbase, base_cp)
            ctx = ctx_of(base_cp, mark_cp)
            s = {"letter": cp, "pname": pname, "base": gbase, "base_cp": base_cp, "ctx": ctx,
                 "anchor": rel, "shape": norm, "zone": zone}
            self.samples[mark_cp].append(s)
            self.mark_ref_in.setdefault(pname, {})[mark_cp] = (ref, zone, norm)
            # stacked: the base itself is precomposed (ấ = â + ́)
            bdec = unicodedata.decomposition(chr(base_cp))
            if bdec and not bdec.startswith("<"):
                self.stack_samples.append((pname, bname, mark_cp, (ref[0] - dx, ref[1] - dy)))

    # ---- 2. shapes per context ----

    def group_shapes(self):
        """mark cp -> {"default": shape, "ctx": {ctx: shape_key}, "shapes": {key: shape}, "outliers": [...]}"""
        self.forms = {}
        for mcp, samples in self.samples.items():
            by_ctx = defaultdict(list)
            for s in samples:
                by_ctx[s["ctx"]].append(s)
            shapes = []  # list of representative shapes
            ctx_key = {}
            outliers = []
            for ctx, ss in by_ctx.items():
                groups = []
                for s in ss:
                    for gr in groups:
                        if same_shape(gr[0]["shape"], s["shape"]):
                            gr.append(s)
                            break
                    else:
                        groups.append([s])
                groups.sort(key=len, reverse=True)
                main = groups[0]
                for gr in groups[1:]:
                    for s in gr:
                        s["outlier"] = True
                        outliers.append(chr(s["letter"]))
                for k, sh in enumerate(shapes):
                    if same_shape(sh, main[0]["shape"]):
                        ctx_key[ctx] = k
                        break
                else:
                    shapes.append(main[0]["shape"])
                    ctx_key[ctx] = len(shapes) - 1
            default_ctx = ("latn", "lower", "")
            if default_ctx in ctx_key:
                dk = ctx_key[default_ctx]
            else:
                lower = sorted((c for c in ctx_key if c[1] == "lower" and not c[2]), key=lambda c: -len(by_ctx[c]))
                dk = ctx_key[lower[0]] if lower else Counter(ctx_key.values()).most_common(1)[0][0]
            self.forms[mcp] = {"shapes": shapes, "ctx": ctx_key, "default": dk, "outliers": outliers}

    # ---- 3. what can be offered ----

    def spacing_shape(self, mcp):
        for scp in MARKS[mcp][2]:
            n = self.cmap.get(scp)
            if n and self.contours(n):
                return n, self.contours(n)
        return None, None

    def unmapped_mark_glyph(self, mcp):
        cands = ["uni%04X" % mcp, MARKS[mcp][0] + "comb", MARKS[mcp][0] + "cmb"]
        names = set(self.order)
        for n in cands:
            if n in names and n not in self.rev and self.contours(n):
                return n
        return None

    def idot(self):
        i = self.cmap.get(ord("i"))
        if not i:
            return None
        c = self.contours(i)
        dl = self.dotless.get("i")
        if dl:
            m = subtract(c, self.contours(dl))
            if m and m[2]:
                return m[2]
        top = [ct for ct in c if min(y for _, y in ct[0]) > self.xh * 0.8]
        return top or None

    def plan(self):
        """One entry per mark: status, source, shape(s)."""
        self.collect()
        self.group_shapes()
        items = {}
        # as is
        for mcp, (name, zone, _) in MARKS.items():
            it = {"cp": mcp, "name": name, "zone": zone, "status": "none", "source": "", "variants": {}}
            items[mcp] = it
            if mcp in self.cmap:
                gname = self.cmap[mcp]
                it["status"] = "present"
                it["source"] = L("уже есть в шрифте (") + gname + ")"
                sh = self.contours(gname)
                if sh:  # its shape can still feed the marks made from it (dot below from dot above)
                    r = ref_point(sh, zone)
                    it["shape"] = shift(sh, -r[0], -r[1])
                    if gname not in self.attached and zone != "horn":
                        # drawn but positioned by nothing: give it anchors, leave the drawing alone
                        it["status"] = "attach"
                        it["existing"] = gname
                        it["existing_ref"] = r
                        it["source"] = (L("уже есть (") + gname + L("), но ни к чему не крепится — "
                                        "добавятся только якоря, рисунок не меняется"))
                        w = self.font["hmtx"][gname][0]
                        if w:
                            it["note"] = L("ширина метки %d, не 0: ширину не меняю, движки обнулят её по классу Mark в GDEF") % w
                        fm = self.forms.get(mcp)
                        if fm:
                            for ctx, k in fm["ctx"].items():
                                if ctx != ("latn", "lower", "") and not same_shape(fm["shapes"][k], it["shape"]):
                                    it["variants"][ctx] = fm["shapes"][k]
                    elif gname in self.attached and zone in ("top", "bottom", "ogonek"):
                        # positioned on some letters only: anchors for the others, the old ones stay
                        miss = self.extend_missing(gname, mcp, zone)
                        if miss:
                            cov = self.covered_any(gname)
                            it["status"] = "extend"
                            it["existing"] = gname
                            it["existing_ref"] = r
                            it["extend_glyphs"] = sorted({n for _, n in miss})
                            it["covered_n"] = len({n for cp, n in self.letters() if n in cov})
                            letters = "".join(chr(cp) for cp, _ in miss)
                            it["source"] = (L("уже есть (%s) и крепится к %d буквам; докрепится к %s — "
                                            "старые крепления, рисунок и ширина не меняются") % (
                                                gname, it["covered_n"], letters if len(letters) <= 40 else letters[:40] + "…"))
                continue
            fm = self.forms.get(mcp)
            if fm:
                shapes = fm["shapes"]
                it["status"] = "as_is"
                letters = "".join(sorted({chr(s["letter"]) for s in self.samples[mcp] if not s.get("outlier")}))
                it["source"] = L("извлечено из ") + letters
                it["shape"] = shapes[fm["default"]]
                for ctx, k in fm["ctx"].items():
                    if k != fm["default"]:
                        it["variants"][ctx] = shapes[k]
                if fm["outliers"]:
                    it["note"] = (L("особая форма в ") + "".join(sorted(set(fm["outliers"]))) +
                                  L(" — в разложенном тексте там будет обычная метка"))
                continue
            un = self.unmapped_mark_glyph(mcp)
            if un:
                sh = self.contours(un)
                r = ref_point(sh, zone)
                it.update(status="as_is", source=L("знак ") + un + L(" без юникода"), shape=shift(sh, -r[0], -r[1]))
                continue
            sn, sh = self.spacing_shape(mcp)
            if sh:
                r = ref_point(sh, zone)
                it.update(status="as_is", source=L("пробельный акцент ") + sn, shape=shift(sh, -r[0], -r[1]))
                continue
        # same shape, other place
        moved = [(0x0307, None, L("точка i")), (0x0323, 0x0307, L("точка (как dotaccent)")),
                 (0x0324, 0x0308, L("диэрезис под буквой")), (0x0325, 0x030A, L("кольцо под буквой")),
                 (0x0331, 0x0304, L("макрон под буквой"))]
        for mcp, src, why in moved:
            it = items[mcp]
            if it["status"] != "none":
                continue
            if src is None:
                dot = self.idot()
                if dot:
                    r = ref_point(dot, "top")
                    it.update(status="as_is", source=L("точка i"), shape=shift(dot, -r[0], -r[1]))
                continue
            s = items[src]
            if s.get("shape"):
                sh = s["shape"]
                r = ref_point(sh, it["zone"])
                it.update(status="as_is", source=why + L(" (та же форма)"), shape=shift(sh, -r[0], -r[1]),
                          from_cp=src)
        # derived, with changes
        for tgt, src, op, why in DERIVED:
            it = items[tgt]
            if it["status"] != "none":
                continue
            if src == "comma":
                n = self.cmap.get(0x002C)
                if not n:
                    continue
                sh = self.contours(n)
                b = bbox(sh)
                ced = items[0x0327].get("shape")
                target_h = (bbox(ced)[3] - bbox(ced)[1]) if ced else (b[3] - b[1]) * 0.7
                s = max(0.4, min(1.0, target_h / max(1, b[3] - b[1])))
                sh = scale(sh, s, b[0], b[3])
                r = ref_point(sh, "bottom")
                it.update(status="modified", source=L(why) + " (×%.2f)" % s, shape=shift(sh, -r[0], -r[1]), op=op)
                continue
            s = items[src]
            if not s.get("shape") or s["status"] not in ("as_is", "present", "attach", "extend"):
                continue
            sh = s["shape"]
            x0, y0, x1, y1 = bbox(sh)
            if op == "mirror":
                new = mirror_x(sh, x0 + x1)
            elif op == "vflip":
                new = flip_y(sh, y0 + y1)
            elif op == "double":
                d = int(round((x1 - x0) * 0.85))
                new = shift(sh, -d // 2, 0) + shift(sh, d - d // 2, 0)
            elif op == "pair":
                d = int(round((x1 - x0) * 2.4))
                new = shift(sh, -d // 2, 0) + shift(sh, d - d // 2, 0)
            else:
                continue
            r = ref_point(new, it["zone"])
            it.update(status="modified", source=L(why), shape=shift(new, -r[0], -r[1]), op=op, from_cp=src)
        self.collect_sources(items)
        # notes about fused marks
        for mcp, letters in self.merged.items():
            it = items[mcp]
            msg = L("слито с буквой в ") + "".join(letters[:8]) + ("…" if len(letters) > 8 else "")
            it["note"] = (it.get("note", "") + "; " + msg).strip("; ")
        present = [MARKS[cp][0] for cp, it in items.items() if it["status"] == "present"]
        if present:
            self.warnings.append(L("В шрифте уже есть метки (%s). Новые метки встанут на буквы, но стопки "
                                 "«старая метка + новая» отдельно не настраиваются.") % ", ".join(present))
        self.items = items
        return items

    # ---- 3b. alternatives the user can pick in the page ----

    def collect_sources(self, items):
        """Every outline the font itself offers for a mark: the automatic choice first, then spacing
        accents and their alternates (acute, acute.case, acute.ss01) and mark glyphs without a code
        point. Only the automatic choice keeps the per-context variants (.case, .cy): a hand-picked
        glyph is used everywhere."""
        names = self.order
        for mcp, it in items.items():
            if it["status"] not in ("as_is", "modified"):
                continue
            zone = it["zone"]
            srcs = [{"id": "auto", "label": it["source"], "status": it["status"], "shape": it["shape"],
                     "variants": dict(it.get("variants", {})), "op": it.get("op"), "from_cp": it.get("from_cp")}]

            def add(g, label):
                sh = self.contours(g)
                if not sh:
                    return
                r = ref_point(sh, zone)
                norm = shift(sh, -r[0], -r[1])
                if any(same_shape(norm, x["shape"]) for x in srcs):
                    return
                srcs.append({"id": "glyph:" + g, "label": label, "status": "as_is", "shape": norm,
                             "variants": {}, "op": None, "from_cp": None})

            bases = [self.cmap[scp] for scp in MARKS[mcp][2] if scp in self.cmap]
            bases += [n for n in ("uni%04X" % mcp, it["name"] + "comb") if n in self.rev or n in set(names)]
            for b in bases:
                if b in self.rev and self.rev[b] == mcp:
                    continue
                add(b, L("знак ") + b)
                for g in names:
                    if g.startswith(b + "."):
                        add(g, L("знак ") + g)
            it["sources"] = srcs

    def choose(self, cp, sid):
        """Use another source for a mark (from the page's inspector)."""
        it = self.items[cp]
        for src in it.get("sources", []):
            if src["id"] == sid:
                it.update(shape=src["shape"], variants=dict(src["variants"]), status=src["status"],
                          op=src["op"], from_cp=src["from_cp"], source=src["label"], chosen=sid)
                return True
        return False

    # ---- 4. anchors ----

    def letters(self):
        out = []
        for cp, n in self.cmap.items():
            if script_of(cp) != "other" and unicodedata.category(chr(cp)).startswith("L") and self.contours(n):
                out.append((cp, n))
        for k, n in self.dotless.items():
            if n:
                out.append((ord(k), n))  # dotless i/j behave like i/j
        return out

    def zone_center(self, name, zone, cp):
        sh = self.contours(name)
        b = bbox(sh)
        h = self.ch if case_of(cp) == "upper" else self.xh
        band = max(20, h * 0.25)
        pts = [p for pts, _ in sh for p in pts]
        if zone == "top":
            sel = [x for x, y in pts if y >= b[3] - band]
        else:
            sel = [x for x, y in pts if y <= b[1] + band]
        if not sel:
            sel = [b[0], b[2]]
        return (min(sel) + max(sel)) / 2, b

    def ctx_for(self, cp, n, mcp):
        """Context of a mark on a letter: as ctx_of, but a top mark over b d h k l takes the capital
        form, as over a capital of the same height (Brill does this: gravecomb.cap over b)."""
        ctx = ctx_of(cp, mcp)
        if MARKS[mcp][1] == "top" and ctx[1] == "lower" and not ctx[2] and self.tall_lower(n, cp):
            ctx = (ctx[0], "upper", ctx[2])
        return ctx

    def hint_source(self, shape, mcp):
        return self.find_source(shape, mcp, need_program=True)

    def find_source(self, shape, mcp, need_program=False):
        """A hinted glyph of the font whose outline is this mark exactly, only moved: the component
        of á, the spacing accent ´, a mark glyph without a code. Returns (name, dx, dy) with
        glyph = shape moved by (dx, dy), or None. Its instructions fit the mark as they are, provided
        the mark keeps the glyph's own position."""
        if not shape:
            return None
        glyf = self.font["glyf"]
        names = []
        for smp in self.samples.get(mcp, []):
            g = glyf[smp["pname"]]
            if g.isComposite():
                names += [c.glyphName for c in g.components if c.glyphName != smp["base"]]
        names += [self.cmap[c] for c in MARKS[mcp][2] if c in self.cmap]
        chosen = self.items.get(mcp, {}).get("chosen", "") if hasattr(self, "items") else ""
        if chosen.startswith("glyph:"):
            names.insert(0, chosen[6:])
        nm = MARKS[mcp][0]
        for base in (nm, nm + "comb", "uni%04X" % mcp):
            names += [base, base + ".case", base + ".cap", base + "comb.case"]
        order = set(self.font.getGlyphOrder())
        seen = set()
        target = [len(pts) for pts, _ in shape]
        for n in names:
            if n in seen or n not in order:
                continue
            seen.add(n)
            g = glyf[n]
            if g.isComposite() or g.numberOfContours <= 0:
                continue
            if need_program and (not hasattr(g, "program") or not g.program.getBytecode()):
                continue
            other = self.contours(n)
            if [len(pts) for pts, _ in other] != target:
                continue
            dx = other[0][0][0][0] - shape[0][0][0][0]
            dy = other[0][0][0][1] - shape[0][0][0][1]
            if all(fa == fb and all((qa[0] - pa[0], qa[1] - pa[1]) == (dx, dy) for pa, qa in zip(a, b))
                   for (a, fa), (b, fb) in zip(shape, other)):
                return n, dx, dy
        return None

    def mark_forms(self, gname):
        """The mark glyph and the forms the font itself swaps it for (uni0308.case on capitals,
        .narrow, .cy…): by GSUB single substitution, and by name."""
        out = {gname}
        if "GSUB" in self.font and self.font["GSUB"].table.LookupList:
            for lk in self.font["GSUB"].table.LookupList.Lookup:
                for st in lk.SubTable:
                    typ = lk.LookupType
                    if typ == 7:
                        typ, st = st.ExtensionLookupType, st.ExtSubTable
                    if typ == 1 and gname in getattr(st, "mapping", {}):
                        out.add(st.mapping[gname])
                    elif typ == 3 and gname in getattr(st, "alternates", {}):
                        out.update(st.alternates[gname])
        out.update(n for n in self.order if n.startswith(gname + "."))
        return out

    def covered_any(self, gname):
        cov = set()
        for f in self.mark_forms(gname):
            cov |= self.covered.get(f, set())
        return cov

    def extend_missing(self, gname, mcp, zone):
        """Letters the font promises with this mark (see needs) that neither the mark nor any of its own
        forms is attached to. Letters nobody writes with it (б̈, ш́, ß́), pairs the font has no letter
        for (Ȧ in a font without Ȧ), precomposed letters, ligatures and ª º do not count: a font
        that leaves them out does it on purpose."""
        cov = self.covered_any(gname)
        out = []
        for cp, n in self.letters():
            if unicodedata.decomposition(chr(cp)):
                continue  # precomposed, compatibility (ﬁ ª) or a stand-in for another letter (U+1FBE ι)
            if cp in (0x131, 0x237):
                continue  # dotless i/j stand in for i/j below
            g = n
            dk = DOTTED.get(cp)
            if zone == "top" and dk and self.dotless.get(dk):
                g = self.dotless[dk]  # ccmp makes i + ◌̈ into ı + ◌̈
            if g in cov or not self.needs(cp, mcp):
                continue
            if any((n, f) in self.lig_pairs() for f in self.mark_forms(gname)):
                continue  # the font's GSUB glues letter + mark into the ready letter (Brill: ι + ◌̀ → ὶ)
            out.append((cp, g))
        return out

    def lig_pairs(self):
        """(letter glyph, mark glyph) pairs some GSUB ligature turns into one glyph."""
        if getattr(self, "_lig_pairs", None) is None:
            pairs = set()
            if "GSUB" in self.font and self.font["GSUB"].table.LookupList:
                for lk in self.font["GSUB"].table.LookupList.Lookup:
                    for st in lk.SubTable:
                        typ = lk.LookupType
                        if typ == 7:
                            typ, st = st.ExtensionLookupType, st.ExtSubTable
                        if typ == 4:
                            for first, ligs in st.ligatures.items():
                                for lig in ligs:
                                    if len(lig.Component) == 1:
                                        pairs.add((first, lig.Component[0]))
            self._lig_pairs = pairs
        return self._lig_pairs

    def needs(self, cp, mcp):
        """The font itself promises this letter with this mark: it has the precomposed letter (ӛ, Ă),
        or the pair is written only decomposed (stress а́) in a script the font has an alphabet for.
        Then the decomposed spelling must work too."""
        nfc = unicodedata.normalize("NFC", chr(cp) + chr(mcp))
        if len(nfc) == 1:
            return ord(nfc) in self.cmap
        if (cp, mcp) in LANG_DECOMPOSED:
            sc = script_of(cp)
            return sum(1 for c in self.cmap if script_of(c) == sc and unicodedata.category(chr(c)) == "Ll") >= 20
        return False

    def dotted_skip(self, cp, n, zone):
        dk = DOTTED.get(cp)
        return zone == "top" and bool(dk) and bool(self.dotless.get(dk)) and n != self.dotless[dk]

    def tall_lower(self, name, cp):
        """A lowercase letter that rises well above the x-height (b d h k l, б, δ λ): a top mark sits
        over its ascender, like over a capital."""
        if case_of(cp) != "lower":
            return False
        b = bbox(self.contours(name))
        return bool(b) and b[3] > self.xh + 0.5 * max(self.ch - self.xh, 40)

    def advance_center(self, name, y):
        """Middle of the advance width at height y: upright it is advance/2, italic follows the
        slant from the middle of the x-height."""
        import math
        slope = math.tan(math.radians(-self.italic)) if self.italic else 0.0
        return self.advance(name) / 2 + slope * (y - self.xh / 2)

    def foot_right(self, name):
        """Rightmost ink near the baseline: where an ogonek hangs from."""
        sh = self.contours(name)
        pts = [p for c, _ in sh for p in c if -10 <= p[1] <= max(30, self.xh * 0.15)]
        if not pts:
            b = bbox(sh)
            return b[2] if b else 0
        return max(x for x, _ in pts)

    def anchors(self, selected):
        """base anchors: (mark cp, base glyph) -> ((x, y), exact?)"""
        res = {}
        letters = self.letters()
        stats = {}
        self.conflicts = defaultdict(list)
        # Latin samples first, so they own a base glyph shared with another script
        for mcp in self.samples:
            self.samples[mcp].sort(key=lambda s: s["ctx"][0] != "latn")
        for mcp in selected:
            it = self.items[mcp]
            zone = it["zone"]
            src = it.get("from_cp") if it["status"] in SELECTABLE else None
            data = self.samples.get(mcp) or (self.samples.get(src) if src and MARKS[src][1] == zone else None) or []
            # measured
            for s in data:
                if s.get("outlier"):
                    continue
                ax, ay = s["anchor"]
                if it.get("op") == "mirror":
                    c, _ = self.zone_center(s["base"], zone, s["base_cp"])
                    ax = int(round(2 * c - ax))
                key = (mcp, s["base"])
                if key in res:
                    # one base glyph, two letters (ï and Ukrainian ї both sit on dotless i): Latin wins
                    if s["ctx"][0] != "latn":
                        self.conflicts[mcp].append(chr(s["letter"]))
                        continue
                res[key] = ((int(ax), int(ay)), mcp in self.samples)
            if zone == "ogonek":
                stats[mcp] = [(s["anchor"][0] - self.foot_right(s["base"]), s["anchor"][1]) for s in data
                              if not s.get("outlier")]
                continue
            # offsets for estimation, per case
            if zone not in ("top", "bottom"):
                continue
            offs = defaultdict(list)
            for s in data:
                if s.get("outlier") or s["ctx"][2] == "alt":
                    continue  # the vertical caron of ď sits aside: not a habit of the regular caron
                c, b = self.zone_center(s["base"], zone, s["base_cp"])
                gap = s["anchor"][1] - b[3] if zone == "top" else b[1] - s["anchor"][1]
                dxo = s["anchor"][0] - c
                if it.get("op") == "mirror":
                    dxo = -dxo
                offs[case_of(s["base_cp"])].append((dxo, gap))
            stats[mcp] = offs
        # fallback gaps from every measured mark in the zone
        allgap = defaultdict(list)
        for mcp, ss in self.samples.items():
            for s in ss:
                zone = s["zone"]
                if zone not in ("top", "bottom") or s.get("outlier") or s["ctx"][2] == "alt":
                    continue
                c, b = self.zone_center(s["base"], zone, s["base_cp"])
                gap = s["anchor"][1] - b[3] if zone == "top" else b[1] - s["anchor"][1]
                allgap[(zone, case_of(s["base_cp"]))].append(gap)
        self.allgap = allgap
        self.estimated = defaultdict(int)
        for mcp in selected:
            zone = self.items[mcp]["zone"]
            if zone == "ogonek":
                # hangs from the right foot: the font's own offset if any ą ę į ų are composed,
                # otherwise a third of the ogonek's width in from the right edge, slightly up
                o = stats.get(mcp) or []
                x0, y0, x1, y1 = bbox(self.items[mcp]["shape"])
                dxo = statistics.median(v[0] for v in o) if o else -round((x1 - x0) * 0.35)
                dy = statistics.median(v[1] for v in o) if o else round((y1 - y0) * 0.1)
                for cp, n in letters:
                    if (mcp, n) not in res:
                        res[(mcp, n)] = ((int(round(self.foot_right(n) + dxo)), int(dy)), False)
                        self.estimated[mcp] += 1
                continue
            if zone not in ("top", "bottom"):
                continue
            for cp, n in letters:
                if (mcp, n) in res:
                    continue
                dk = DOTTED.get(cp)
                if zone == "top" and dk and self.dotless.get(dk) and n != self.dotless[dk]:
                    continue  # ccmp swaps i for dotless i before a top mark
                case = case_of(cp)
                # b d h k l: centred on the advance (Brill) or over the ascender stem (SF), see
                # self.tall; the gap and the mark's own shift are taken from capitals, which sit at
                # the same height
                tall = zone == "top" and self.tall_lower(n, cp)
                if tall:
                    case = "upper"
                o = stats[mcp].get(case) or stats[mcp].get("lower" if case == "upper" else "upper") or []
                if o:
                    dxo = statistics.median(v[0] for v in o)
                    gap = statistics.median(v[1] for v in o)
                else:
                    dxo = 0
                    g = allgap.get((zone, case)) or allgap.get((zone, "lower")) or [round(self.xh * 0.12)]
                    gap = statistics.median(g)
                c, b = self.zone_center(n, zone, cp)
                y = b[3] + gap if zone == "top" else b[1] - gap
                if tall and self.tall == "center":
                    c = self.advance_center(n, b[3])
                if zone == "top" and self.italic:
                    pass  # the zone centre already follows the slant; dxo carries the font's own habit
                res[(mcp, n)] = ((int(round(c + dxo)), int(round(y))), False)
                self.estimated[mcp] += 1
        for mcp in selected:
            it = self.items[mcp]
            if it["status"] == "extend":
                # only the letters that need it; everything else stays as the font has it
                need = set(it.get("extend_glyphs", ()))
                for key in [k for k in res if k[0] == mcp and k[1] not in need]:
                    del res[key]
        self.apply_adjust(res, letters)
        return res

    def apply_adjust(self, res, letters):
        """Manual shifts from the page or a JSON file. Only estimated positions move: a measured
        one repeats a ready-made letter of the font and stays equal to it."""
        self.adjusted = set()
        if not self.adjust:
            return
        cps_of = defaultdict(list)
        for cp, n in letters:
            cps_of[n].append(cp)
        for key, ((x, y), exact) in list(res.items()):
            if exact:
                continue
            mcp, n = key
            dx = dy = 0
            for r in self.adjust:
                if r["mark"] not in ("*", mcp):
                    continue
                if any(group_has(self, r["group"], cp, n) for cp in cps_of.get(n, [])):
                    dx += r["dx"]
                    dy += r["dy"]
            if dx or dy:
                res[key] = ((x + dx, y + dy), False)
                self.adjusted.add(key)


# --------------------------------------------------------------------------------------------
# Building
# --------------------------------------------------------------------------------------------


TALL_MODES = ("center", "stem")


# ---------------------------------------------------------------------------------------------
# Variable TrueType: a new mark is a composite of a glyph the font already varies (the accent the
# shape was taken from), so it follows every master by itself; anchors get deltas in GDEF
# ---------------------------------------------------------------------------------------------

def var_filter(an):
    """In a variable font a mark can be made only from a glyph of the font with exactly its outline
    (it becomes a composite of it); shapes cut out of a letter, mirrored or flipped have no
    variations to follow, so they are not offered."""
    an.variable = True
    an.synthetic = {}
    for cp, it in an.items.items():
        if it["status"] not in ("as_is", "modified"):
            continue
        src = an.find_source(it.get("shape"), cp) if it["status"] == "as_is" else None
        if not src:
            it["status"] = "none"
            it["note"] = (L("вариативный шрифт: нет отдельного знака с этой формой, а форма, вынутая из буквы "
                          "или изменённая, не будет меняться по мастерам"))
            it.pop("sources", None)
            continue
        it["var_src"] = {None: src}
        for ctx, sh in list(it.get("variants", {}).items()):
            vs = an.find_source(sh, cp)
            if vs:
                it["var_src"][ctx] = vs
            else:
                del it["variants"][ctx]
        it["sources"] = [x for x in it.get("sources", []) if x["id"] == "auto" or x["id"].startswith("glyph:")]


def var_masters(font):
    """Normalised peak locations of all gvar tuples: the masters (and intermediate sources)."""
    gv = font["gvar"]
    locs = set()
    for name in font.getGlyphOrder():
        for tv in gv.variations.get(name, []):
            loc = tuple(sorted((ax, round(peak, 6)) for ax, (lo, peak, hi) in tv.axes.items() if peak))
            if loc:
                locs.add(loc)
    return [dict(l) for l in sorted(locs)]


def to_user(font, loc):
    """Normalised location -> user coordinates of fvar (through the inverse of avar)."""
    from fontTools.varLib.models import piecewiseLinearMap
    avar = font["avar"].segments if "avar" in font else {}
    out = {}
    for a in font["fvar"].axes:
        v = loc.get(a.axisTag, 0.0)
        seg = avar.get(a.axisTag)
        if seg:
            v = piecewiseLinearMap(v, {b: k for k, b in seg.items()})
        out[a.axisTag] = a.defaultValue + v * ((a.defaultValue - a.minValue) if v < 0 else (a.maxValue - a.defaultValue))
    return out


def master_analyses(data, font, tall, adjust, choices):
    """The same analysis on a static instance at every master."""
    out = []
    for loc in var_masters(font):
        # read at the master through the glyph set: no instance has to be cut and saved
        _, ak = analyze_bytes(data, tall, adjust, location=loc)
        for cp, sid in (choices or {}).items():
            if int(cp) in ak.items and sid != "auto":
                ak.choose(int(cp), sid)
        out.append((loc, ak))
    return out


def vary_anchors(font, new_lookups, plan, anchors, masters, selected, mark_src):
    """Give the anchors of our new mark lookups the values measured at every master, as deltas in the
    GDEF variation store (added next to the font's own data, never changing it)."""
    from fontTools.varLib.models import VariationModel
    from fontTools.varLib.varStore import OnlineVarStoreBuilder
    axis_tags = [a.axisTag for a in font["fvar"].axes]
    model = VariationModel([{}] + [loc for loc, _ in masters], axisOrder=axis_tags)
    builder = OnlineVarStoreBuilder(axis_tags)
    builder.setModel(model)
    per = [ak.anchors(selected) for _, ak in masters]
    glyph_cp = {g: e["cp"] for e in plan for g in plan_marks(e)}
    todo = []  # (anchor, axis "X"/"Y", varIdx)
    n_var = 0

    def put(anc, xs, ys):
        nonlocal n_var
        for axis, vals in (("X", xs), ("Y", ys)):
            if len(set(vals)) > 1:
                _, idx = builder.storeMasters([int(round(v)) for v in vals])
                todo.append((anc, axis, idx))
                n_var += 1

    def mark_ref(ak, g):
        src, ox, oy = mark_src[g]
        e = next(e for e in plan if g in plan_marks(e))
        r = ref_point(ak.contours(src), e["zone"])
        return r[0] + ox, r[1] + oy

    for lk in new_lookups:
        for st in lk.SubTable:
            typ = lk.LookupType
            if typ == 9:
                typ, st = st.ExtensionLookupType, st.ExtSubTable
            if typ != 4:
                continue
            cls_cp = {}
            for mi, mg in enumerate(st.MarkCoverage.glyphs):
                rec = st.MarkArray.MarkRecord[mi]
                cls_cp[rec.Class] = glyph_cp.get(mg)
                if mg in mark_src:
                    refs = [mark_ref(ak, mg) for _, ak in masters]
                    put(rec.MarkAnchor, [rec.MarkAnchor.XCoordinate] + [r[0] for r in refs],
                        [rec.MarkAnchor.YCoordinate] + [r[1] for r in refs])
            for bi, bg in enumerate(st.BaseCoverage.glyphs):
                for k, anc in enumerate(st.BaseArray.BaseRecord[bi].BaseAnchor):
                    cp = cls_cp.get(k)
                    if anc is None or cp is None:
                        continue
                    vals = [p.get((cp, bg)) for p in per]
                    xs = [anc.XCoordinate] + [v[0][0] if v else anc.XCoordinate for v in vals]
                    ys = [anc.YCoordinate] + [v[0][1] if v else anc.YCoordinate for v in vals]
                    put(anc, xs, ys)
    if not todo:
        return 0, 0
    store = builder.finish(optimize=False)
    gdef = font["GDEF"].table
    if gdef.Version < 0x00010003:
        if gdef.Version < 0x00010002:
            gdef.MarkGlyphSetsDef = None
        gdef.Version = 0x00010003
    old = getattr(gdef, "VarStore", None)
    if old is None:
        gdef.VarStore = store
        outer0 = 0
    else:
        # our regions joined to the font's list (reusing equal ones), our data appended after its own
        regs = old.VarRegionList.Region
        key = lambda r: tuple((a.StartCoord, a.PeakCoord, a.EndCoord) for a in r.VarRegionAxis)
        have = {key(r): i for i, r in enumerate(regs)}
        remap = {}
        for i, r in enumerate(store.VarRegionList.Region):
            k = key(r)
            if k not in have:
                regs.append(r)
                have[k] = len(regs) - 1
            remap[i] = have[k]
        old.VarRegionList.RegionCount = len(regs)
        outer0 = len(old.VarData)
        for vd in store.VarData:
            vd.VarRegionIndex = [remap[i] for i in vd.VarRegionIndex]
            old.VarData.append(vd)
        old.VarDataCount = len(old.VarData)
    for anc, axis, idx in todo:
        dev = ot.Device()
        dev.DeltaFormat = 0x8000
        dev.StartSize = (idx >> 16) + outer0
        dev.EndSize = idx & 0xFFFF
        anc.Format = 3
        if axis == "X":
            anc.XDeviceTable = dev
            if not hasattr(anc, "YDeviceTable"):
                anc.YDeviceTable = None
        else:
            anc.YDeviceTable = dev
            if not hasattr(anc, "XDeviceTable"):
                anc.XDeviceTable = None
    return n_var, len(masters)


def hvar_extend(font, new_names):
    """New glyphs have width 0 at every master: HVAR gets zero rows / mappings for them."""
    if "HVAR" not in font:
        return
    hv = font["HVAR"].table
    store = hv.VarStore
    vd = store.VarData[0]

    def zero_row():
        vd.Item.append([0] * vd.VarRegionCount)
        vd.ItemCount = len(vd.Item)
        return len(vd.Item) - 1
    if hv.AdvWidthMap is None:
        n = len(font.getGlyphOrder())
        while len(vd.Item) < n:
            zero_row()
    else:
        inner = zero_row()
        for m in ("AdvWidthMap", "LsbMap", "RsbMap"):
            mp = getattr(hv, m, None)
            if mp is not None:
                for g in new_names:
                    mp.mapping[g] = inner  # outer 0

# groups a manual shift can apply to; "cp:0062" is a single letter
GROUPS = {"all": "все буквы", "lower": "строчные", "upper": "прописные", "tall": "строчные с выносным",
          "latn": "латиница", "cyrl": "кириллица", "grek": "греческий"}


def group_has(an, group, cp, n):
    if group == "all":
        return True
    if group in ("lower", "upper"):
        return case_of(cp) == group
    if group == "tall":
        return an.tall_lower(n, cp)
    if group in ("latn", "cyrl", "grek"):
        return script_of(cp) == group
    if group.startswith("cp:"):
        return cp == int(group[3:], 16)
    return False


def norm_adjust(adjust):
    """[{"mark": "0301" | "*", "group": "tall" | "cp:0062" | …, "dx": 10, "dy": 0}, …] → checked list."""
    if not adjust:
        return []
    if isinstance(adjust, (str, bytes)):
        adjust = json.loads(adjust)
    if isinstance(adjust, dict):
        adjust = adjust.get("rules", [])
    out = []
    for r in adjust:
        m = r.get("mark", "*")
        mark = "*" if m in ("*", None, "") else (int(m, 16) if isinstance(m, str) else int(m))
        g = r.get("group", "all")
        if g not in GROUPS and not (isinstance(g, str) and g.startswith("cp:")):
            raise ValueError(L("Сдвиг: нет группы %r") % g)
        dx, dy = int(r.get("dx", 0)), int(r.get("dy", 0))
        if dx or dy:
            out.append({"mark": mark, "group": g, "dx": dx, "dy": dy})
    return out


def unwrap(data):
    """WOFF / WOFF2 -> plain sfnt bytes and the flavor to pack the result back into (None for TTF/OTF).
    Everything in between works on the plain font, and the comparison with the source too."""
    if data[:4] not in (b"wOFF", b"wOF2"):
        return data, None
    t = TTFont(io.BytesIO(data))
    flavor = t.flavor
    t.flavor = None
    b = io.BytesIO()
    t.save(b)
    return b.getvalue(), flavor


def wrap(data, flavor):
    if not flavor:
        return data
    t = TTFont(io.BytesIO(data))
    t.flavor = flavor
    b = io.BytesIO()
    t.save(b)
    return b.getvalue()


def analyze_bytes(data, tall="center", adjust=None, location=None):
    data, _ = unwrap(data)
    font = TTFont(io.BytesIO(data))  # glyphs are expanded only when read: a CJK font has 28 000 of them
    check_font(font)
    an = Analysis(font, location)
    if tall not in TALL_MODES:
        raise ValueError("tall: %s" % " / ".join(TALL_MODES))
    an.tall = tall
    an.adjust = norm_adjust(adjust)
    an.plan()
    if "fvar" in font:
        var_filter(an)
    return font, an


def mark_coverage(font):
    """mark glyph -> base glyphs some mark-to-base lookup really attaches it to (a base record with an
    anchor for the mark's class), and the set of glyphs any mark-to-mark lookup already handles."""
    cov = defaultdict(set)
    mm = set()
    if "GPOS" not in font or not font["GPOS"].table.LookupList:
        return cov, mm
    for lk in font["GPOS"].table.LookupList.Lookup:
        for st in lk.SubTable:
            typ = lk.LookupType
            if typ == 9:
                typ, st = st.ExtensionLookupType, st.ExtSubTable
            if typ == 4:
                marks = st.MarkCoverage.glyphs
                bases = st.BaseCoverage.glyphs
                for mi, m in enumerate(marks):
                    k = st.MarkArray.MarkRecord[mi].Class
                    for bi, b in enumerate(bases):
                        if st.BaseArray.BaseRecord[bi].BaseAnchor[k] is not None:
                            cov[m].add(b)
            elif typ == 5:
                for m in st.MarkCoverage.glyphs:
                    cov[m].update(st.LigatureCoverage.glyphs)
            elif typ == 6:
                mm.update(st.Mark1Coverage.glyphs)
                mm.update(st.Mark2Coverage.glyphs)
    return cov, mm


def attached_marks(font):
    """Glyphs some mark-to-base or mark-to-ligature lookup already positions."""
    out = set()
    if "GPOS" not in font or not font["GPOS"].table.LookupList:
        return out
    for lk in font["GPOS"].table.LookupList.Lookup:
        for st in lk.SubTable:
            typ = lk.LookupType
            if typ == 9:
                typ, st = st.ExtensionLookupType, st.ExtSubTable
            if typ in (4, 5):
                out.update(st.MarkCoverage.glyphs)
    return out


def check_font(font):
    if "CFF2" in font:
        raise Unsupported(L("Вариативный OTF (CFF2). Пока поддерживаются статичные TTF и OTF и вариативные TTF."))
    if "glyf" not in font and "CFF " not in font:
        raise Unsupported(L("Нет ни glyf, ни CFF: это не шрифт с контурами."))
    if "CFF " in font and hasattr(font["CFF "].cff.topDictIndex[0], "FDArray"):
        raise Unsupported(L("OTF с CID-ключами (CJK) пока не поддерживается."))
    if "fvar" in font and "gvar" not in font:
        raise Unsupported(L("Вариативный шрифт без gvar — такой пока не поддерживается."))


def mark_glyph_layout(an, shape, zone):
    """Place a mark (normalised: ref point at 0,0) left of the origin, at its usual height, so that
    without GPOS it still lands roughly over the previous letter."""
    on = an.cmap.get(ord("o")) or an.cmap.get(ord("n"))
    ow = an.font["hmtx"][on][0] if on else an.upm // 2
    x = -ow // 2
    if zone == "top":
        y = an.xh + round(an.xh * 0.12)
    elif zone == "horn":
        y = round(an.xh * 0.8)
        x = -round(ow * 0.15)
    else:
        y = -round(an.xh * 0.06)
    return x, y


def unique_name(existing, base):
    n = base
    k = 1
    while n in existing:
        n = "%s.%d" % (base, k)
        k += 1
    existing.add(n)
    return n


def make_charstring(shape, top):
    """A CFF charstring (width 0) for a shape read by cff_contours."""
    from fontTools.pens.t2CharStringPen import T2CharStringPen
    pen = T2CharStringPen(0, None)
    for pts, fl in shape:
        if not pts:
            continue
        if OFF_CUBIC in fl or all(f == 1 for f in fl):
            st, segs = cubic_segments(pts, fl) if 1 in fl else (pts[0], [])
            pen.moveTo(st)
            for kind, ps in segs:
                if kind == "C":
                    pen.curveTo(*ps)
                elif ps[0] != st or kind != "L":
                    pen.lineTo(ps[0])
            pen.closePath()
        else:  # quadratic contour (a mark made from a TrueType shape): let the pen convert it
            from fontTools.pens.pointPen import SegmentToPointPen  # noqa: F401
            seq = list(zip(pts, fl))
            s0 = fl.index(1) if 1 in fl else 0
            seq = seq[s0:] + seq[:s0]
            pen.moveTo(seq[0][0])
            buf = []
            for q, f in seq[1:] + [seq[0]]:
                if f:
                    if buf:
                        pen.qCurveTo(*buf, q)
                        buf = []
                    else:
                        pen.lineTo(q)
                else:
                    buf.append(q)
            pen.closePath()
    priv = top.Private if hasattr(top, "Private") else None
    return pen.getCharString(private=priv, globalSubrs=top.GlobalSubrs if hasattr(top, "GlobalSubrs") else None)


def add_cff_glyph(font, name, shape):
    cff = font["CFF "].cff
    top = cff.topDictIndex[0]
    cs = make_charstring(shape, top)
    cs.private = getattr(top, "Private", None)
    cs.globalSubrs = cff.GlobalSubrs
    chars = top.CharStrings
    idx = chars.charStringsIndex
    idx.items.append(cs)
    chars.charStrings[name] = len(idx.items) - 1
    top.charset.append(name)
    return cs


def make_glyph(shape, glyf):
    g = Glyph()
    pts, ends, flags = [], [], []
    for p, f in shape:
        pts.extend(p)
        flags.extend(f)
        ends.append(len(pts) - 1)
    g.numberOfContours = len(ends)
    g.coordinates = GlyphCoordinates(pts)
    g.endPtsOfContours = ends
    g.flags = bytearray(flags)
    g.program = ttProgram.Program()
    g.program.fromBytecode(b"")
    g.recalcBounds(glyf)
    return g


def report(an):
    """JSON-able description for the page."""
    items = []
    samples_lc = [c for c in "oane" if ord(c) in an.cmap][:2]
    samples_uc = [c for c in "OAEH" if ord(c) in an.cmap][:1]
    samples_cy = [c for c in "оеиО" if ord(c) in an.cmap][:1]
    selectable = [cp for cp, it in an.items.items() if it["status"] in SELECTABLE]
    anchors = an.anchors(selectable)
    asc = an.font["hhea"].ascent
    desc = an.font["hhea"].descent
    stacks = stack_pairs(an)
    live = {int(x["cp"], 16): x["text"] for x in live_samples(an, selectable)}
    for cp, it in sorted(an.items.items()):
        e = {"cp": cp, "hex": "%04X" % cp, "char": "◌" + chr(cp), "name": it["name"],
             "uname": unicodedata.name(chr(cp), ""),
             "zone": it["zone"], "status": it["status"], "source": it["source"], "note": it.get("note", ""),
             "variants": sorted(suffix_of(c) for c in it.get("variants", {}))}
        if it["status"] in SELECTABLE:
            exact = sum(1 for (m, b), (_, ex) in anchors.items() if m == cp and ex)
            est = sum(1 for (m, b), (_, ex) in anchors.items() if m == cp and not ex)
            e["anchors"] = {"exact": exact, "estimated": est}
            # mark-to-mark: which upper marks the font already stacks on this one (ấ = â + ́);
            # every other mark of the same zone gets an estimated position at build time
            if it["zone"] in ("top", "bottom"):
                e["stack"] = sorted(u for l, u in stacks if l == cp)
            e["live"] = live.get(cp, "")
            e["preview"] = preview(an, it, anchors, samples_lc + samples_uc + samples_cy, asc, desc)
            sh = it["shape"]
            e["glyph"] = {"d": svg_d(sh), "bbox": bbox(sh)}
            e["sources"] = []
            for src in it.get("sources", []):
                tmp = dict(it, shape=src["shape"], variants=src["variants"])
                e["sources"].append({"id": src["id"], "label": src["label"], "status": src["status"],
                                     "preview": preview(an, tmp, anchors, samples_lc + samples_uc + samples_cy, asc, desc)})
        elif it.get("shape"):
            e["glyph"] = {"d": svg_d(it["shape"]), "bbox": bbox(it["shape"])}
        items.append(e)
    return {"version": VERSION, "font": font_facts(an), "items": items, "presets": [dict(p, title=L(p["title"]), about=L(p["about"])) for p in PRESETS],
            "warnings": an.warnings, "tall": an.tall, "tall_letters": tall_letters(an), "ru_stress": ru_stress(an)}


def tall_letters(an):
    """Basic lowercase letters with an ascender: the ones the center/stem choice affects."""
    return "".join(c for c in "bdfhklt" + "бђћ" + "βδζθλξ" if ord(c) in an.cmap and an.tall_lower(an.cmap[ord(c)], ord(c)))


def ctx_fallbacks(ctx):
    s, c, g = ctx
    out = [ctx, ("latn", c, g), (s, c, ""), ("latn", c, "")]
    seen = []
    for x in out:
        if x not in seen:
            seen.append(x)
    return seen


def shape_for_ctx(it, ctx):
    v = it.get("variants", {})
    for c in ctx_fallbacks(ctx):
        if c in v:
            return v[c]
    return it["shape"]


def preview(an, it, anchors, chars, asc, desc):
    x = 0
    paths = []
    top, bot = asc, desc
    for ch in chars:
        cp = ord(ch)
        n = an.cmap[cp]
        if it["zone"] == "top" and ch in "ij" and an.dotless.get(ch):
            n = an.dotless[ch]
        a = anchors.get((it["cp"], n))
        paths.append({"d": svg_d(an.contours(n), x, 0), "kind": "base"})
        bb = bbox(an.contours(n))
        if bb:
            top, bot = max(top, bb[3]), min(bot, bb[1])
        if a:
            sh = shape_for_ctx(it, an.ctx_for(cp, n, it["cp"]))
            paths.append({"d": svg_d(sh, x + a[0][0], a[0][1]), "kind": "exact" if a[1] else "estimated"})
            mb = bbox(sh)
            if mb:  # a tilde over Õ rises above the ascender: the picture must not cut it
                top, bot = max(top, mb[3] + a[0][1]), min(bot, mb[1] + a[0][1])
        x += an.advance(n)
    return {"w": x, "asc": top, "desc": bot, "paths": paths}


def font_facts(an):
    name = an.font["name"]
    fam = name.getDebugName(4) or name.getDebugName(1) or "?"
    gpos = an.font["GPOS"].table if "GPOS" in an.font else None
    return {"name": fam, "glyphs": len(an.order), "upm": an.upm,
            "tables": sorted(t for t in an.font.keys() if t != "GlyphOrder"),
            "gpos_features": sorted({r.FeatureTag for r in gpos.FeatureList.FeatureRecord}) if gpos and gpos.FeatureList else [],
            "has_kern_feature": bool(gpos and gpos.FeatureList and any(r.FeatureTag == "kern" for r in gpos.FeatureList.FeatureRecord)),
            "hinted": "fpgm" in an.font or "prep" in an.font}


# ---- layout ----

def langsystems(font, an):
    pairs = []
    for tag in ("GSUB", "GPOS"):
        if tag in font and font[tag].table.ScriptList:
            for sr in font[tag].table.ScriptList.ScriptRecord:
                if sr.Script.DefaultLangSys is not None:
                    pairs.append((sr.ScriptTag, "dflt"))
                for lr in sr.Script.LangSysRecord:
                    pairs.append((sr.ScriptTag, lr.LangSysTag.strip()))
    if not pairs:
        scripts = {script_of(cp) for cp in an.cmap if unicodedata.category(chr(cp)).startswith("L")} - {"other"}
        pairs = [("DFLT", "dflt"), ("latn", "dflt")] + [(s, "dflt") for s in ("cyrl", "grek") if s in scripts]
    seen = []
    for p in pairs:
        if p not in seen:
            seen.append(p)
    # feaLib wants DFLT first
    seen.sort(key=lambda p: (p[0] != "DFLT", ))
    return seen


def fea_glyphs(names):
    return "[" + " ".join("\\" + n for n in names) + "]"


def plan_marks(e):
    """Every mark glyph of a plan entry: the mark, its new variants and the font's own forms."""
    return [g for g, _ in e["glyphs"].values()] + sorted(e.get("forms", {}))


def build_fea(an, plan, anchors, mkmk, lss):
    """plan: list of dicts {cp, zone, glyphs: {ctx_or_None: (glyphname, anchor)}}"""
    lines = []
    for s, l in lss:
        lines.append("languagesystem %s %s;" % (s, l))
    # mark classes
    for p in plan:
        for gn, (ax, ay) in list(p["glyphs"].values()) + sorted(p.get("forms", {}).items()):
            lines.append("markClass \\%s <anchor %d %d> @M_%04X;" % (gn, ax, ay, p["cp"]))
    # GSUB: dotless i/j, context variants
    gsub = []
    top_marks = [g for p in plan if p["zone"] == "top" for g, _ in p["glyphs"].values()]
    if top_marks:
        for cp, ch in sorted(DOTTED.items()):
            dl = an.dotless.get(ch)
            if dl and an.cmap.get(cp) and an.cmap[cp] != dl:
                # a mark the font already attaches to this dotted letter keeps its own way (ї = ї in hhsans)
                tml = [g for p in plan if p["zone"] == "top" for g, _ in p["glyphs"].values()
                       if not (p.get("extend") and an.cmap[cp] in an.covered_any(g))]
                if tml:
                    gsub.append("    sub \\%s' %s by \\%s;" % (an.cmap[cp], fea_glyphs(tml), dl))
    variant_lookups = []
    all_marks = [g for p in plan for g, _ in p["glyphs"].values()]
    # specific contexts first: comma group, then other scripts, then the generic Latin ones, which
    # also cover capitals of scripts that have no variant of their own
    ctxs = sorted({k for p in plan for k in p["glyphs"] if k is not None},
                  key=lambda c: (not c[2], c[0] == "latn", c))
    letters = an.letters()
    latin_glyphs = {n for cp, n in letters if script_of(cp) == "latn"}
    tall_rules, rules, group_rules = [], [], []
    for ctx in ctxs:
        src = [p["glyphs"][None][0] for p in plan if ctx in p["glyphs"]]
        dst = [p["glyphs"][ctx][0] for p in plan if ctx in p["glyphs"]]
        lname = "combs_" + "_".join(x for x in ctx if x)
        variant_lookups.append("lookup %s {\n    sub %s by %s;\n} %s;" % (lname, fea_glyphs(src), fea_glyphs(dst), lname))
        bases = [n for cp, n in letters
                 if case_of(cp) == ctx[1]
                 and (ctx[0] == "latn" or n not in latin_glyphs)
                 and (ctx[0] == "latn" or script_of(cp) == ctx[0])
                 and (not ctx[2] or chr(cp) in GROUP_BASES[ctx[2]])]
        if bases:
            b = fea_glyphs(sorted(set(bases)))
            target = group_rules if ctx[2] else rules
            target.append("    sub %s %s' lookup %s;" % (b, fea_glyphs(src), lname))
            target.append("    sub %s %s %s' lookup %s;" % (b, fea_glyphs(all_marks), fea_glyphs(src), lname))
        # b d h k l: top marks only, in the capital form
        if ctx[1] == "upper" and not ctx[2]:
            src_top = [p["glyphs"][None][0] for p in plan if ctx in p["glyphs"] and p["zone"] == "top"]
            tall = [n for cp, n in letters if an.tall_lower(n, cp) and case_of(cp) == "lower"
                    and (ctx[0] == "latn" or n not in latin_glyphs)
                    and (ctx[0] == "latn" or script_of(cp) == ctx[0])]
            if src_top and tall:
                tb = fea_glyphs(sorted(set(tall)))
                tall_rules.append("    sub %s %s' lookup %s;" % (tb, fea_glyphs(src_top), lname))
    # groups first (ď: vertical caron), then b d h k l (capital form), then the rest
    gsub.extend(group_rules + tall_rules + rules)
    if gsub:
        lines.extend(variant_lookups)
        lines.append("feature ccmp {\n    lookup combs_ccmp {\n" + "\n".join(gsub) + "\n    } combs_ccmp;\n} ccmp;")
    # GPOS mark
    by_base = defaultdict(list)
    for (mcp, base), ((x, y), _) in sorted(anchors.items()):
        by_base[base].append((mcp, x, y))
    mk = []
    for base in sorted(by_base):
        parts = " ".join("<anchor %d %d> mark @M_%04X" % (x, y, mcp) for mcp, x, y in by_base[base])
        mk.append("    pos base \\%s %s;" % (base, parts))
    lines.append("feature mark {\n    lookup combs_mark {\n" + "\n".join(mk) + "\n    } combs_mark;\n} mark;")
    if mkmk:
        mm = []
        for g in sorted(mkmk):
            parts = " ".join("<anchor %d %d> mark @M_%04X" % (x, y, mcp) for mcp, x, y in mkmk[g])
            mm.append("    pos mark \\%s %s;" % (g, parts))
        lines.append("feature mkmk {\n    lookup combs_mkmk {\n" + "\n".join(mm) + "\n    } combs_mkmk;\n} mkmk;")
    return "\n".join(lines) + "\n"


def walk_lookup_indices(obj, off, seen):
    if id(obj) in seen:
        return
    seen.add(id(obj))
    if isinstance(obj, list):
        for v in obj:
            walk_lookup_indices(v, off, seen)
        return
    if not hasattr(obj, "__dict__"):
        return
    for k, v in list(vars(obj).items()):
        if k == "LookupListIndex" and isinstance(v, int):
            setattr(obj, k, v + off)
        elif isinstance(v, (list, ot.BaseTable)) or hasattr(v, "__dict__"):
            walk_lookup_indices(v, off, seen)


def merge_layout(font, tmp, tag, log):
    src = tmp[tag].table if tag in tmp else None
    if src is None or not src.LookupList or not src.LookupList.Lookup:
        return
    if tag not in font:
        font[tag] = tmp[tag]
        log.append(L("%s: создана таблица (%d lookup)") % (tag, len(src.LookupList.Lookup)))
        return
    dst = font[tag].table
    if dst.LookupList is None:
        dst.LookupList = ot.LookupList()
        dst.LookupList.Lookup = []
    if dst.FeatureList is None:
        dst.FeatureList = ot.FeatureList()
        dst.FeatureList.FeatureRecord = []
    off = len(dst.LookupList.Lookup)
    for lk in src.LookupList.Lookup:
        walk_lookup_indices(lk, off, set())
        dst.LookupList.Lookup.append(lk)
    dst.LookupList.LookupCount = len(dst.LookupList.Lookup)
    # our features: tag -> lookup indices (already offset)
    ours = defaultdict(list)
    for fr in src.FeatureList.FeatureRecord:
        for li in fr.Feature.LookupListIndex:
            v = li + off
            if v not in ours[fr.FeatureTag]:
                ours[fr.FeatureTag].append(v)
    extended = set()
    new_feature_for_tag = {}
    added_to = []

    def langsyses():
        if dst.ScriptList is None:
            return
        for sr in dst.ScriptList.ScriptRecord:
            if sr.Script.DefaultLangSys is not None:
                yield sr.ScriptTag, "dflt", sr.Script.DefaultLangSys
            for lr in sr.Script.LangSysRecord:
                yield sr.ScriptTag, lr.LangSysTag, lr.LangSys

    if not list(langsyses()):
        base = len(dst.FeatureList.FeatureRecord)
        for fr in src.FeatureList.FeatureRecord:
            fr.Feature.LookupListIndex = [i + off for i in fr.Feature.LookupListIndex]
            dst.FeatureList.FeatureRecord.append(fr)
        dst.ScriptList = src.ScriptList
        for sr in dst.ScriptList.ScriptRecord:
            for ls in [sr.Script.DefaultLangSys] + [lr.LangSys for lr in sr.Script.LangSysRecord]:
                if ls is not None:
                    ls.FeatureIndex = [i + base for i in ls.FeatureIndex]
                    added_to.append(sr.ScriptTag)
    for stag, ltag, ls in langsyses():
        if stag in added_to:
            continue
        for ftag, idxs in ours.items():
            existing = [fi for fi in ls.FeatureIndex if dst.FeatureList.FeatureRecord[fi].FeatureTag == ftag]
            if existing:
                for fi in existing:
                    if fi in extended:
                        continue
                    feat = dst.FeatureList.FeatureRecord[fi].Feature
                    for v in idxs:
                        if v not in feat.LookupListIndex:
                            feat.LookupListIndex.append(v)
                    feat.LookupCount = len(feat.LookupListIndex)
                    extended.add(fi)
            else:
                if ftag not in new_feature_for_tag:
                    fr = ot.FeatureRecord()
                    fr.FeatureTag = ftag
                    fr.Feature = ot.Feature()
                    fr.Feature.FeatureParams = None
                    fr.Feature.LookupListIndex = list(idxs)
                    fr.Feature.LookupCount = len(idxs)
                    dst.FeatureList.FeatureRecord.append(fr)
                    new_feature_for_tag[ftag] = len(dst.FeatureList.FeatureRecord) - 1
                ls.FeatureIndex.append(new_feature_for_tag[ftag])
                ls.FeatureCount = len(ls.FeatureIndex)
            added_to.append("%s/%s" % (stag, ltag.strip()))
    # keep FeatureRecords sorted by tag (OpenType requires it); remap indices
    recs = dst.FeatureList.FeatureRecord
    order = sorted(range(len(recs)), key=lambda i: (recs[i].FeatureTag, i))
    remap = {old: new for new, old in enumerate(order)}
    dst.FeatureList.FeatureRecord = [recs[i] for i in order]
    dst.FeatureList.FeatureCount = len(recs)
    for _, _, ls in langsyses():
        ls.FeatureIndex = sorted(remap[i] for i in ls.FeatureIndex)
        if getattr(ls, "ReqFeatureIndex", 0xFFFF) != 0xFFFF:
            ls.ReqFeatureIndex = remap[ls.ReqFeatureIndex]
    log.append(L("%s: +%d lookup, фичи %s во всех языковых системах (%d)") % (
        tag, len(src.LookupList.Lookup), ", ".join(sorted(ours)), len(set(added_to))))


# tables this tool writes; head/hhea/maxp/loca are recalculated on save
TOUCHED = ["head", "hhea", "maxp", "OS/2", "hmtx", "loca", "glyf", "CFF ", "gvar", "HVAR", "cmap", "post", "GDEF", "GSUB", "GPOS",
           "vhea", "vmtx"]
DROPPED = ["DSIG", "hdmx", "LTSH"]
# per-glyph tables that would need an entry for every new glyph; refused rather than half-updated
DEPENDS_ON_GLYPH_COUNT = ["sbix", "kerx", "morx", "ankr", "Zapf"]
# hinting sources of Microsoft VTT: not used for rendering, so kept as they are, with a warning
VTT_SOURCES = ["TSI0", "TSI1", "TSI2", "TSI3", "TSI5", "TSIV", "TSIB", "TSIC", "TSID", "TSIJ", "TSIP", "TSIS"]


def build(data, selected, kern_ignore_marks=False, an=None, choices=None, bump_version=False, tall="center",
          adjust=None):
    """data: TTF bytes; selected: list of mark codepoints; an: the Analysis of the same bytes, if one
    was made already. Returns (bytes, log dict)."""
    data, flavor = unwrap(data)
    if an is None:
        _, an = analyze_bytes(data, tall)  # analysis reads from its own copy
    if tall not in TALL_MODES:
        raise ValueError("tall: %s" % " / ".join(TALL_MODES))
    an.tall = tall
    an.adjust = norm_adjust(adjust)
    for cp, sid in (choices or {}).items():
        cp = int(cp)
        if cp in an.items and sid != "auto" and not an.choose(cp, sid):
            raise ValueError(L("Для U+%04X нет источника %s") % (cp, sid))
    # The font that gets written is opened separately and only the tables we change are decompiled;
    # every other table is copied byte for byte (fontTools writes undecompiled tables raw).
    font = TTFont(io.BytesIO(data), recalcBBoxes=False)
    blockers = [t for t in DEPENDS_ON_GLYPH_COUNT if t in font]
    if blockers:
        raise ValueError(L("В шрифте есть таблицы, которые перечисляют каждый знак и не дописываются: %s. "
                         "Такие шрифты пока не поддерживаются.") % ", ".join(blockers))
    for t in TOUCHED:
        if t in font:
            font[t]  # decompile before the glyph order changes
    head_flags = font["head"].flags
    if bump_version:
        font["name"]
    vtt = [t for t in VTT_SOURCES if t in font]
    selected = [cp for cp in selected if cp in an.items and an.items[cp]["status"] in SELECTABLE]
    if not selected:
        raise ValueError(L("Ничего не выбрано."))
    log = []
    is_cff = "CFF " in font
    glyf = font["glyf"] if not is_cff else None
    if is_cff:
        font["CFF "].cff.topDictIndex[0].CharStrings  # decompile before the glyph order changes
    hmtx = font["hmtx"]
    base_order = list(font.getGlyphOrder())  # a copy: in a CFF font the glyph order is the charset itself
    existing = set(base_order)
    new_names = []
    anchors = an.anchors(selected)
    plan = []
    mark_shapes = {}  # glyph name -> (shape as placed, zone, mark cp)
    hinted = "fpgm" in font or "prep" in font or "cvt " in font
    hint_from = {}  # new mark -> hinted glyph whose instructions it got
    var_mark_src = {}  # variable font: new mark -> (glyph it is a composite of, dx, dy)
    for cp in selected:
        it = an.items[cp]
        zone = it["zone"]
        entry = {"cp": cp, "zone": zone, "glyphs": {}}
        variants = [(None, it["shape"])] + sorted(it.get("variants", {}).items())
        if it["status"] in ("attach", "extend"):
            gn = it["existing"]
            rx, ry = it["existing_ref"]
            entry["glyphs"][None] = (gn, (rx, ry))
            entry["attach"] = True
            mark_shapes[gn] = (an.contours(gn), zone, cp, None)
            variants = variants[1:]
            var_mark_src[gn] = (gn, 0, 0)
            if it["status"] == "extend":
                # the font already decides which form of this mark goes where: no ccmp variants
                entry["extend"] = True
                variants = []
            else:
                # forms the font swaps this mark for by itself (uniF401 over capitals in PT Sans):
                # its own GSUB runs before ours, so our variants would never show. The forms get
                # anchors of their own, each from its own drawing, and the Mark class in GDEF.
                forms = {}
                # a glyph with a code of its own is a character, not a form (Kudry swaps acutecomb
                # for the spacing grave in some context; making it a Mark would zero the width of `).
                # Private use codes are the exception: uniF401 is the capital acute in PT fonts.
                own = {n for c, n in an.cmap.items() if not 0xE000 <= c <= 0xF8FF}
                for f in sorted(an.mark_forms(gn) - {gn} - own):
                    fs = an.contours(f) if f in existing else None
                    if fs and f not in an.attached:
                        forms[f] = ref_point(fs, zone)
                        var_mark_src[f] = (f, 0, 0)
                if forms:
                    entry["forms"] = forms
                    variants = []
        for ctx, sh in variants:
            suffix = "" if ctx is None else suffix_of(ctx)
            gn = unique_name(existing, "uni%04X%s" % (cp, suffix))
            hs = an.hint_source(sh, cp) if hinted else None
            if hs:
                # same outline in the same place as the hinted glyph: its instructions work unchanged
                x, y = hs[1], hs[2]
            else:
                x, y = mark_glyph_layout(an, sh, zone)
            vsrc = it.get("var_src", {}).get(ctx) if getattr(an, "variable", False) else None
            if vsrc:
                from fontTools.ttLib.tables._g_l_y_f import GlyphComponent
                src, x, y = vsrc  # the composite keeps the source glyph where it is drawn
                placed = shift(sh, x, y)
                g = Glyph()
                g.numberOfContours = -1
                c = GlyphComponent()
                c.glyphName, c.x, c.y, c.flags = src, 0, 0, 0x0002 | 0x0004
                g.components = [c]
                b = bbox(placed)
                g.xMin, g.yMin, g.xMax, g.yMax = b
                glyf.glyphs[gn] = g
                hmtx.metrics[gn] = (0, b[0])
                font["gvar"].variations[gn] = []
                new_names.append(gn)
                entry["glyphs"][ctx] = (gn, (x, y))
                mark_shapes[gn] = (placed, zone, cp, ctx)
                var_mark_src[gn] = (src, 0, 0)
                continue
            placed = shift(sh, x, y)
            if is_cff:
                add_cff_glyph(font, gn, placed)
                b = bbox(placed)
                hmtx.metrics[gn] = (0, b[0] if b else 0)
                new_names.append(gn)
                entry["glyphs"][ctx] = (gn, (x, y))
                mark_shapes[gn] = (placed, zone, cp, ctx)
                continue
            g = make_glyph(placed, glyf)
            if hs:
                g.program = ttProgram.Program()
                # read from the analysis' own copy: touching the glyph in the output font would make
                # fontTools recompile it and the old glyph would no longer be byte for byte the same
                g.program.fromBytecode(an.font["glyf"][hs[0]].program.getBytecode())
                hint_from[gn] = hs[0]
            glyf.glyphs[gn] = g
            hmtx.metrics[gn] = (0, g.xMin if g.numberOfContours else 0)
            new_names.append(gn)
            entry["glyphs"][ctx] = (gn, (x, y))
            mark_shapes[gn] = (placed, zone, cp, ctx)
        plan.append(entry)
    if hinted:
        made = [n for n in new_names]
        if hint_from:
            log.append(L("хинты перенесены на %d из %d новых меток: %s — те же контуры и положение, что у знака шрифта, "
                       "программа скопирована как есть") % (len(hint_from), len(made),
                                                           ", ".join("%s ← %s" % kv for kv in sorted(hint_from.items()))))
        rest = [n for n in made if n not in hint_from and n not in var_mark_src]
        if var_mark_src:
            log.append(L("хинты: составные метки вариативного шрифта используют хинты знаков, на которые ссылаются"))
        if rest:
            log.append(L("без хинтов: %s — в шрифте нет хинтованного знака с точно такими контурами "
                       "(форма изменена, собрана из частей или вынута из составного знака)") % ", ".join(rest))
    attached_now = [e["glyphs"][None][0] for e in plan if e.get("attach") and not e.get("extend")]
    extended_now = [e["glyphs"][None][0] for e in plan if e.get("extend")]
    if extended_now:
        log.append(L("докреплены к остальным буквам метки, которые крепились не ко всем: %s "
                   "(старые крепления, рисунок и ширина не менялись)") % ", ".join(extended_now))
    if attached_now:
        log.append(L("якоря и позиционирование для меток, которые уже были, но ни к чему не крепились: %s "
                   "(рисунок и ширина не менялись)") % ", ".join(attached_now))
    forms_now = [f for e in plan for f in sorted(e.get("forms", {}))]
    if forms_now:
        log.append(L("свои формы этих меток, которые шрифт подставляет сам, тоже получили якоря и класс Mark: %s "
                   "(свои ccmp-варианты не добавлялись)") % ", ".join(forms_now))
    # dotless i/j made from i/j, when the font has none and a top mark is added
    synth_added = []
    if any(e["zone"] == "top" for e in plan):
        for name, src in an.synthetic.items():
            if is_cff:
                add_cff_glyph(font, name, an.contours(name))
                b = bbox(an.contours(name))
                hmtx.metrics[name] = (hmtx[src][0], b[0] if b else 0)
                new_names.append(name)
                synth_added.append(name)
                log.append(L("добавлен %s без юникода — контуры %s без точки, для ccmp (%s + верхняя метка)") % (
                    name, src, src))
                continue
            g = make_glyph(an.contours(name), glyf)
            glyf.glyphs[name] = g
            hmtx.metrics[name] = (hmtx[src][0], g.xMin)
            new_names.append(name)
            synth_added.append(name)
            log.append(L("добавлен %s без юникода — контуры %s без точки, для ccmp (%s + верхняя метка)") % (
                name, src, src))
    order = base_order + new_names
    font.setGlyphOrder(order)
    if glyf is not None:
        glyf.glyphOrder = order
    if "vmtx" in font:
        vh = font["vhea"].advanceHeightMax if "vhea" in font else an.upm
        for gn in new_names:
            font["vmtx"].metrics[gn] = (vh, 0)
    log.append(L("glyf/hmtx: +%d знаков в конце списка (ширина 0): %s") % (len(new_names), ", ".join(new_names)))
    # cmap
    n_sub = 0
    for t in font["cmap"].tables:
        if t.isUnicode() and t.format in (4, 12):
            for e in plan:
                if not e.get("attach"):
                    t.cmap[e["cp"]] = e["glyphs"][None][0]
            n_sub += 1
    log.append(L("cmap: +%d юникодов в %d подтаблицах") % (sum(1 for e in plan if not e.get("attach")), n_sub))
    # mark-to-mark
    mkmk = defaultdict(list)
    top_new = [(gn, v) for gn, v in mark_shapes.items() if v[1] in ("top", "bottom")]
    measured = mkmk_measured(an, plan)
    lower_gap = statistics.median(an.allgap.get(("top", "lower")) or [round(an.xh * 0.12)])
    top_new = [(gn, v) for gn, v in top_new if gn not in an.mkmk_glyphs]
    for gn, (sh, zone, cp, ctx) in top_new:
        b = bbox(sh)
        for e in plan:
            if e["zone"] != zone or any(g in an.mkmk_glyphs for g, _ in e["glyphs"].values()):
                continue
            key = (gn, e["cp"])
            if key in measured:
                mkmk[gn].append((e["cp"],) + measured[key])
                continue
            gap = max(10, round(lower_gap * 0.6))
            cx = (b[0] + b[2]) // 2
            y = b[3] + gap if zone == "top" else b[1] - gap
            mkmk[gn].append((e["cp"], cx, y))
    # GDEF
    gdef_log = update_gdef(font, an, [g for e in plan for g in plan_marks(e)], synth_added)
    log.append(gdef_log)
    # features via feaLib on a scratch font with the same glyph order, then merged
    from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
    lss = langsystems(font, an)
    fea = build_fea(an, plan, anchors, mkmk, lss)
    # A font that kerns only through the old `kern` table and gets a GPOS from us: Windows
    # (DirectWrite) reads `kern` only when there is no GPOS, so the same pairs are copied into a GPOS
    # `kern` feature. The old table stays for programs that read only it (Word on older systems).
    kern_pairs = legacy_kern_pairs(an.font)
    if kern_pairs:
        rows = "\n".join("        pos \\%s \\%s %d;" % (l, r, v) for (l, r), v in sorted(kern_pairs.items()))
        fea += "feature kern {\n    lookup combs_kern {\n%s\n    } combs_kern;\n} kern;\n" % rows
        log.append(L("kern: в шрифте кернинг только в старой таблице kern — %d пар скопированы в GPOS (фича kern), "
                   "чтобы Windows не потерял кернинг; таблица kern оставлена как была") % len(kern_pairs))
    # Feature syntax cannot spell every glyph name (fontTools calls a duplicate "Ohm#1", and # starts
    # a comment). The tables are compiled on a scratch font with safe aliases; compiled tables hold
    # glyph ids, so decompiling them against the real font brings the real names back.
    import re
    ok_name = re.compile(r"^[A-Za-z_.][A-Za-z0-9_.\-]{0,62}$")
    alias = {}
    for i, n in enumerate(order):
        alias[n] = n if ok_name.match(n) else "cmbs_g%05d" % i
    fea = re.sub(r"\\([^\s\[\];'<>]+)", lambda m: "\\" + alias.get(m.group(1), m.group(1)), fea)
    tmp = TTFont()
    tmp.setGlyphOrder([alias[n] for n in order])
    try:
        addOpenTypeFeaturesFromString(tmp, fea, tables=["GSUB", "GPOS"])
    except Exception as e:  # show the offending line: generated code, so it is our bug
        import re
        m = re.search(r":(\d+):\d+:", str(e))
        line = fea.split("\n")[int(m.group(1)) - 1] if m else ""
        raise ValueError(L("Ошибка в сгенерированных фичах: %s\n%s") % (e, line[:300]))
    for tag in ("GSUB", "GPOS"):
        if tag in tmp:
            blob = tmp[tag].compile(tmp)
            t = newTable(tag)
            t.decompile(blob, font)
            tmp[tag] = t
    merge_layout(font, tmp, "GSUB", log)
    n_before = len(font["GPOS"].table.LookupList.Lookup) if "GPOS" in font and font["GPOS"].table.LookupList else 0
    merge_layout(font, tmp, "GPOS", log)
    if getattr(an, "variable", False):
        masters = master_analyses(data, an.font, an.tall, adjust, choices)
        nv, nm = vary_anchors(font, font["GPOS"].table.LookupList.Lookup[n_before:], plan, anchors, masters, selected,
                              var_mark_src)
        hvar_extend(font, new_names)
        log.append(L("вариативный шрифт, мастеров: %d; новые метки — составные знаки из %s, поэтому меняются по мастерам "
                   "вместе с ними; якоря посчитаны в каждом мастере, %d координат меняются (дельты в GDEF); "
                   "метка над меткой — по основному мастеру") % (
                       nm, ", ".join(sorted({v[0] for k, v in var_mark_src.items() if k != v[0]})) or "—", nv))
    if kern_ignore_marks:
        log.append(kern_flags(font))
    # OS/2 unicode ranges: only add bits
    if "OS/2" in font:
        os2 = font["OS/2"]
        before = os2.getUnicodeRanges()
        # only the bit for what was added (6 = Combining Diacritical Marks); the font's own
        # choice for every other range stays as it was
        bits = before | {6}
        os2.setUnicodeRanges(bits)
        if bits != before:
            log.append(L("OS/2: добавлены биты диапазонов юникода %s") % sorted(bits - before))
    dropped = []
    for t in ("DSIG", "hdmx", "LTSH"):
        if t in font:
            del font[t]
            dropped.append(t)
    if vtt:
        log.append(L("оставлены как были: %s — исходники хинтинга VTT; при отрисовке не используются, "
                   "но новых знаков в них нет: если открывать шрифт в VTT, их надо пересобрать") % ", ".join(vtt))
    why = {"DSIG": L("DSIG — цифровая подпись, после любой правки недействительна"),
           "hdmx": L("hdmx — посимвольные ширины для растра, без записей для новых знаков; необязательная"),
           "LTSH": L("LTSH — посимвольная таблица растра, без записей для новых знаков; необязательная")}
    for t in dropped:
        log.append(L("удалена ") + why[t])
    if an.adjust:
        log.append(L("ручные сдвиги: правил %d, сдвинуто положений %d (только посчитанные; снятые с готовых букв не трогаются)")
                   % (len(an.adjust), len(an.adjusted)))
    if bump_version:
        log.append(bump_font_version(font))
    extend_metrics(font, new_names)
    buf = io.BytesIO()
    font.save(buf)
    out = buf.getvalue()
    # fontTools may flip head.flags when glyf changes: put it back
    chk = TTFont(io.BytesIO(out))
    if chk["head"].flags != head_flags:
        chk["head"].flags = head_flags
        buf = io.BytesIO()
        chk.save(buf)
        out = buf.getvalue()
    verify = verify_output(data, out, plan, ["name"] if bump_version else [])
    if hint_from:
        gg = TTFont(io.BytesIO(out))["glyf"]
        okh = all(gg[n].program.getBytecode() == gg[src].program.getBytecode() for n, src in hint_from.items())
        verify["checks"].append({"ok": okh, "text": L("хинты новых меток совпадают с хинтами исходных знаков (%d)") % len(hint_from)})
        verify["ok"] = verify["ok"] and okh
    if flavor:
        out = wrap(out, flavor)
        back, _ = unwrap(out)
        same = TTFont(io.BytesIO(back))["maxp"].numGlyphs == TTFont(io.BytesIO(data))["maxp"].numGlyphs + len(new_names)
        verify["checks"].append({"ok": same, "text": L("упакован обратно в %s и читается (%d КБ)") % (flavor.upper(), len(out) // 1024)})
        verify["ok"] = verify["ok"] and same
        log.append(L("формат: %s на входе — %s на выходе; сверка выше — на распакованном шрифте") % (flavor.upper(), flavor.upper()))
    return out, {"log": log, "fea": fea, "verify": verify, "new_glyphs": new_names, "hint_from": hint_from,
                 "estimated": dict(an.estimated),
                 "exact": sum(1 for _, ex in anchors.values() if ex), "samples": live_samples(an, [e["cp"] for e in plan]),
                 "conflicts": {"%04X" % k: "".join(v) for k, v in an.conflicts.items() if v}}


def live_samples(an, marks):
    """Letter + mark pairs the font has no precomposed letter for: the only ones a browser cannot
    quietly swap for a ready-made glyph, so they show the marks themselves at work."""
    out = []
    lower = [c for c in "abcdefghklmnoprstuvwxyz" if ord(c) in an.cmap]
    upper = [c for c in "ABDEHKMNOPRSTUVWXZ" if ord(c) in an.cmap]
    cyr = [c for c in "аеиоуАЕИОУ" if ord(c) in an.cmap]
    for m in marks:
        row = []
        for pool in (lower, upper, cyr):
            k = 0
            for b in pool:
                seq = b + chr(m)
                nfc = unicodedata.normalize("NFC", seq)
                if len(nfc) == 1 and ord(nfc) in an.cmap:
                    continue
                row.append(seq)
                k += 1
                if k == 3:
                    break
        out.append({"cp": "%04X" % m, "text": " ".join(row)})
    return out


def extend_metrics(font, new_names):
    """maxp, head and hhea summarise every glyph. The old glyphs are unchanged, so their summary is
    still right: it is only widened by the new marks. fontTools would otherwise expand every glyph to
    recompute it (20 s on a CJK font) and could rewrite values the font maker set on purpose."""
    maxp, head, hhea, hmtx = font["maxp"], font["head"], font["hhea"], font["hmtx"]
    if "glyf" not in font:
        from fontTools.pens.boundsPen import BoundsPen
        gs = font.getGlyphSet()
        for n in new_names:
            pen = BoundsPen(gs)
            gs[n].draw(pen)
            if not pen.bounds:
                continue
            x0, y0, x1, y1 = (int(round(v)) for v in pen.bounds)
            head.xMin, head.yMin = min(head.xMin, x0), min(head.yMin, y0)
            head.xMax, head.yMax = max(head.xMax, x1), max(head.yMax, y1)
            adv, lsb = hmtx[n]
            hhea.minLeftSideBearing = min(hhea.minLeftSideBearing, lsb)
            hhea.minRightSideBearing = min(hhea.minRightSideBearing, adv - x1)
            hhea.xMaxExtent = max(hhea.xMaxExtent, lsb + (x1 - x0))
        return
    glyf = font["glyf"]
    for n in new_names:
        g = glyf[n]
        if not g.numberOfContours:
            continue
        if g.isComposite():
            head.xMin, head.yMin = min(head.xMin, g.xMin), min(head.yMin, g.yMin)
            head.xMax, head.yMax = max(head.xMax, g.xMax), max(head.yMax, g.yMax)
            if hasattr(maxp, "maxComponentElements"):
                maxp.maxComponentElements = max(maxp.maxComponentElements, len(g.components))
                maxp.maxComponentDepth = max(maxp.maxComponentDepth, 1)
            adv, lsb = hmtx[n]
            hhea.minLeftSideBearing = min(hhea.minLeftSideBearing, lsb)
            hhea.minRightSideBearing = min(hhea.minRightSideBearing, adv - g.xMax)
            hhea.xMaxExtent = max(hhea.xMaxExtent, lsb + (g.xMax - g.xMin))
            continue
        g.recalcBounds(glyf)
        pts = len(g.coordinates)
        if hasattr(maxp, "maxPoints"):
            maxp.maxPoints = max(maxp.maxPoints, pts)
            maxp.maxContours = max(maxp.maxContours, g.numberOfContours)
            if hasattr(g, "program"):
                maxp.maxSizeOfInstructions = max(maxp.maxSizeOfInstructions, len(g.program.getBytecode()))
        head.xMin = min(head.xMin, g.xMin)
        head.yMin = min(head.yMin, g.yMin)
        head.xMax = max(head.xMax, g.xMax)
        head.yMax = max(head.yMax, g.yMax)
        adv, lsb = hmtx[n]
        hhea.minLeftSideBearing = min(hhea.minLeftSideBearing, lsb)
        hhea.minRightSideBearing = min(hhea.minRightSideBearing, adv - g.xMax)
        hhea.xMaxExtent = max(hhea.xMaxExtent, lsb + (g.xMax - g.xMin))


def raw_glyphs(font):
    """Bytes of every glyph as stored, by glyph index, straight from loca/glyf (no decompiling)."""
    import struct
    raw = font.reader["glyf"]
    loca = font.reader["loca"]
    n = font["maxp"].numGlyphs
    if font["head"].indexToLocFormat == 0:
        offs = [2 * v for v in struct.unpack(">%dH" % (n + 1), loca[:2 * (n + 1)])]
    else:
        offs = list(struct.unpack(">%dI" % (n + 1), loca[:4 * (n + 1)]))
    return [raw[offs[i]:offs[i + 1]] for i in range(n)]


def same_glyph_bytes(x, y):
    """Equal up to the zero padding that aligns glyphs to 2 or 4 bytes."""
    if len(x) > len(y):
        x, y = y, x
    return y[:len(x)] == x and not y[len(x):].strip(b"\0")


def stack_pairs(an):
    """(lower mark cp, upper mark cp) pairs the font already stacks in a precomposed letter."""
    out = set()
    for pname, inner_name, upper_cp, upper_ref in an.stack_samples:
        for lower_cp, (lref, zone, _) in (an.mark_ref_in.get(inner_name) or {}).items():
            if MARKS.get(upper_cp, (None, None))[1] == zone:
                out.add((lower_cp, upper_cp))
    return out


def mkmk_measured(an, plan):
    """Stacks the font already has (ấ = â + ́): where the upper mark sits relative to the lower one."""
    out = {}
    glyph_of = {}
    for e in plan:
        for ctx, (gn, (x, y)) in e["glyphs"].items():
            glyph_of[(e["cp"], ctx)] = (gn, (x, y))
    vals = defaultdict(list)
    for pname, inner_name, upper_cp, upper_ref in an.stack_samples:
        inner = an.mark_ref_in.get(inner_name)
        if not inner:
            continue
        inner_cp = an.rev.get(inner_name)
        if inner_cp is None:
            continue
        dec = unicodedata.decomposition(chr(inner_cp)).split()
        base_cp = int(dec[0], 16)
        for lower_cp, (lref, zone, _) in inner.items():
            if MARKS[upper_cp][1] != zone:
                continue
            g = None
            for c in ctx_fallbacks(ctx_of(base_cp, lower_cp)):
                g = g or glyph_of.get((lower_cp, c))
            g = g or glyph_of.get((lower_cp, None))
            if not g:
                continue
            gn, (mx, my) = g
            # lower mark's ref sits at its glyph anchor (mx, my); offset from it to the upper ref
            vals[(gn, upper_cp)].append((mx + upper_ref[0] - lref[0], my + upper_ref[1] - lref[1]))
    for k, v in vals.items():
        out[k] = (int(statistics.median(a for a, _ in v)), int(statistics.median(b for _, b in v)))
    return out


def legacy_kern_pairs(font):
    """Pairs of the old `kern` table, only when GPOS has no kern feature of its own."""
    if "kern" not in font:
        return {}
    if "GPOS" in font:
        fl = font["GPOS"].table.FeatureList
        if fl and any(r.FeatureTag == "kern" for r in fl.FeatureRecord):
            return {}
    pairs = {}
    for st in font["kern"].kernTables:
        if getattr(st, "format", 0) != 0:
            continue
        cov = getattr(st, "coverage", 1)
        if not cov & 1 or cov & 0x4 or cov & 0x2:  # horizontal only, not cross-stream or minimum
            continue
        for k, v in st.kernTable.items():
            if v:
                pairs.setdefault(k, v)
    return pairs


def update_gdef(font, an, marks, bases=()):
    if "GDEF" not in font:
        gdef = newTable("GDEF")
        gdef.table = ot.GDEF()
        gdef.table.Version = 0x00010000
        cd = ot.GlyphClassDef()
        cd.classDefs = {}
        for cp, n in an.letters():
            cd.classDefs[n] = 1
        gdef.table.GlyphClassDef = cd
        for a in ("AttachList", "LigCaretList", "MarkAttachClassDef"):
            setattr(gdef.table, a, None)
        font["GDEF"] = gdef
        made = L("GDEF: создана; буквы — Base, новые метки — Mark")
    else:
        made = L("GDEF: новые метки добавлены в класс Mark")
        if font["GDEF"].table.GlyphClassDef is None:
            cd = ot.GlyphClassDef()
            cd.classDefs = {}
            font["GDEF"].table.GlyphClassDef = cd
    cd = font["GDEF"].table.GlyphClassDef.classDefs
    for m in marks:
        cd[m] = 3
    for b in bases:
        cd[b] = 1
    return made


def kern_flags(font):
    if "GPOS" not in font:
        return L("кернинг через метки: в шрифте нет GPOS-кернинга")
    t = font["GPOS"].table
    idx = set()
    for fr in t.FeatureList.FeatureRecord:
        if fr.FeatureTag == "kern":
            idx.update(fr.Feature.LookupListIndex)
    n = 0
    for i in sorted(idx):
        lk = t.LookupList.Lookup[i]
        typ = lk.LookupType if lk.LookupType != 9 else lk.SubTable[0].ExtensionLookupType
        if typ == 2 and not lk.LookupFlag & 0x8:
            lk.LookupFlag |= 0x8
            n += 1
    return L("кернинг через метки: флаг IgnoreMarks у %d lookup кернинга") % n


def bump_font_version(font):
    """+0.001 to head.fontRevision and the same number in name ID 5 ("Version 1.002; …"), and in
    name ID 3 when it repeats that number. Nothing else in the names changes."""
    head = font["head"]
    old = round(head.fontRevision, 3)
    new = round(old + 0.001, 3)
    head.fontRevision = new
    new_s = "%.3f" % new
    changed = []
    v5 = [r for r in font["name"].names if r.nameID == 5]
    old_nums = set()
    for r in v5:
        t = r.toUnicode()
        m = re.search(r"\d+\.\d+", t)
        if m:
            old_nums.add(m.group(0))
            r.string = t[:m.start()] + new_s + t[m.end():]
            changed.append(5)
        else:
            r.string = "Version " + new_s + ("; " + t if t else "")
            changed.append(5)
    for r in font["name"].names:
        if r.nameID == 3:
            t = r.toUnicode()
            for n in old_nums:
                if re.search(r"(?<![\d.])" + re.escape(n) + r"(?![\d])", t):
                    r.string = re.sub(r"(?<![\d.])" + re.escape(n) + r"(?![\d])", new_s, t, count=1)
                    changed.append(3)
                    break
    ids = sorted(set(changed))
    return L("версия: %.3f → %s (head.fontRevision%s)") % (old, new_s, "".join(", name ID %d" % i for i in ids))


def verify_output(orig, out, plan, also_touched=()):
    a = TTFont(io.BytesIO(orig))
    b = TTFont(io.BytesIO(out))
    res = {"ok": True, "checks": []}

    def check(cond, text):
        res["checks"].append({"ok": bool(cond), "text": text})
        if not cond:
            res["ok"] = False

    oa, ob = a.getGlyphOrder(), b.getGlyphOrder()
    check(ob[:len(oa)] == oa, L("старые знаки на своих местах (%d)") % len(oa))
    if "glyf" in a:
        ra, rb = raw_glyphs(a), raw_glyphs(b)
        changed = [oa[i] for i in range(len(oa)) if i >= len(rb) or not same_glyph_bytes(ra[i], rb[i])]
    else:
        ca_, cb_ = a["CFF "].cff.topDictIndex[0].CharStrings, b["CFF "].cff.topDictIndex[0].CharStrings
        changed = [n for n in oa if ca_[n].bytecode != cb_[n].bytecode]
    check(not changed, L("старые знаки не изменились — байт в байт, с хинтами (%d)%s") % (
        len(oa), (L(": отличаются ") + ", ".join(changed[:10])) if changed else ""))
    check(all(a["hmtx"][n] == b["hmtx"][n] for n in oa), L("ширины и поля старых знаков не изменились"))
    if "gvar" in a:
        va, vb = a["gvar"].variations, b["gvar"].variations
        moved = [n for n in oa if va.get(n, []) != vb.get(n, [])]
        check(not moved, L("вариации старых знаков (gvar) не изменились%s") % ((": " + ", ".join(moved[:10])) if moved else ""))
    ca, cb = a.getBestCmap(), b.getBestCmap()
    check(all(cb.get(k) == v for k, v in ca.items()), L("старые юникоды на месте"))
    check(all(e["cp"] in cb for e in plan), L("новые юникоды на месте (%d)") % len(plan))
    check(all(b["hmtx"][cb[e["cp"]]][0] == 0 for e in plan if not e.get("attach")), L("у новых меток ширина 0"))
    check(b["head"].flags == a["head"].flags, L("head.flags как в исходнике"))
    if "name" in also_touched:
        ra_, rb_ = round(a["head"].fontRevision, 3), round(b["head"].fontRevision, 3)
        check(round(rb_ - ra_, 3) == 0.001, L("версия шрифта: %.3f → %.3f") % (ra_, rb_))
    untouched = [t for t in a.reader.keys() if t not in TOUCHED and t not in DROPPED and t not in also_touched]
    differ = [t for t in untouched if t in b.reader.keys() and a.reader[t] != b.reader[t]]
    gone = [t for t in untouched if t not in b.reader.keys()]
    check(not differ and not gone, L("остальные таблицы скопированы байт в байт (%s)%s") % (
        ", ".join(t.strip() for t in sorted(untouched)),
        (L(": отличаются ") + ", ".join(differ + gone)) if differ or gone else ""))
    return res


# --------------------------------------------------------------------------------------------
# Entry points for the page and the terminal
# --------------------------------------------------------------------------------------------

def analyze_json(data, tall="center", adjust=None):
    _, an = analyze_bytes(data, tall, adjust)
    return json.dumps(report(an), ensure_ascii=False)


def build_json(data, selected, kern_ignore_marks=False, choices=None, bump_version=False, tall="center",
               adjust=None):
    out, info = build(data, selected, kern_ignore_marks, choices=choices, bump_version=bump_version, tall=tall,
                      adjust=adjust)
    return out, json.dumps(info, ensure_ascii=False)


# letter + mark written only decomposed, with no precomposed character in Unicode, but used in
# real writing: stress in Russian / Ukrainian / Belarusian dictionaries and learners' texts,
# Lithuanian accentuation, Serbian / Croatian tones on Cyrillic and Latin
_RU_VOWELS = "аеёиоуыэюяіїєАЕЁИОУЫЭЮЯІЇЄ"  # ё́ ё̀: stress on ё is written too
LANG_DECOMPOSED = set()
for _ch in _RU_VOWELS:
    LANG_DECOMPOSED |= {(ord(_ch), 0x0301), (ord(_ch), 0x0300)}
for _ch in "aąeęėiįyuųūlmnrAĄEĘĖIĮYUŲŪLMNR":
    LANG_DECOMPOSED |= {(ord(_ch), 0x0300), (ord(_ch), 0x0301), (ord(_ch), 0x0303)}
for _ch in "аеиоурАЕИОУРaeiourAEIOUR":
    LANG_DECOMPOSED |= {(ord(_ch), m) for m in (0x0300, 0x0301, 0x0304, 0x030F, 0x0311)}
LANG_DECOMPOSED |= {(ord("n"), 0x0304), (ord("N"), 0x0304), (ord("m"), 0x0304), (ord("M"), 0x0304)}


def in_languages(cp, mcp):
    """Does some orthography use this letter with this mark? Yes if Unicode has the letter
    precomposed (á, ǹ, ȁ were encoded for a language) or it is on the decomposed-only list."""
    nfc = unicodedata.normalize("NFC", chr(cp) + chr(mcp))
    return len(nfc) == 1 or (cp, mcp) in LANG_DECOMPOSED


def proof_json(data, selected, tall="center", adjust=None, choices=None, with_glyphs=True):
    """Every letter × every selected mark, for the proof sheet: where each mark lands and how
    the position was found (1 measured, 0 estimated, 2 estimated and shifted by hand)."""
    _, an = analyze_bytes(data, tall, adjust)
    for cp, sid in (choices or {}).items():
        if int(cp) in an.items and sid != "auto":
            an.choose(int(cp), sid)
    selected = [int(c) for c in selected if int(c) in an.items and an.items[int(c)]["status"] in SELECTABLE]
    A = an.anchors(selected)
    letters = [(cp, n) for cp, n in an.cmap.items()
               if script_of(cp) != "other" and unicodedata.category(chr(cp)).startswith("L") and an.contours(n)
               and (len(unicodedata.normalize("NFD", chr(cp))) == 1 or chr(cp) in "ёЁ")  # base letters, not Á or й; ё́ is Russian stress
               and cp not in (0xAA, 0xBA)]  # ª º are ordinal indicators, not bases
    seen = set()
    rows = []
    for cp, n in sorted(letters):
        if cp in seen:
            continue
        seen.add(cp)
        rows.append({"cp": cp, "ch": chr(cp), "name": n, "case": case_of(cp), "script": script_of(cp),
                     "tall": an.tall_lower(n, cp)})
    glyphs = {}
    marks = []
    for mcp in selected:
        it = an.items[mcp]
        zone = it["zone"]
        shapes = {"": svg_d(it["shape"])}
        for ctx, sh in it.get("variants", {}).items():
            shapes[suffix_of(ctx)] = svg_d(sh)
        at = {}
        for r in rows:
            cp, n = r["cp"], r["name"]
            g = n
            dk = DOTTED.get(cp)
            if zone == "top" and dk and an.dotless.get(dk):
                g = an.dotless[dk]
            a = A.get((mcp, g))
            if not a or (r["ch"] in "ёЁ" and mcp not in (0x0300, 0x0301)):
                continue
            (x, y), exact = a
            ctx = an.ctx_for(cp, g, mcp)
            vk = next((suffix_of(c) for c in ctx_fallbacks(ctx) if c in it.get("variants", {})), "")
            at[cp] = [g, x, y, 1 if exact else (2 if (mcp, g) in an.adjusted else 0), vk, 1 if in_languages(cp, mcp) else 0]
            glyphs.setdefault(g, None)
        marks.append({"cp": mcp, "hex": "%04X" % mcp, "char": "◌" + chr(mcp), "name": it["name"], "zone": zone,
                      "shapes": shapes, "at": at})
    adj = [dict(r, mark="*" if r["mark"] == "*" else "%04X" % r["mark"]) for r in an.adjust]
    out = {"letters": rows, "marks": marks, "groups": {k: L(v) for k, v in GROUPS.items()}, "adjust": adj,
           "asc": an.font["hhea"].ascent, "desc": an.font["hhea"].descent, "upm": an.upm}
    if with_glyphs:
        out["glyphs"] = {g: {"d": svg_d(an.contours(g)), "adv": an.advance(g)} for g in glyphs}
    return json.dumps(out, ensure_ascii=False)


RU_VOWELS = "аеёиоуыэюяАЕЁИОУЫЭЮЯ"  # the Russian inventory, in this order; not the mixed list above


def ru_stress(an):
    """Russian stress, as ParaType encodes it: U+0301 after each of the 20 vowels. Per vowel: how the
    font sets it now (from its tables, no shaper) and what a build with U+0301 would do, with the
    gap between mark and letter. None for a font without Cyrillic vowels.

    now:  attached (GPOS puts this mark on this letter) / unattached (the mark is there but nothing
          positions it on this letter: it stays where it is drawn) / no_mark / no_base
    plan: keep / add (new mark) / attach (anchors for the mark the font has) / none (nothing to make
          it from) / not_planned (the font attaches U+0301 elsewhere and the tool leaves it)"""
    if not any(ord(c) in an.cmap for c in RU_VOWELS):
        return None
    mcp = 0x0301
    it = an.items[mcp]
    st = it["status"]
    gm = an.cmap.get(mcp)
    cov = an.covered_any(gm) if gm else set()
    A = an.anchors([mcp]) if st in SELECTABLE else {}
    rows = []
    for ch in RU_VOWELS:
        cp = ord(ch)
        n = an.cmap.get(cp)
        r = {"ch": ch, "hex": "%04X" % cp, "case": case_of(cp)}
        rows.append(r)
        if not n:
            r["now"], r["plan"] = "no_base", "none"
            continue
        r["glyph"] = n
        r["now"] = "no_mark" if not gm else ("attached" if n in cov else "unattached")
        if r["now"] == "attached":
            r["plan"] = "keep"
        elif st in ("as_is", "modified"):
            r["plan"] = "add"
        elif st in ("attach", "extend"):
            r["plan"] = "attach"
        elif st == "present":
            r["plan"] = "not_planned"
        else:
            r["plan"] = "none"
        a = A.get((mcp, n))
        bb = bbox(an.contours(n))
        r["base"] = {"d": svg_d(an.contours(n)), "adv": an.advance(n)}
        if a and r["plan"] in ("add", "attach"):
            (x, y), exact = a
            sh = shape_for_ctx(it, an.ctx_for(cp, n, mcp))
            mb = bbox(sh)
            r["mark"] = {"d": svg_d(sh), "x": x, "y": y, "exact": bool(exact),
                         "adjusted": (mcp, n) in an.adjusted}
            if bb and mb:
                r["gap"] = mb[1] + y - bb[3]
    # a gap well below the others of the same case (ё: above the dots) is worth a look
    for case in ("lower", "upper"):
        gaps = [r["gap"] for r in rows if r["case"] == case and "gap" in r and r["ch"] not in "ёЁ"]
        if gaps:
            med = statistics.median(gaps)
            for r in rows:
                if r["case"] == case and "gap" in r:
                    r["tight"] = r["gap"] <= 0 or r["gap"] < med * 0.5
    g308 = an.cmap.get(0x0308)
    decomposed = {
        # е + ◌̈ + ◌́: HarfBuzz composes е + ◌̈ into ё when the font has ё; CoreText (macOS 26) takes
        # the whole cluster from another font when U+0308 is missing (checked on PT Sans), and composes
        # it like HarfBuzz once U+0308 is there
        "has_0308": bool(g308), "status_0308": an.items[0x0308]["status"],
        "has_yo": ord("ё") in an.cmap and ord("Ё") in an.cmap,
    }
    return {"mark": {"status": st, "glyph": gm, "advance": an.advance(gm) if gm else None,
                     "source": it["source"]},
            "grave": {"status": an.items[0x0300]["status"], "has": 0x0300 in an.cmap},
            "rows": rows, "decomposed": decomposed}


def preset_marks(items, preset):
    """Mark codepoints a preset selects in this font: only what is copied as is, except "all"."""
    p = next((p for p in PRESETS if p["id"] == preset), None)
    if p is None:
        raise ValueError(L("Нет пресета %r; есть: %s") % (preset, ", ".join(x["id"] for x in PRESETS)))
    out = []
    for cp, it in sorted(items.items()):
        st = it["status"]
        if p["marks"] == "all":
            ok = st in SELECTABLE
        elif p["marks"] == "as_is":
            ok = st in AS_IS
        else:
            ok = cp in p["marks"] and st in AS_IS
        if ok:
            out.append(cp)
    return out
