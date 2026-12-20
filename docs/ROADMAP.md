# Roadmap

What to improve next, in order. Each item says why and what “done” looks like. Status as of 0.8.1 (2026-12-14).

## Now — trust and basics

1. **A licence for the code.** For now `LICENSE` says the code is published for reference only, as is, without warranty, and lists the third-party licences (CLDR data, OFL test fonts). Later: choose a licence that lets others reuse the code (MIT, Apache-2.0, or PolyForm Noncommercial if commercial use should stay closed). Also: warn in the tool when a processed font is OFL with Reserved Font Names, since a modified copy must be renamed before it is distributed. *Done:* a chosen licence in `LICENSE`, and the warning in the export report.
2. ~~**Tests on every push (CI).**~~ *Done in 0.8.2:* `.github/workflows/tests.yml` — the tests on Linux without CoreText, the page rebuilt from the core, the page in a headless browser.
3. ~~**A deploy check for the page.**~~ *Done in 0.8.2:* `.github/workflows/live-page.yml` after every Pages build — the live page byte for byte the commit's, the old addresses, the page test on the live site.
4. **Releases.** Tag versions (`v0.8.1`…), GitHub Releases with the CHANGELOG entry, an English repository description. *Done:* each version is a release one can link to and download.
5. **Words for people (from the review).** *Started in 0.8.2:* a hover glossary — terms on screen are underlined with dots and explained in one line. Left: plainer wording in the Overview and the build report. *Done:* a reviewer outside type design can follow the Overview.
6. **Privacy, said precisely (from the review).** “Your font never leaves your computer” is true, but the page loads Python and HarfBuzz from a CDN. Say what is loaded and from where, and offer an offline build (everything in one folder) for the studio. *Done:* an “Offline” download and a note on what the page fetches.

## Next — sources and families

7. **`.glyphs` sources.** Read `.glyphs` (glyphsLib) the way UFO is read; write the result as a Glyphs script that adds the glyphs and anchors in the open file (Glyphs 4 files cannot be written through glyphsLib). *Done:* a `.glyphs` file in, a script out that reproduces the UFO result in Glyphs, tested on a fixture.
8. **Sparse masters and designspace details.** Masters in separate UFO layers, `avar`/axis maps, rules. *Done:* a sparse-master designspace builds and ufo2ft compiles a variable font from the copy.
9. **Glyphs that do not export.** `public.skipExportGlyphs`: such glyphs must be neither letters nor shape sources. *Done:* a fixture with a non-exported component, the tool ignores it.
10. **A family view.** One table “letter × style” of anchor positions and states, so the style that breaks the row is visible; empty cells for letters missing in some styles. *Done:* the sheet can show all open styles side by side.
11. **Batch for sources.** `batch` and “Build all” for UFO and designspace, with the same report. *Done:* a folder of UFOs in, a folder of copies and one report out.

## Later — formats and finer quality

12. **Variable OTF (CFF2) and CID-keyed OTF.**
13. **Faster variable fonts with many masters.** SF Pro (3 axes, 29 masters) builds in about 3 minutes: every master is analysed again (66 s) and gets its anchors (59 s). Share what does not change between masters (which letters, which samples, the plan) and measure only outlines per master. *Done:* SF Pro under a minute.
14. **Variable TTF: marks of modified shape** (deltas from the source outlines) **and mkmk per master.**
15. **CFF hints for new marks.**
16. **Collisions by outline**, not by bounding box: “the mark touches the letter” only when outlines really intersect; a softer “check the gap” otherwise.
17. **Special forms**: an ogonek merged into ą ę, a ring touching A in Å — offer a variant instead of only listing them.
18. **Kerning with marks**: put new marks into the font's kerning logic (mark classes ignored per lookup) without changing existing pairs.
19. **Real ufo2ft in the page**, if it can run in Pyodide without native dependencies; until then the page uses its compile model, which the tests check against ufo2ft.
20. **DirectWrite.** Check the old `kern` → GPOS copy and mark positioning on Windows, which so far is a safeguard without direct confirmation.
21. **A language report for stores.** Export “supported languages, before and after” from CLDR for product pages.

## To sell it to studios

A review of 2026-12-20: what a studio would need before paying for the tool as a service. It is an assessment, not market research: no studio was asked and no prices of similar tools were checked.

