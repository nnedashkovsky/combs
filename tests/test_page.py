"""The page itself, in a headless browser: Python starts, a font opens, "Fix automatically" builds it
and both checks pass, the axis of o on the sheet can be dragged, a hook above is made in the shape
editor from "?", the how-to-use cards open and lead to their step, nothing goes to the console as an error.

The terminal tests check the core; this one checks the layer around it that only the browser runs
(Pyodide, HarfBuzz in JavaScript, the page's own code). It once mattered: GitHub Pages served the page
as an empty file while the commit was fine.

    python3 tests/test_page.py                 # the page from this folder, served locally
    python3 tests/test_page.py https://…/combs-alt.html [version]   # the live page

Needs Playwright (pip install playwright; playwright install chromium) and the network: Pyodide and
harfbuzzjs come from a CDN. Locally it can use the installed Chrome: COMBS_BROWSER=chrome.
"""
import functools
import http.server
import os
import re
import sys
import threading

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
FONT = os.path.join(HERE, "fixtures", "GolosText-Regular.ttf")
fails = []


def check(ok, text):
    print(("✓ " if ok else "✗ ") + text)
    if not ok:
        fails.append(text)


def version():
    src = open(os.path.join(ROOT, "core", "combs", "catalog.py"), encoding="utf-8").read()
    return re.search(r'VERSION = "([^"]+)"', src).group(1)


def serve():
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    handler = functools.partial(Quiet, directory=ROOT)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d/combs-alt.html" % srv.server_address[1]


