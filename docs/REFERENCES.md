# Материалы и источники

На что опирается инструмент. У каждого пункта — что именно инструмент делает, откуда это взято и насколько подтверждено: **источник** (стандарт, документация, исследование), **опыт** (проверено нами на шрифтах, с цифрами), **без источника** (решение, которое пока ничем, кроме здравого смысла, не подкреплено). Ссылки проверены 2026-12-12.

## Юникод

**Каталог меток.** Инструмент работает с 22 метками из блока Combining Diacritical Marks (U+0300–U+036F): теми, что нужны в европейских языках, кириллице и вьетнамском.
- Источник: [Unicode — Combining Diacritical Marks, U+0300–U+036F (PDF)](https://www.unicode.org/charts/PDF/U0300.pdf).
- Выбор 22 из 112 — **без источника**: по опыту, какие метки встречаются в готовых буквах шрифтов.

**Разложение букв** (é = e + ◌́), по нему метки вынимаются из готовых букв и проверяется результат.
- Источник: [UnicodeData.txt — поле Decomposition_Mapping](https://www.unicode.org/Public/UCD/latest/ucd/UnicodeData.txt), [UAX #15 — Unicode Normalization Forms (NFD, NFC)](https://www.unicode.org/reports/tr15/).

**«Встречается в языках»** (сортировка листа, правило «докрепить»): сочетание считается языковым, если в Юникоде есть готовая буква (á, ǹ, ȁ), плюс короткий список сочетаний, которые пишут только разложенными (русское и украинское ударение, литовские ударения, сербские и хорватские тоны).
- Готовые буквы: источник — тот же UnicodeData.txt.
- Список разложенных — **без источника**, составлен вручную; дополнять по материалам орфографий.

## OpenType

**Крепление меток**: lookup'ы `mark` (MarkBasePos, тип 4) и `mkmk` (MarkMarkPos, тип 6), классы глифов в GDEF, подстановки вариантов меток в `ccmp`.
- Источник: [GPOS](https://learn.microsoft.com/en-us/typography/opentype/spec/gpos), [GDEF](https://learn.microsoft.com/en-us/typography/opentype/spec/gdef), [фичи ccmp, mark, mkmk и др. (a–e)](https://learn.microsoft.com/en-us/typography/opentype/spec/features_ae).

**Старая таблица `kern` и GPOS.** Если кернинг шрифта лежит только в `kern`, а инструмент добавляет GPOS, пары копируются в фичу `kern` GPOS.
- Источник: [спецификация `kern`](https://learn.microsoft.com/en-us/typography/opentype/spec/kern) (для CFF `kern` не поддерживается, нужен GPOS); [обсуждение спецификации OpenType, 2010](https://lists.aau.at/pipermail/mpeg-otspec/2010-March/001356.html): если в GPOS есть lookup'ы `kern`, данные таблицы `kern` игнорируются; [рассылка HarfBuzz, 2014](https://lists.freedesktop.org/archives/harfbuzz/2014-November/004574.html): так же ведут себя HarfBuzz и Uniscribe.
- Для **DirectWrite** прямого подтверждения не нашли. Копирование пар — подстраховка; проверено, что на HarfBuzz и CoreText кернинг не сдвигается (опыт: Trebuchet 118 пар, Arial Narrow 210, Kudry 25 623).

**CFF (OTF).** [Спецификация CFF](https://learn.microsoft.com/en-us/typography/opentype/spec/cff).

**Вариативные шрифты**: составные метки, якоря с дельтами в хранилище вариаций GDEF, нулевые ширины в HVAR.
- Источник: [обзор вариативных шрифтов OpenType](https://learn.microsoft.com/en-us/typography/opentype/spec/otvaroverview), [gvar](https://learn.microsoft.com/en-us/typography/opentype/spec/gvar), [HVAR](https://learn.microsoft.com/en-us/typography/opentype/spec/hvar).

**Хинты TrueType**: программа знака копируется в метку, если контуры и положение совпадают.
- Источник: [инструкции TrueType](https://learn.microsoft.com/en-us/typography/opentype/spec/tt_instructions) — инструкции адресуют точки по номерам, поэтому годятся только для глифа с теми же точками в том же порядке и том же положении.
- Растр в мелком кегле на Windows — **не проверяли**.

**WOFF2.** [W3C — WOFF File Format 2.0](https://www.w3.org/TR/WOFF2/).

**Русское ударение — акут U+0301 после гласной** (пресет «Русские ударения»).
- Источник: [Unicode — U+0301 COMBINING ACUTE ACCENT, в таблице помечен как знак ударения (PDF)](https://www.unicode.org/charts/PDF/U0300.pdf); [глоссарий Паратайпа, «ударение»](https://info.paratype.com/glossary/%D1%8F#%D1%83%D0%B4%D0%B0%D1%80%D0%B5%D0%BD%D0%B8%D0%B5).
- Как это закодировано у Паратайпа — **проверено нами** на [PT Sans Web 2.003W из google/fonts](https://github.com/google/fonts/tree/main/ofl/ptsans) (лежит в тестах): только U+0301 `acutecomb` (ширина 2), U+0300 нет, над заглавными и высокими строчными ccmp подставляет свою форму `uniF401` (PUA), готовых ударных букв нет, GPOS без mark/mkmk, GDEF нет. Что так же устроены PT Serif и PT Mono — по данным ТЗ из handoff 13.12.2026, нами не перепроверено.
- Русский набор гласных (20, с ё) — **без источника**: алфавит.

**Ё, набранная по частям** (е + ◌̈ + ◌́).
- **Проверено нами** на PT Sans: HarfBuzz сводит е + ◌̈ в готовую ё, если она есть в шрифте; CoreText (macOS 26) при отсутствии U+0308 в шрифте берёт весь кластер из другого шрифта, а с U+0308 сводит в ё, как HarfBuzz.

**UFO 3 — формат исходника** (папка `.ufo`: `metainfo.plist`, `fontinfo.plist`, `lib.plist`, `layercontents.plist`, `glyphs/*.glif`, `features.fea`).
- Источник: [Unified Font Object 3](https://unifiedfontobject.org/versions/ufo3/) — [GLIF](https://unifiedfontobject.org/versions/ufo3/glyphs/glif/), [имена файлов глифов](https://unifiedfontobject.org/versions/ufo3/conventions/#common-user-name-to-file-name-algorithm), [`public.openTypeCategories`, `public.glyphOrder`](https://unifiedfontobject.org/versions/ufo3/lib.plist/).
- UFO 2 — якорь как контур из одной точки типа `move` с именем: [UFO 2, GLIF](https://unifiedfontobject.org/versions/ufo2/glyphs/glif/).
- Designspace: [формат designspace](https://fonttools.readthedocs.io/en/latest/designspaceLib/xml.html) — оси, мастера, мастер по умолчанию (место по умолчанию на всех осях; `map` пересчитывает пользовательские значения в значения дизайна).
- **Проверено нами** (ufo2ft 3.1.0): если в `lib.plist` есть `public.openTypeCategories`, MarkFeatureWriter берёт в `mark` только глифы с категорией `base`; без неё буквы не получают меток, остаётся только `mkmk`.
- Якоря `top` у буквы и `_top` у метки дают `mark`/`mkmk` при компиляции: так делают [ufo2ft (MarkFeatureWriter)](https://github.com/googlefonts/ufo2ft/blob/main/Lib/ufo2ft/featureWriters/markFeatureWriter.py) и Glyphs. Инструмент повторяет это во временном шрифте для разбора и проверки — **наше упрощение**: без лигатурных якорей и без особых правил ufo2ft (например, `_top.something`).

## Движки набора

**HarfBuzz склеивает «буква + метка» в готовую букву, если она есть в шрифте.** Поэтому в браузере новые метки видны прежде всего на сочетаниях без готовой буквы, а тесты убирают готовые буквы из копии шрифта.
- Источник: [комментарии в коде HarfBuzz, hb-ot-shape-normalize.cc](https://github.com/harfbuzz/harfbuzz/blob/main/src/hb-ot-shape-normalize.cc).
- Опыт: CoreText делает так же (проверено на Golos).

**CoreText** (Safari, программы macOS) — набор сверяется с HarfBuzz.
- Источник: [Apple — Core Text](https://developer.apple.com/documentation/coretext).
- Опыт: если GPOS не крепит метку к букве, CoreText ставит её по своей прикидке, HarfBuzz — нет (клиентский шрифт, 126 сочетаний).
- Опыт: пока в шрифте нет GDEF, оба движка обнуляют ширину меток, в том числе форм, подставленных GSUB; с GDEF обнуляют только глифы класса Mark (PT Sans: uniF401 вне класса прибавляла 2 ед.).

## Типографика

**Метки над b d h k l.** Два варианта: по центру буквы (как Brill, по умолчанию) или над стойкой (как SF). Над выносными — прописная форма метки и прописной зазор.
- Источники: [Brill — Tiro Typeworks](https://tiro.com/fonts/brill) (шрифт Brill, Джон Хадсон); [SF Pro — Apple Fonts](https://developer.apple.com/fonts/).
- Опыт: измерено по готовым буквам ḃ ḋ ḣ ĥ ȟ ḱ ǩ ĺ — в Brill метка по центру ширины, над выносными стоит `gravecomb.cap`; в SF — над стойкой, зазор как над прописной (ḃ 167 = Ḃ 167, ĥ 116 = Á 116).

**Где по горизонтали стоит расчётная метка.** От середины ширины буквы (в курсиве — со сдвигом по наклону) плюс сдвиг этой метки, выученный по готовым буквам шрифта. Если готовых букв хватает (от 4 образцов), шрифт сам выбирает из трёх способов — середина ширины, середина габарита, середина верхней (нижней) четверти контура — тот, что лучше предсказывает его же готовые буквы; середина ширины уступает, только если другой способ точнее хотя бы на 1 единицу на 1000. Вариативный шрифт и designspace берут выбор главного мастера.
- Опыт: замер 2026-12-15 на 225 шрифтах (системные шрифты macOS и установленные, без клиентских), около 36 500 готовых букв с верхней меткой. Каждая готовая буква предсказывалась по остальным (её саму убирали), ошибка — расстояние до якоря дизайнера на 1000 единиц. Медиана ошибки: середина ширины 4,5 (66% букв в пределах 10 единиц), середина габарита 6,0, верхняя полоса (как было до 0.8.2) 7,0, центр тяжести всей буквы 11,4, центр тяжести верхней половины 13,5; выбор под шрифт (выбран по половине букв, проверен на другой) — 3,8. Курсив: 10,8 → 7,2. Центр тяжести хуже всего: чаша a, хвост g тянут его туда, где дизайнеры метку не ставят. Середина ширины хуже на буквах с открытой правой стороной (r, c, C, E, R) — там лучше середина габарита. У 10% букв ошибка больше 40 единиц при любом способе (необычные и пиксельные шрифты): расчётные якоря по-прежнему надо смотреть глазами. Скрипты замера — `scripts/centers/` (`measure.py список_шрифтов.txt`, потом `analyze.py`, `adaptive.py`, `rule.py`).
- Почему середина ширины: Glyphs по умолчанию ставит якорь `top` по середине ширины ([Glyphs Handbook — Anchors](https://handbook.glyphsapp.com/anchors/); формулы вида `width*0.5` — [форум Glyphs](https://forum.glyphsapp.com/t/feature-request-smarter-set-anchors/28288)), и многие дизайнеры его так и оставляют. Это **наше предположение**: замер показывает, что так точнее, но не почему.

**Прописные формы меток** (`.case`): ниже и площе, на высоте прописных.
- Источник: [Glyphs — Diacritics](https://glyphsapp.com/learn/diacritics).

**Вертикальный гачек в ď ľ ť Ľ** — не обычный гачек, а штрих справа от выносного; в разложенном тексте инструмент делает его отдельным вариантом `.alt`.
- Источник: [TUGboat 29:1 — чешская типографика (Horák)](https://tug.org/TUGboat/tb29-1/tb91horak.pdf): в печати гачек в t, d, l, L сокращается до штриха; обсуждения дизайнеров на TypeDrawers — [форма гачека](https://typedrawers.com/discussion/comment/38274), [кернинг букв с вертикальным гачеком](https://typedrawers.com/discussion/comment/4114).

**Запятая вместо седили** под ķ ļ ņ ŗ ģ: Юникод раскладывает их с седилью (U+0327), а шрифты часто рисуют запятую; инструмент делает вариант `.comma`.
- Источник: UnicodeData.txt (разложение с U+0327). Практика рисовать запятую — **без источника** в этом файле; добавить ссылку.

## Инструменты и проверки

- [fontTools](https://fonttools.readthedocs.io/) — чтение и запись шрифта.
- [Pyodide](https://pyodide.org/) — Python в браузере для страницы.
- [HarfBuzz](https://harfbuzz.github.io/) — проверка набора: в тестах через uharfbuzz, на странице через [harfbuzzjs](https://github.com/harfbuzz/harfbuzzjs) 1.6.4 (MIT, [npm](https://www.npmjs.com/package/harfbuzzjs)), закреплённая версия с jsDelivr; проверено нами: в браузере он даёт HarfBuzz 15.0.0.
- [Unicode CLDR](https://cldr.unicode.org/) 49 через [cldr-json](https://github.com/unicode-org/cldr-json) — языки и их буквы для режима «Языки»: локали с эффективным покрытием modern (`cldr-core/coverageLevels.json`), основной набор букв (`exemplarCharacters` в `cldr-misc-full`), названия (`cldr-localenames-full`). Тот же источник и версия, что в нашем [locale-compare-tool](https://nnedashkovsky.github.io/locale-compare-tool/). Отбор (без региональных вариантов, без языков с иероглифами, без повторов того же языка с той же письменностью) — **наше решение**, описано в `scripts/make_langdata.py`.
- [OTS — OpenType Sanitizer](https://github.com/khaledhosny/ots) — проверка, что браузеры примут файл.
- [shaperglot](https://github.com/googlefonts/shaperglot) ([онлайн](https://googlefonts.github.io/shaperglot/)) — проверка поддержки языков Google. Опыт: сообщение «Shaper didn't attach…» бывает ложным, если метка нарисована ровно в точке крепления и HarfBuzz сдвигает её на 0 (Magistral: акут на кириллической а; при сдвиге якоря на 1 единицу сообщение пропадает).

## Лицензии

- Тестовые шрифты Golos Text — [SIL Open Font License 1.1](https://scripts.sil.org/OFL).
