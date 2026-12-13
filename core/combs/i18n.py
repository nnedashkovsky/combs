"""Interface language: Russian strings in the code, English through EN; L() picks one."""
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
    "шире": "wider",
    "В UFO нет ни одного глифа: в папке %s нет contents.plist (файлов .glif: %d). Похоже, экспорт не закончился или папка скопирована не целиком — экспортируй UFO заново": "The UFO has no glyphs: there is no contents.plist in %s (.glif files: %d). The export probably did not finish or the folder was copied in part — export the UFO again",
    "уже": "narrower",
    "%s шрифта шириной %d, а %s — %d: под метками над %s поставлена бесточечная %s из контуров самой %s, той же ширины; %s шрифта не меняется": "the font's %s is %d wide and %s is %d: under marks over %s a dotless %s made of %s's own outlines is used, with its width; the font's %s stays as it is",
    "%s шрифта %s %s на %d ед., а точку у %s не отделить от основы: буквы с меткой над %s будут шириной %s": "the font's %s is %s than %s by %d u, and the dot of %s cannot be told from its body: letters with a mark over %s will be as wide as %s",
    "Русские ударения": "Russian stress",
    "Как у Паратайпа (PT Sans, PT Serif, PT Mono): только акут U+0301 после гласной. Проверка 20 гласных, гравис и диэрезис — по желанию.": "As ParaType does it (PT Sans, PT Serif, PT Mono): the acute U+0301 after the vowel, nothing else. A check of the 20 vowels; grave and diaeresis optional.",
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
