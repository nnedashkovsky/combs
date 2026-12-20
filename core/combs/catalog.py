"""What the tool knows before it sees a font: the marks, presets, scripts and cases, the letters languages write with marks."""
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



VERSION = "0.8.2"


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
     "about": "Как у Паратайпа (PT Sans, PT Serif, PT Mono): только акут U+0301 после гласной. "
              "Проверка 20 гласных, гравис и диэрезис — по желанию.",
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


# starting shapes for marks the font has nothing for (Analysis.add_drafts): (source, how, label)
DRAFTS = {
    0x0309: [(0x003F, "question", "черновик: верх «?» без точки, по высоте акута"),
             ("ogonek", "ogonek", "черновик: огонэк, повёрнутый на 180°, по высоте акута")],
}


LATIN = [(0x0041, 0x024F), (0x0250, 0x02AF), (0x1D00, 0x1DBF), (0x1E00, 0x1EFF), (0x2C60, 0x2C7F),
         (0xA720, 0xA7FF), (0xAB30, 0xAB6F), (0xFB00, 0xFB06)]


# statuses a mark can be added with; "attach" = the mark glyph exists but nothing positions it,
# "extend" = it is positioned on some letters only (a client font: Turkish letters) and gets the rest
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
# marks joined to the letter by design (ç): their gap to the letter is not a gap of other marks
JOINED_MARKS = {0x0327}
# ways to find the x an estimated anchor hangs from, see Analysis.center_x; "advance" is the default
CENTER_METHODS = ("advance", "bbox", "band")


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
# Building
# --------------------------------------------------------------------------------------------


TALL_MODES = ("center", "stem")


# groups a manual shift can apply to; "cp:0062" is a single letter
GROUPS = {"all": "все буквы", "lower": "строчные", "upper": "прописные", "tall": "строчные с выносным",
          "latn": "латиница", "cyrl": "кириллица", "grek": "греческий"}


def ctx_fallbacks(ctx):
    s, c, g = ctx
    out = [ctx, ("latn", c, g), (s, c, ""), ("latn", c, "")]
    seen = []
    for x in out:
        if x not in seen:
            seen.append(x)
    return seen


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


RU_VOWELS = "аеёиоуыэюяАЕЁИОУЫЭЮЯ"  # the Russian inventory, in this order; not the mixed list above
