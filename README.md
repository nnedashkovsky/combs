# Combining marks for a finished font

[Русская версия](README.ru.md)

The tool takes a finished font (TTF, OTF, WOFF, WOFF2, variable TTF) — or a UFO source — that has accented letters but no combining marks (U+0300…), and adds them so that decomposed text sets correctly in that font. Decomposed text is more common than it seems: file names on a Mac, text copied from PDFs, Vietnamese, transliterations with dots and bars under letters, Russian stress marks, and any letter + mark pair that has no ready-made letter in Unicode (b́, ḿ, ӣ, а́).

Online: **https://nnedashkovsky.github.io/combs/** — the font never leaves your computer; everything runs in the browser.

Locally: `./combs.sh` or a double click on `combs-alt.html` — a workspace with a sidebar (Overview, Comb marks, Anchors, Sheet, Preview, Export). “How to use” (on the empty screen and at the bottom of the sidebar) walks through it in seven step cards, each opening with a click, and a card with the same steps in the terminal. “Diagnostics” next to it shows the page's build, the browser, and what the browser handed over when a font was picked or dropped (name, size, type, first bytes, the reason it did not open), ready to copy — for “it does not open” on someone else's computer. The page is built by `build_page.py` from the template `_template_alt.html` and the core; there is no need to open the template. `combs.html` is only a redirect kept for old links.

The **Overview** starts with “What the font needs”: **tasks** (the presets as cards, each with its state in this font: “all works already”, “8 marks fixable”), **languages**, or **marks** (the catalogue, a second screen). **Fix automatically** takes everything the font can give as is (no new shapes), builds a copy, runs both checks and downloads it if they pass; every build opens with a **before → after** summary: how many comb marks work, how many languages set (and which were added), how many of the 20 Russian stressed vowels work as set by HarfBuzz.