**1. What a studio tries first, and trips over**
- **`.glyphs` sources** (item 7). Most studios work in Glyphs; exporting a UFO or a binary first is a barrier at the first step. Read `.glyphs`, give the result back as a Glyphs script.
- **A whole family** (items 10, 11): a “letter × style” view and “build all” with one report, for sources too. Studios process 10–40 styles, not one.
- **Results back into the source**: done for UFO, missing for Glyphs. Otherwise the tool is a patch on a finished file, redone at every build.
- **A project file**: shifts, axes and shapes are in the JSON, but the chosen marks and sources are lost on reload. One file a studio keeps in the font's repository.

**2. Completeness for the languages that pay**
- **Vietnamese in full**: the hook is drawn in the editor, but the horn (ơ ư) has no estimated anchors, and the stacks (ấ ầ ẩ ẫ) were not checked on Vietnamese as a whole. Done when the tool can say “Vietnamese works” after setting all 134 letters decomposed.
- **Editing points** in the shape editor (the hook from “?” comes out thin).
- **Variable fonts**: no drawn marks, no CFF2, slow with many masters (item 13).
- **Windows** (item 20): the old `kern` copy and mark positions are not confirmed in DirectWrite — “will it break in the client's Word?”.

**3. Trust — a studio will not hand over its font without it**
- **Privacy said precisely** (item 6): the page loads Python and HarfBuzz from a CDN; an offline build and a note on what is fetched from where.
- **Tests on open fonts**: a public corpus run over 300–500 Google Fonts with its result, synthetic fixtures instead of macOS fonts (tests, items 1 and 7).
- **Licences** (item 1): a licence for the code; a warning about the font's licence (OFL with Reserved Font Names, a commercial EULA).
- **Documentation in English** (item 22): REFERENCES and CHANGELOG are Russian only.

**4. The product: what makes people pay**
- **A model.** A licence for the offline build and the command line (per seat or per year; fonts never leave the studio) seems stronger than a hosted service with accounts (easier billing, but studios dislike uploading sources). Possibly free for OFL fonts and one style; paid: families, sources, `.glyphs`, the CI check.
- **`combs check` for a studio's CI** or as a fontbakery check: the build fails if decomposed text sets differently from the ready-made letters.
- **The language report for stores** (item 21): “57 languages → 61” goes straight onto a product page.
- **A showcase**: a landing page with before and after (Russian stress, Vietnamese, Mac file names), a sample font to try without one's own, a short video, a case study on the studio's own fonts.
- **Support**: where to write, versioned releases (item 4), a promise that the project format stays readable.

**Order:** `.glyphs` and the project file → Vietnamese in full (horn, point editing, check of every letter) → offline build, code licence, font licence warning → whole family and `combs check` → Windows and the Google Fonts run → language report, landing page, pricing. The first three are what a studio needs before it gets to paying; the rest turns a trial into a subscription.

## Ideas — who the tool is for

Not scheduled yet. A constraint behind several of them: most commercial font licences forbid modifying the font (general knowledge, not checked licence by licence — medium confidence), so people who set text in bought fonts often cannot use “fix the font” at all and need a way that leaves the font alone.

**For people who set text** (layout, editors, teachers, dictionary publishers)

- **Check my text.** Paste text, pick a font: the page marks what will break (a letter typed as letter + mark, a glyph missing, a stress mark that will land wrong) and offers to **fix the text instead of the font** — compose pairs into ready-made letters where Unicode has them (NFC). The font is not touched, so the licence is not an issue; for Mac file names and text from PDFs this is often enough. *Done:* a text box with a verdict per character and a “copy fixed text” button.
- **Typing stress marks.** A field where `+` or an apostrophe after a vowel becomes U+0301, previewed in the chosen font, ready to copy. For teachers and authors of textbooks and dictionaries.
- **A catalogue of open fonts.** Run the analysis over open fonts (e.g. Google Fonts) and publish a table: which set Russian stress, Vietnamese, Yoruba out of the box, and which would after a build. People find it by search, and it shows what the tool does. *Done:* a static page regenerated by a script.
- **Licence on load.** Read the licence fields of the font (name IDs 13/14) and say before the build: “OFL — allowed, rename it” or “commercial — check your licence”. Extends item 1 above, which covers only OFL Reserved Font Names.

**For type designers**

- **A font check without a build.** The analysis already sees inconsistencies in the font's own letters (Spile Soft: ĭ is 170 wide while the other i-letters are narrower). Turn it into a report: i-family widths that differ, an accent placed differently over one letter than over its neighbours, `.case` on some capitals and not others. Useful before every release, even when combining marks are not needed.
- **Results back into the source.** Anchors and marks written back into UFO, or into Glyphs by script (item 7), so the tool is a step of the design work, not a patch on a finished file.
- **A check for build pipelines.** `combs check` for GitHub Actions or as a fontbakery check: the build fails if decomposed text sets differently from the ready-made letters.
- **The language report for stores** (item 21) — move it up: it helps sales directly.

