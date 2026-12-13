# Roadmap

What to improve next, in order. Each item says why and what “done” looks like. Status as of 0.8.1 (2026-12-14).

## Now — trust and basics

1. **A licence for the code.** For now `LICENSE` says the code is published for reference only, as is, without warranty, and lists the third-party licences (CLDR data, OFL test fonts). Later: choose a licence that lets others reuse the code (MIT, Apache-2.0, or PolyForm Noncommercial if commercial use should stay closed). Also: warn in the tool when a processed font is OFL with Reserved Font Names, since a modified copy must be renamed before it is distributed. *Done:* a chosen licence in `LICENSE`, and the warning in the export report.
2. **Tests on every push (CI).** The suite runs only on the author's Mac. A GitHub Actions job runs what does not need macOS or system fonts: the Golos and PT Sans fixtures, `test_ru_stress`, `test_dotless`, `test_ufo` with ufo2ft. *Done:* a green check on every commit; a failing push is visible before Pages updates.
3. **A deploy check for the page.** GitHub Pages once served `combs-alt.html` as an empty file (a white screen for users) although the commit was fine. A post-deploy step fetches the live page and fails if it is empty or its version differs from the commit. *Done:* the CI job above checks the live size and the version string.
4. **Releases.** Tag versions (`v0.8.1`…), GitHub Releases with the CHANGELOG entry, an English repository description. *Done:* each version is a release one can link to and download.
5. **Words for people (from the review).** Jargon without explanation: anchors, mkmk, ccmp, “extend”. A short glossary on hover (“?” next to each term) and plainer wording in the Overview and the report. *Done:* every term on screen has a one-line explanation; a reviewer outside type design can follow the Overview.
6. **Privacy, said precisely (from the review).** “Your font never leaves your computer” is true, but the page loads Python and HarfBuzz from a CDN. Say what is loaded and from where, and offer an offline build (everything in one folder) for the studio. *Done:* an “Offline” download and a note on what the page fetches.

## Next — sources and families

7. **`.glyphs` sources.** Read `.glyphs` (glyphsLib) the way UFO is read; write the result as a Glyphs script that adds the glyphs and anchors in the open file (Glyphs 4 files cannot be written through glyphsLib). *Done:* a `.glyphs` file in, a script out that reproduces the UFO result in Glyphs, tested on a fixture.
8. **Sparse masters and designspace details.** Masters in separate UFO layers, `avar`/axis maps, rules. *Done:* a sparse-master designspace builds and ufo2ft compiles a variable font from the copy.
9. **Glyphs that do not export.** `public.skipExportGlyphs`: such glyphs must be neither letters nor shape sources. *Done:* a fixture with a non-exported component, the tool ignores it.
10. **A family view.** One table “letter × style” of anchor positions and states, so the style that breaks the row is visible; empty cells for letters missing in some styles. *Done:* the sheet can show all open styles side by side.
11. **Batch for sources.** `batch` and “Build all” for UFO and designspace, with the same report. *Done:* a folder of UFOs in, a folder of copies and one report out.

## Later — formats and finer quality

12. **Variable OTF (CFF2) and CID-keyed OTF.**
13. **Variable TTF: marks of modified shape** (deltas from the source outlines) **and mkmk per master.**
14. **CFF hints for new marks.**
15. **Collisions by outline**, not by bounding box: “the mark touches the letter” only when outlines really intersect; a softer “check the gap” otherwise.
16. **Special forms**: an ogonek merged into ą ę, a ring touching A in Å — offer a variant instead of only listing them.
17. **Kerning with marks**: put new marks into the font's kerning logic (mark classes ignored per lookup) without changing existing pairs.
18. **Real ufo2ft in the page**, if it can run in Pyodide without native dependencies; until then the page uses its compile model, which the tests check against ufo2ft.
19. **DirectWrite.** Check the old `kern` → GPOS copy and mark positioning on Windows, which so far is a safeguard without direct confirmation.
20. **A language report for stores.** Export “supported languages, before and after” from CLDR for product pages.

## Documentation

21. **`docs/REFERENCES.md` in English** (the README already is), with the Russian version kept next to it.
22. **A short “how it works” page** with the images from the post series: decomposed text, ParaType's acute, ё, dotless i, masters, kerning, Safari, the vertical caron, Yoruba.