Languages come from Unicode CLDR 49 — the same data as our [locale-compare-tool](https://nnedashkovsky.github.io/locale-compare-tool/): locales with modern coverage and their main exemplar letters. Each language is “supported”, “after the build” (with the marks it needs) or lists the letters missing altogether; ticking a language ticks the marks it cannot be set without (Yoruba: ẹ́ ọ̀ have no ready-made letters in Unicode). The data is made by `scripts/make_langdata.py`. For people a mark has three states: **works**, **fixable** (to add, to attach, to extend, or with a modified shape — the detail is in the mark's card) and **no source**.

On the marks screen a click on a mark opens the inspector: a preview on the font's letters, where the shape comes from, on how many letters the position is taken from a ready-made letter (“measured”) and on how many it is computed (“estimated”). The Anchors view shows the same for every mark (the “?” button explains the numbers), plus mark-on-mark (mkmk): how many mark pairs the font already stacks in ready-made letters (ấ = â + ́), the rest estimated. If the font has several suitable glyphs (`acute`, `acute.case`, `acute.ss01`), the source can be picked by hand; the chosen glyph is used everywhere, without `.case`/`.cy` variants. The Preview sets your own test string with the font built in memory, before any download. File name and font name stay as in the source: the download has the source's file name. The “add _comb” box (`--suffix _comb` in the terminal, for `build` and `batch`) adds a suffix to the file name only — Font_comb.ttf; the font name inside does not change. The source file is never changed. The font does not leave the computer: Python and fontTools run in the page (Pyodide). Internet is needed only the first time, to fetch Python itself.

Terminal: `./combs.sh analyze Font.ttf` shows what can be added; `./combs.sh build Font.ttf --preset minimum` builds into a `combs/` folder next to the source, with the same file name (or wherever `-o` says). The page and the terminal share one core — the package `core/combs/` (modules, lowest first: i18n, catalog, geometry, analysis, variable, layout, glyphs, verify, build, views, ufo, plus the language data langdata); `build_page.py` bakes it into the page. `./combs.sh version` prints the tool and fontTools versions.

## Licence

The code is published for reference; no licence to reuse it is granted yet. Provided as is, without warranty of any kind; use at your own risk. Fonts you process keep their own licences: check them before distributing a modified font (OFL fonts with Reserved Font Names must be renamed). Details and third-party licences: [LICENSE](LICENSE).

## Sources

What the tool relies on — standards, documentation, research and what was confirmed by experiment, each marked with how well it is confirmed: [docs/REFERENCES.md](docs/REFERENCES.md).

## Formats

- **TTF, OTF (CFF), WOFF, WOFF2** — the output has the format of the input. WOFF/WOFF2 are unpacked, built and packed back; the check runs on the unpacked font, plus a check that the packed one reads. In OTF the outlines are cubic: marks are cut the same way, new glyphs are written as CFF charstrings, old ones are checked by their charstring bytecode. CID-keyed OTF (CJK) is not supported yet.
- **Variable TTF** (glyf + gvar). A new mark is a composite referring to the glyph of the font it was cut from (´, ˆ, the capital accent): it takes its variations and hints from that glyph. Anchors are computed in every master (outlines read interpolated at the master's location) and written as variable anchors: deltas in the GDEF variation store, next to the font's data, without changing it. HVAR gets zero widths for the new glyphs. Marks whose shape is cut out of a letter with no glyph of its own, or modified (mirrored, flipped, shifted under a letter), are not offered in a variable font: such a shape has no variations. Mark-on-mark (mkmk) uses the default master. A large font with several axes takes noticeably longer: New York (opsz, wght, GRAD, 5 masters) — 15 s in the terminal, longer in the page.
- **Variable OTF (CFF2)** — not yet.
- **UFO 2 or UFO 3, designspace** — see “UFO sources” below.

## Hints

If a mark's shape is exactly a hinted glyph of the font (a component of á, the spacing accent ´, the capital accent), the new mark gets its hinting program as is and sits in its coordinates: instructions tied to the font's heights work the same. Modified and assembled marks stay unhinted; the build log lists which got hints and which did not. The check verifies the program is copied byte for byte. Rasterisation at small sizes on Windows has not been checked by eye. In OTF, CFF hints are not carried over.

## Several fonts

In `combs-alt.html` several files can be opened at once (pick or drop): the sidebar lists them, each with its own analysis, selection, sources, shifts and sheet. “Build all → zip” builds them into an archive with a `combs-report.txt`; the box “same marks and shifts for all” applies the current font's selection (in each, only what can be added there). A font that fails the check is left out of the archive, with the reason in the report.

## Several fonts in the terminal

`./combs.sh batch <files or folders> --out <folder> [--preset as_is] [--jobs N]`. Each font runs in its own process, on all cores; a usual Latin font takes under a second, a CJK one about two. The folder structure is repeated in the output, file names stay; the tool refuses to write into the source folder.

A font that does not build or fails the check against the source is not written to the output — only to the report, with the reason. Variable and CFF fonts are marked as skipped. Next to the output go `combs-report.html` (to read), `.csv` (a table) and `.json` (everything): tool and fontTools versions, preset, date, sha256 of every source and result, what was added, how many anchors were measured and estimated, notes. None of this is written into the font itself.

Family check: the styles of one family should get one set of marks and variants. If Bold got `.case` and Regular did not, it is almost always a difference in the drawing of the ready-made letters; the report lists such styles separately.

## Tests and versions

`./combs.sh test` builds the reference fonts from `tests/fixtures.json` and compares them with `tests/expected.json`: the check against the source, OTS, kerning (glyph positions for every pair of the old `kern` table), marks the font already positioned (they stay where they were), decomposed typesetting against the ready-made letters through HarfBuzz, and that no mark adds width to its letter. It fails if something got worse or the set of added glyphs changed; after reviewing a change, the reference is accepted with `./combs.sh test --update`. Then it runs `tests/test_ru_stress.py` (the 20 Russian stressed vowels on PT Sans, Golos and a rebuilt Golos), `tests/test_dotless.py` (dotless i keeps the width the font wants), `tests/test_alternates.py` (marks attach to the alternates GSUB swaps letters for), `tests/test_gaps.py` (no estimated mark sits inside its letter), `tests/test_centers.py` (estimated anchors predict the font's own accented letters no worse than before), `tests/test_axis.py` (the letter's axis moves its estimated marks and nothing else), `tests/test_odd.py` (odd fonts the corpus run found: a collection, no glyph names, only foreign scripts, empty glyphs, a “;” in a glyph name), `tests/test_shapes.py` (drafts and drawn shapes of a mark) and `tests/test_ufo.py` (UFO 2 and UFO 3, cubic and quadratic, anchor names, designspace, and — when installed — real ufo2ft/fontmake). Golos Text and PT Sans (OFL) are in `tests/fixtures/`; other references are taken by path and skipped if the file is missing (fonts that may not be named in public go into the untracked `tests/fixtures.local.json`).

`python3 scripts/corpus.py FOLDER… -o report.json` runs the tool over many fonts, each in its own process with a time limit: analysis, a build with every mark and the check against the source. Every font ends as ok, refused (a clear message), failed (the check did not pass), crash (a bug) or timeout. `--skip WORD` (repeatable) leaves out fonts with that word in the path or the name.

`tests/test_page.py` opens the page in a headless browser (Playwright): Python starts, Golos Text opens, “Fix automatically” builds it, the check against the source and the typesetting check pass, nothing goes to the console as an error. It needs the network (Pyodide and harfbuzzjs come from a CDN); locally `COMBS_BROWSER=chrome python3 tests/test_page.py` uses the installed Chrome.

CI (GitHub Actions): on every push and pull request `.github/workflows/tests.yml` runs `./combs.sh test` on Linux — without CoreText and without the macOS fonts, whose references are skipped; `COMBS_NO_CORETEXT=1` runs the same way on a Mac — checks that `combs-alt.html` is rebuilt from the current core and runs the page test. After every Pages build `.github/workflows/live-page.yml` checks that the live page is byte for byte the commit's page, that the old addresses lead to it, and runs the page test on the live site.

The version is `VERSION` in `core/combs/catalog.py`, the history is `CHANGELOG.md`. fontTools is pinned in `requirements.txt` (terminal) and by the Pyodide version in the page; update deliberately, with a test run.

**CoreText.** On a Mac the tests set the same letter + mark pairs with CoreText — the engine of Safari, Pages and other macOS apps — and compare with HarfBuzz: the same glyphs (`.case` variants, ı instead of i), the same positions within 1 unit. Pairs of the old `kern` table must sit in CoreText where they sat in the source. The shaper is `tests/ctshape.swift`, compiled with `swiftc` on the first run into `tests/.build/`; the font is loaded from the file's bytes, not by name, so an installed font with the same name cannot stand in for the one under test. Without a Mac or `swiftc` the check is skipped.

Marks that GPOS does not attach to a letter at all are noted separately: HarfBuzz leaves them where they are, CoreText places them by its own guess. The test does not fail on this but writes a note. This is how marks of one test font were found that attached to some letters only; the tool now extends them, and CoreText matches HarfBuzz on all 302 pairs.

## Where the marks come from

The main source is the font's own ready-made letters. `é` already says what the acute looks like and where it sits over `e`. The tool finds at which offset the contours of `e` lie inside `é`; the remaining contours are the acute, point for point. The same match gives the anchor. So decomposed “e + ◌́” sets exactly like the ready-made `é`, to the unit. This works for composites and for drawn contours alike: composites are decomposed first.

If a mark is drawn differently over capitals or over Cyrillic (`й` often has its own breve), it becomes a separate variant glyph `.case`, `.cy`, `.cy.case`, substituted by `ccmp` after the preceding letter. If ķ ļ ņ ŗ have a comma instead of a cedilla, the cedilla gets a `.comma` variant for those letters: Unicode decomposes them with the cedilla, the font shows a comma. If ď ľ ť Ľ carry a vertical caron, the caron gets an `.alt` variant for them.

If a mark is already drawn in the font but no mark lookup positions it (common in fonts with combining marks made “just in case”), it is in the “attach” group: anchors and positioning are added, the drawing and the width stay. If the font swaps that mark for forms of its own (PT Sans has `uniF401` over capitals), those forms get anchors and the Mark class too.

Dotless i under top marks: before a top mark, `ccmp` swaps i for ı. If the font has no ı or ȷ, but i and j are drawn as a stem plus a separate dot, the dotless glyph is made from i's own contours without the dot, added without a code point. If the font's own ı differs in width from its ready-made í ì î ï (or from i, when there are none), the tool also uses its own dotless i from i's contours, so ǐ is as wide as the font's other i-with-mark letters; the font's ı stays as it is.

If there are no ready-made letters with a mark, the spacing accent (`acute`, `dieresis`…), an unencoded mark glyph or the dot of i is taken. The same contours, unchanged, go under the letter too: dot, dieresis, ring, macron below. All of this is the “as is” group.

The “modified” group is new shapes from parts of the font: a mirrored acute for a grave, a flipped circumflex for a caron, a double acute, two dots, a smaller comma. Mirroring and flipping reverse the point order back, so the contour direction matches the source. They are off by default and are switched on only by hand or with the “Everything possible” preset, because that is drawing already.

## Russian stress

The “Russian stress” preset selects only the acute U+0301 — the way ParaType encodes stress (PT Sans, PT Serif, PT Mono): the mark follows the vowel, there is no grave and no ready-made stressed letter. The Overview of a Cyrillic font has a check of the 20 vowels (аеёиоуыэюя and the capitals) with a verdict on top and two tabs: **Now** — how HarfBuzz sets the source; **After the build** — before the check, where the acute is computed to land (green — measured from a ready-made letter, orange — estimated, “gap?” if it is much closer to the letter than on the others); after **Build and check by typesetting**, the real glyphs and positions of the built font. A click opens the letter on the sheet. If everything already works, the check says so — no build is needed. Two boxes there: the diaeresis U+0308 — for ё typed in parts (е + ◌̈ + ◌́: without it Safari and macOS take such a ё from a system font), and the grave U+0300 — secondary stress. ParaType has neither.

In the terminal: `./combs.sh stress Font.ttf` — the same table; `./combs.sh build Font.ttf --preset ru_stress` — the build.

## UFO sources

Besides finished fonts the tool edits sources: UFO 2 or UFO 3 — a `.ufo` folder or a `.zip` with it — and a designspace with its masters — a folder or a `.zip`. In the page: “Add font” → a .zip, “or a .ufo / designspace folder”, or drop the folder; in the terminal: `./combs.sh build Font.ufo` or `build Font.designspace` (and `analyze`, `stress`). The result is a copy of the source (in the page `.ufo.zip` or `.designspace.zip`, in the terminal a folder next to it in `combs/`); the source is not changed.

In the copy, marks are kept the way a source keeps them: mark glyphs with contours from the font itself, code points and the mark category (`public.openTypeCategories`), anchors `top`/`_top`, `bottom`/`_bottom`, `ogonek`, `horn` on letters and marks, and the `.case`/`.cy`/dotless-i substitutions as a separate `ccmp` at the end of `features.fea`. The compiler (Glyphs, fontmake, ufo2ft) builds `mark` and `mkmk` from the anchors itself. A letter has one anchor for all marks of a place; the tool computes each mark's position on each letter, so the mark's offset from that anchor is kept in its `_top` — every pair lands where the computation put it, within a spread that the log reports (on Golos, up to 17 units). Anchors the source already has are never moved; source glyphs change only by the added anchor lines.

The source's habits are followed. Anchor names are those its marks use: if the font's marks attach through `_above`, new ones get `_above` and letters `above`, with no parallel `top`. Curves are as in the file: a quadratic (TrueType) source gets quadratic marks, a cubic one cubic marks. In UFO 2, anchors are written the way it stores them — as one-point contours. Categories: if `lib.plist` has `public.openTypeCategories`, the compiler (ufo2ft) attaches marks only to glyphs categorised `base`, so letters that got an anchor are marked `base`. A second run on an already processed source does not break its `features.fea`: the new lookups get free names (`combs_ccmp_2`), the old ones stay.

**Designspace.** One set of marks for all masters: a mark is added only if every master has something to make it from (otherwise nowhere, with an explanation in the report); the forms (`.case`, `.cy`) are decided by the default master, the others follow. In each master the marks are cut from its own letters and placed by its own anchors, and the check covers what interpolation needs: the same new glyphs, compatible outlines (the same number and kinds of points), the same anchor sets and the same `ccmp`. If outlines are incompatible, the report names the mark, the master and the letters it was cut from: usually it means those letters or their accents are already incompatible in the source. The page shows the default master and builds all.

Analysis, sheet, preview and the typesetting check run on a scratch binary compiled from the UFO the way a compiler would compile it (outlines, the source's `features.fea`, mark/mkmk from anchors). The check verifies that the copy compiles, the source glyphs are unchanged except for anchors, and there are no extra files; `tests/test_ufo.py` compares the copy's typesetting with the binary build, checks that a second run on the copy adds nothing, and compares the compile model with real ufo2ft (what fontmake runs): the UFO copy sets the same, and ufo2ft builds a variable font from the designspace copy. `.glyphs` files directly and sparse masters (in separate UFO layers) — not yet.

## Typesetting check in the browser

Next to Python the page loads HarfBuzz ([harfbuzzjs](https://github.com/harfbuzz/harfbuzzjs) 1.6.4, MIT) — the engine Chrome, Firefox and Android set text with. It sets the source and the result built in memory:

- in “Russian stress” — real glyphs and positions, before and after;
- on export — three separate results: **check against the source**, **typesetting checked** (every selected mark on the letters languages write with it: the glyph is there, the mark attaches, it adds no width beyond what the font's own ready-made letters have, what worked has not moved) and **accepted on the sheet**. The file downloads by itself only if both checks pass; otherwise via the button, with a report of the problems. If HarfBuzz did not load, it says so: “typesetting not checked”.

Python and HarfBuzz start loading as soon as the page opens, while a file is being chosen; a bar shows how far along it is, and a font dropped earlier waits in line. On the export page the bottom bar is the main “Build and download” button.

## Marks that attach to some letters only

Sometimes a mark is in the font and GPOS attaches it, but only to some letters: in one test font ◌̈ ◌̇ ◌̆ ◌̧ sat on the Turkish Ç Ğ İ Ö Ş Ü and some Cyrillic, but on A, a, y, G they hung where they were drawn — in Chrome they cut into the letter; Safari (CoreText) placed them by its own guess and hid the problem. Such a mark is “extend”: whether it needs extending is decided by the letters languages write with it, and then a new `mark` lookup gives anchors to every letter it does not attach to yet (b̀ and H̀ too). Old attachments, drawing, width and forms stay; the tool adds no `.case`/`.cy` variants to it, does not swap i → ı where the font already places the mark on dotted i, and does not touch mark-on-mark pairs the font already has. The test “old marks did not move” checks only pairs the source really attached.

## Anchors

Over every letter that has a ready-made form with this mark, the anchor is measured. For the others it is estimated: the middle of the letter's advance width (following the slant in italics) plus the average offset and gap the font itself uses for this mark over lowercase or capitals. When the font has enough accented letters, it picks the reference itself — middle of the advance, of the ink box, or of the top (bottom) part of the outline — whichever predicts its own letters best (`./combs.sh analyze` prints the choice). The ogonek goes on the right leg. In previews measured marks are green, estimated orange.

Over lowercase letters with an ascender (b d f h k l t, б ђ ћ, δ λ…), when there is no ready-made letter, there are two ways, with a switch in the page (“Marks over b d h k l”) and `--tall center|stem` in the terminal:

- **centred on the base glyph, like Brill** — the default: the middle of the advance, shifted by the slant in italics;
- **over the stem, like SF** (ḃ ḋ ḣ ĥ in SF Pro): over the ascender.

In both cases a mark over an ascender takes the capital form (`.case`) if the font has one — like Brill (`gravecomb.cap` over b); the gap and the mark's own offset come from the capitals: the mark sits at the same height as over a capital (in SF the gap over an ascender equals the gap over a capital, in Brill it is a little smaller). Compared on the ready-made letters of SF Pro and Brill, 2026-12-12.

Each mark has its own class in GPOS. If the font sets its acute further right than its grave, that stays.

**Alternates.** Some fonts swap letters for alternates by default — bouncy and handwritten ones through `calt` (b → b.ss02), others through stylistic sets. Text then shows glyphs the cmap never names, so they get anchors too, each from its own outline, and i's alternates become dotless i before a top mark.

## Sheet and manual shifts

The Sheet in `combs-alt.html`: all base letters of the font (no ready-made Á or й; ё and Ё under acute and grave) with the selected mark, one mark at a time. Green — the position is taken from a ready-made letter, orange — estimated, blue — estimated and shifted by hand. The pinned header holds the mark chips, the filter (all, lowercase, uppercase, lowercase with ascender, Latin, Cyrillic, Greek), the boxes “estimated only” and “only those used in languages”, a size slider and three views, as in the Glyphs font view: cells, cells with details (U+, measured / estimated / shifted, accepted), and a list; the letters scroll in their own area. Letters that languages write with this mark come first (Unicode has a ready-made letter — á, ǹ, ȁ — or the pair is on the decomposed list: Russian stress а́ ы́ ю́, Lithuanian ą́ ė̃, Serbian tones), below a line the merely possible ones (ß́, Ð́). Cells are the same size in font units: switching styles does not move or resize the letters.

Shifting: click letters (they get selected) and press the arrows in the panel or on the keyboard (step 1–50 u, with Shift — 1). It applies to the selected letters or the whole filtered group, to one mark or all. Each press adds a rule like “◌́ · lowercase with ascender · →20”; rules are listed and can be removed. Only estimated positions move: the measured ones repeat the font and are not touched.

**The shape of a mark.** “Mark shape…” in a mark's card opens the editor: start from any glyph of the font (?, comma, ogonek, an accent, or a glyph name), click a contour to drop it (the dot of “?”), set its width and height (together or apart), mirror, flip or turn it by 180°, and see the mark on letters at once; “Use” builds the mark from this shape — anchors, gap, the check against the source and the typesetting check as for any other. For the hook above (U+0309, Vietnamese ả) the font has nothing for, there are drafts: the top of “?” without its dot and the ogonek turned over, as tall as the acute; they are offered, never taken by themselves. A drawn shape is kept in the shifts JSON (`"shapes": {"0309": [[[x, y, flag], …], …]}`, flag 1 on the curve, 0 quadratic, 2 cubic control point), so it goes to another style and to the terminal (`--adjust`), and into a UFO copy. A variable font gets neither drafts nor drawn shapes: one outline would not follow the masters. Editing single points comes next.

**The letter's axis.** Every cell shows a dashed blue line: the axis every estimated mark of the letter hangs from (each mark with its own shift, learnt from the font's ready-made letters), slanted in italics. Drag it sideways (with Shift ten times finer), or pick “the letter's axis” in the panel and press ← →: every estimated mark above the letter moves with it, the measured ones stay. The bottom axis follows the top one until it is moved on its own (with a mark below chosen). A moved axis is drawn solid; the rule reads “axis above · o · →12”.

Rules go into the export, are saved as JSON (“Save” → `<font>-combs-shifts.json`) and loaded back — into another style, say. In the terminal: `--adjust shifts.json` for `build` and `batch`. Format: `{"rules": [{"mark": "0301" | "*", "group": "tall" | "cp:0062" | …, "dx": 20, "dy": 0}]}`; an axis: `{"mark": "*", "zone": "top" | "bottom", "group": "cp:006F", "dx": 12}` (sideways only).

**Accepted on the sheet.** Estimated positions on letters languages use can be marked “accepted”: select and press “Accept”, or Enter — accept and move to the next one. The acceptance is tied to the position itself (coordinates and shape variant): if a shift, another source or another b d h k l mode changes it, the acceptance of that pair goes “out of date” (↺), the others stay. Acceptances are saved in the same JSON as the shifts, and the export shows “accepted N of M”.

“Print / PDF” prints the sheet of all selected marks, each on a new page, with the current filter — the browser's print can save it as a PDF.

## What changes in the file

New glyphs are appended at the end of the glyph list, so the ids of old glyphs do not move and everything that refers to them stays valid.

- **glyf, hmtx, loca** — mark outlines (simple glyphs, no components), width 0. A mark sits left of zero at the usual height, so without GPOS it at least falls over the preceding letter.
- **cmap** — the marks' code points in all Unicode subtables (formats 4 and 12).
- **post** — names `uni0301`, `uni0301.case`…
- **GDEF** — new marks get the Mark class. If there was no GDEF, it is created and letters get the Base class.
- **GPOS** — `mark` (mark on letter) and `mkmk` (mark on mark: ǘ, ệ) lookups. Stacks the font already has as ready-made letters are measured, the rest estimated. If `mark`/`mkmk` features exist, the new lookups are added to them. If not, the features are created and registered in every script and language system the font has. The tool adds no new scripts: otherwise features registered only under DFLT would stop working for them.
- **GSUB** — `ccmp`: i/j → ı/ȷ before a top mark (if the font has ı/ȷ, even unencoded) and the substitution of mark variants after the preceding letter.
- **GPOS kern** — only if the font's kerning is in the old `kern` table and GPOS has none. According to the OpenType spec discussion and the behaviour of HarfBuzz and Uniscribe, when GPOS has kerning the `kern` table is ignored; for DirectWrite there is no direct confirmation (sources in `docs/REFERENCES.md`). So the same pairs are copied into a GPOS `kern` feature — a safeguard so the font loses its kerning nowhere once it has a GPOS. The old table stays as it was. Checked with HarfBuzz on all pairs: glyph positions match.
- **head, name — only with “bump the version”** (`--bump-version` in the terminal): `head.fontRevision` +0.001 and the same number in name ID 5 (“Version 1.001”), and in ID 3 if it repeats that version. Other names do not change. Without the box the version is not touched.
- **OS/2** — only the Combining Diacritical Marks range bit is added; other bits are not touched.
- **Removed**: DSIG (a signature is invalid after any change), hdmx and LTSH (per-glyph raster tables with no entries for new glyphs; optional).

## What is recalculated

The summary values of maxp (numbers of points and contours), head (font bbox) and hhea (extremes) are not recomputed from scratch but only extended by the new marks: the old glyphs did not change, so their summary is correct, and values set by the font's author stay. The glyph count in maxp, loca, the checksum and the modification date in head are written anew. fontTools sometimes changes `head.flags` when glyf changes; the flags are restored.

## What does not change

Outlines, widths and side bearings of all existing glyphs, their code points and names, old lookups and their order, the `kern` table, name and the font name (the version too, unless “bump the version” is ticked), the file name, hinting (fpgm, prep, cvt), gasp, meta, vmtx of old glyphs. Tables the tool does not touch are copied byte for byte. After the build the file is read back and checked against the source: old glyphs by the raw glyf bytes including hints (in OTF by charstring bytecode, in a variable font also by gvar), other tables byte for byte; the report lists it with ticks.

VTT tables (TSI*) stay as they were — they are not used for rendering, but if the font is opened in VTT they have to be rebuilt. Fonts with AAT tables (morx, kerx, ankr) and sbix are not touched: those tables list every glyph.

Hints are carried over to new marks if there is a hinted glyph with the same contours (see “Hints”); the others rasterise without instructions.

## What the tool will not repeat

- **Special forms inside one letter**: an ogonek merged into ą ę, a ring touching A in Å. Decomposed text gets the usual mark there; the report lists such letters.
- **Ready-made letters whose base itself is moved or widened** (Greek capitals with tonos, sometimes î or ļ). The base is not touched, so decomposed typesetting will differ slightly.
- **One base for two letters** (ï and the Ukrainian ї both sit on ı): the anchor follows the Latin one.

HarfBuzz (Chrome, Firefox, Android, Figma) composes “e + ◌́” into the ready-made `é` by itself when the font has it. So in a browser the new marks show mainly on pairs with no ready-made letter. The typesetting check in the page shows exactly those.

## What's next

Variable OTF (CFF2) and CID-OTF. In variable TTF — marks of modified shape (deltas from the source outlines) and mkmk per master. CFF hints for new marks. Empty cells on the sheet for letters missing in some styles. `.glyphs` sources and sparse masters. The plan of improvements: [docs/ROADMAP.md](docs/ROADMAP.md).

## How it was checked (2026-12-11, 0.1)

Trebuchet MS (regular and italic), Arial Narrow, Golos Text: build, OTS, HarfBuzz. The test compares decomposed typesetting through GPOS with the source's ready-made letters; to keep it fair, ready-made letters are removed from the copy's cmap so HarfBuzz cannot substitute them. Golos: 70 of 70 exact. Trebuchet: 167 exact, 11 differ by up to 2 units; the rest are the cases listed above. Kerning: all 328 pairs of the old `kern` table give the same glyph positions.
