"""Bake the Python core into the page: _template_alt.html -> combs-alt.html, a self-contained page
that opens by double click.

The core is the same package the terminal uses (core/combs/), so the page and combs.sh never drift
apart: its modules go into the page as one JSON object, file name -> text, and the page writes them
into Pyodide's file system before `import combs`. Run after any change to the core or the page.
combs.html is only a redirect to combs-alt.html, kept for old links.
"""
import hashlib
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(HERE, "core", "combs")

files = {}
for name in sorted(os.listdir(PKG)):
    if name.endswith(".py"):
        files["combs/" + name] = open(os.path.join(PKG, name), encoding="utf-8").read()
core = json.dumps(files, ensure_ascii=False).replace("</", "<\\/")
assert "</script" not in core

page = open(os.path.join(HERE, "_template_alt.html"), encoding="utf-8").read()
# which build a browser shows (the Diagnostics window): a hash of the template and the core, so the
# same sources always give the same page
build = hashlib.sha256((page + core).encode("utf-8")).hexdigest()[:8]
out = page.replace("/*CORE*/", core).replace("/*BUILD*/", build)
dst = os.path.join(HERE, "combs-alt.html")
open(dst, "w", encoding="utf-8").write(out)
print("→", dst, "%d KB, %d core modules, build %s" % (len(out) // 1024, len(files), build))