def main():
    srv = None
    if len(sys.argv) > 1:
        url = sys.argv[1]
        want = sys.argv[2] if len(sys.argv) > 2 else version()
    else:
        srv, url = serve()
        want = version()
    print("—", url)
    errors = []
    with sync_playwright() as p:
        kw = {"channel": os.environ["COMBS_BROWSER"]} if os.environ.get("COMBS_BROWSER") else {}
        browser = p.chromium.launch(**kw)
        page = browser.new_context(accept_downloads=True, locale="en-US").new_page()
        page.on("pageerror", lambda e: errors.append("page: " + str(e)))
        page.on("console", lambda m: m.type == "error" and errors.append("console: " + m.text))
        r = page.goto(url)
        body = page.content()
        check(r is not None and r.ok and len(body) > 100_000, "page served: HTTP %s, %d KB" % (
            r.status if r else "—", len(body) // 1024))
        page.click("text=EN")
        page.wait_for_selector("#pyProg.done", state="attached", timeout=240_000)
        engine = page.inner_text("#engine").strip()
        check(engine == "combs " + want, "Python and the core started: %s (want combs %s)" % (engine, want))

        inp = page.locator("#fontFile")
        inp.set_input_files(FONT)
        page.get_by_text("Fix automatically", exact=True).last.wait_for(timeout=120_000)
        check(True, "Golos Text analysed")
        page.get_by_text("Fix automatically", exact=True).last.click()
        page.get_by_text(re.compile(r"before\s*→\s*after", re.I)).first.wait_for(timeout=240_000)
        text = page.inner_text("main")
        check(re.search(r"check against the source\s+passed", text, re.I) is not None,
              "check against the source passed")
        check(re.search(r"typesetting checked\s+all fine", text, re.I) is not None,
              "typesetting checked in HarfBuzz: all fine")
        m = re.search(r"Comb marks that work\s+(\d+)\s+→\s+(\d+)", text)
        check(bool(m) and int(m.group(2)) > int(m.group(1)), "marks that work: %s" % (
            "%s → %s" % m.groups() if m else "line not found"))
        # diagnostics: the build of the page and what "Add font" handed over
        page.click("#diagOpen")
        page.locator("#diag").wait_for(state="visible", timeout=10_000)
        diag = page.inner_text("#diagText")
        check(re.search(r"page build [0-9a-f]{8}", diag) is not None and "GolosText-Regular.ttf" in diag and "(TrueType)" in diag,
              "diagnostics: the page build and the file “Add font” got (%s)" % diag.splitlines()[0])
        page.click("#diagClose")

        # the sheet: drag the axis of o, every estimated mark above it follows (a rule appears)
        page.click('nav button[data-view="proof"]')
        cell = page.locator('#proofGrid .pcell[data-cp="111"]')
        cell.wait_for(timeout=60_000)
        # in the middle of the sheet's own scroll area, clear of the pinned header
        cell.evaluate("c => c.scrollIntoView({block: 'center'})")
        page.wait_for_timeout(300)
        line = cell.locator(".axis").bounding_box()
        check(line is not None, "sheet: the axis of o is drawn")
        if line:
            x, y = line["x"] + line["width"] / 2, line["y"] + line["height"] / 2
            hit = page.evaluate("([x, y]) => { const e = document.elementFromPoint(x, y); return e && e.getAttribute('class'); }", [x, y])
            check(hit == "axis-hit", "sheet: the axis of o is under the pointer (%s)" % hit)
            page.mouse.move(x, y)
            page.mouse.down()
            page.mouse.move(x + 3, y, steps=3)
            page.mouse.up()
            page.wait_for_function("document.querySelector('#rules').innerText.includes('axis above')", timeout=30_000)
            rules = page.inner_text("#rules")
            check(re.search(r"axis above · o · →\d+", rules) is not None, "sheet: dragging the axis of o adds a rule (%s)" % rules.splitlines()[0])
        # the shape editor: Golos has no hook above; take "?", drop its dot, use it
        page.click('nav button[data-view="glyphs"]')
        page.click('#tabs .tab[data-filter="all"]')
        page.click('.glyph-cell[data-cp="777"]')
        page.click("#editShape")
        page.locator("#shapeEd").wait_for(state="visible", timeout=30_000)
        page.locator("#edQuick button", has_text=re.compile(r"^\?$")).click()
        page.wait_for_function("document.querySelectorAll('#edCanvas path').length === 2", timeout=30_000)
        low = page.evaluate("""() => { const ps = [...document.querySelectorAll('#edCanvas path')];
            return ps.indexOf(ps.reduce((a, p) => p.getBoundingClientRect().bottom > a.getBoundingClientRect().bottom ? p : a)); }""")
        page.locator("#edCanvas path").nth(low).click()
        page.wait_for_function("document.querySelectorAll('#edCanvas path.off').length === 1", timeout=30_000)
        page.wait_for_function("document.querySelectorAll('#edPrev path').length > 2", timeout=60_000)
        check(True, "editor: the dot of ? dropped, the hook shown on letters")
        page.click("#edUse")
        page.wait_for_function("document.querySelector('#inspector').innerText.includes('drawn by hand')", timeout=60_000)
        insp = page.inner_text("#inspector")
        m = re.search(r"(\d+) estimated", insp)
        check(bool(m) and int(m.group(1)) > 100, "editor: the hook is drawn by hand, %s letters get it" % (m.group(1) if m else "no"))
        # how to use: cards open with a click, "Go there" leads to the step
        page.click("#guideOpen")
        page.locator("#guide").wait_for(state="visible", timeout=10_000)
        cards = page.locator("#guideCards .guide-card")
        check(cards.count() == 8 and page.locator("#guideCards .guide-card.g-term").count() == 1,
              "guide: 7 steps and the terminal apart (%d cards)" % cards.count())
        cards.nth(4).click()
        check("open" in (cards.nth(4).get_attribute("class") or ""), "guide: the Sheet card opens with a click")
        page.locator("#guideCards .guide-card.open .g-go").click()
        page.wait_for_function("!document.querySelector('#view-proof').classList.contains('hidden')", timeout=30_000)
        check(not page.locator("#guide").is_visible(), "guide: “Go there” opens the sheet")
        browser.close()
    check(not errors, "no errors in the console" + ("" if not errors else ": " + "; ".join(errors[:5])))
    if srv:
        srv.shutdown()
    print("\nвсё в порядке" if not fails else "\nОШИБКИ: %d" % len(fails))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
