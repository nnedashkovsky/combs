"""Bake the Python core into the page templates: _template.html -> combs.html and
_template_alt.html -> combs-alt.html, each a self-contained page that opens by double click.

The core is the same file the terminal uses (core/combs.py), so the page and combs.sh never drift
apart. Run after any change to the core or the page.
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))

core = open(os.path.join(HERE, "core", "combs.py"), encoding="utf-8").read()
assert "</script" not in core

# two pages on one core: the studio page and the workspace page in the design of the diacritic-web prototype
for template, name in (("_template.html", "combs.html"), ("_template_alt.html", "combs-alt.html")):
    page = open(os.path.join(HERE, template), encoding="utf-8").read()
    out = page.replace("/*CORE*/", core)
    dst = os.path.join(HERE, name)
    open(dst, "w", encoding="utf-8").write(out)
    print("→", dst, "%d KB" % (len(out) // 1024))
