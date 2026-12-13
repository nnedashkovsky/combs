"""Bake the Python core into the page: _template_alt.html -> combs-alt.html, a self-contained page
that opens by double click.

The core is the same code the terminal uses (core/), so the page and combs.sh never drift apart.
Run after any change to the core or the page. combs.html is only a redirect to combs-alt.html,
kept for old links.
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))

core = open(os.path.join(HERE, "core", "combs.py"), encoding="utf-8").read()
assert "</script" not in core

page = open(os.path.join(HERE, "_template_alt.html"), encoding="utf-8").read()
out = page.replace("/*CORE*/", core)
dst = os.path.join(HERE, "combs-alt.html")
open(dst, "w", encoding="utf-8").write(out)
print("→", dst, "%d KB" % (len(out) // 1024))