**For everyone**

- **The first 30 seconds.** Sample fonts to try without one's own; after loading, one line of verdict (“stress and Vietnamese break in this font”), details after.
- **A report by link, without the font.** The check result can be sent to a client or colleague; the font stays on the computer.

Suggested order: check my text → the font check for designers → the catalogue of open fonts.

## Ideas — anchor axis
- ~~**An axis per letter, moved by hand.**~~ *Done in 0.8.2:* the sheet draws the axis, it is dragged or moved with the arrows, top and bottom apart, stored in the shifts JSON (`tests/test_axis.py`). Left: the axis in the Anchors view and in the font check; an axis for a whole group (all round letters) by one drag.

## Ideas — the shape editor
- *Started in 0.8.2:* a mark from any glyph of the font (contours dropped, scaled, mirrored, flipped), drafts of the hook above, the shape kept in the shifts JSON (`tests/test_shapes.py`). Next: **editing points** — drag points and handles, add and delete points, move a contour, nudge with the arrows; the letter with the mark as a background; checks of the drawing (closed contours, direction, extremes, R-020). Then: weight compensation when a glyph is scaled down (the “?” at a third of its size gets thin strokes), drafts of the horn U+031B from the comma (needs estimated horn anchors first), `.case` forms of a drawn mark, and per-master shapes for a designspace.

## Ideas — tests

Not scheduled yet. The core is checked well (verification against the source, OTS, kerning, HarfBuzz and CoreText against ready-made letters, no added width, the separate stress, dotless, alternates and UFO tests). The gaps are what runs only on the author's Mac, the page itself, and fonts the suite has never seen. Suggested first: 1–3 together with CI (items 2–3 above).

1. **Synthetic fixtures instead of local fonts.** 5 of the 12 reference fonts (Trebuchet and its italic, Arial Narrow, kudry and one client font) exist only on the author's Mac and are skipped elsewhere; the calt cycle that hung the analysis is caught only by kudry. Small fonts built by a script, one per case: a cyclic calt, kerning only in the old `kern` table, no GPOS/GSUB/GDEF, marks already present. *Done:* every case runs in CI.
2. **The page in a headless browser (Playwright).** *Started in 0.8.2:* `tests/test_page.py` opens Golos, fixes it automatically and checks both results and the console. Left: Open Golos, build, compare with the terminal build (same glyph set, same shaped positions); no console errors; in English mode no Cyrillic on screen, in tooltips or in `combs-report.txt`; every interface string has an English entry. The Pyodide layer is not tested at all now.
3. **Time limits.** Analysis and build of every fixture under N seconds, else the test fails (the kudry hang ran for 13 minutes and was found by chance).
4. **Language promises.** When the tool says a language sets after the build, set all its CLDR exemplar letters decomposed and check each one, not only single letter + mark pairs.
5. **Variable fonts between masters.** At 5–10 random axis locations, decomposed text matches the ready-made letters and widths stay the same (so far done only for the dotless i on Spile Soft).
6. **Pixel comparison.** Rasterise decomposed and ready-made letters with FreeType and compare images: shaped positions do not prove that composites with offsets, flipped contours or hinting at small sizes look the same.
7. **A corpus run.** *Started in 0.8.2:* `scripts/corpus.py` over the 887 fonts of a Mac found 8 bugs (`tests/test_odd.py`). Left: run it on Google Fonts and on a schedule. E.g. 300 random Google Fonts weekly: no crash, and either verification passes or a clear refusal. This is how fonts like Spile Soft are found before users find them.
8. **Idempotence.** The built font run through the tool again: nothing added, nothing broken.
9. **Odd inputs.** Nearly 65 535 glyphs (no room for new ones), no glyph names (post format 3), TTC collections, a broken file, an empty GPOS: a clear message, never a crash.
10. **fontbakery / fontspector diff.** Run on the source and on the result: the result has no new failures.

## Documentation

22. **`docs/REFERENCES.md` in English** (the README already is), with the Russian version kept next to it.
23. **A short “how it works” page** with the images from the post series: decomposed text, ParaType's acute, ё, dotless i, masters, kerning, Safari, the vertical caron, Yoruba.
