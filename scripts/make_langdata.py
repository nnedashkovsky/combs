"""Makes core/combs/langdata.py: the languages for the "by language" view, from Unicode CLDR — the same
source and version as our locale-compare-tool (https://nnedashkovsky.github.io/locale-compare-tool/).

  - which languages: locales whose effective coverage is "modern" (cldr-core/coverageLevels.json),
    one per language and script, without regional variants (en-GB, pt-PT have the same letters);
  - which letters: the main exemplar set (cldr-misc-full/main/<locale>/characters.json), lowercase in
    CLDR, uppercase added here; multi-letter clusters ({ch}, {gb}) are dropped unless they are a letter
    with marks ({ẹ́} in Yoruba has no ready-made letter in Unicode);
  - names: cldr-localenames-full, in English and Russian;
  - left out: languages with hundreds of ideographs (Chinese, Japanese, Korean: no combining marks),
    and a script-tagged locale with the same letters as the plain one (az-Latn = az).

    python3 scripts/make_langdata.py      (needs the internet; writes core/combs/langdata.py)
"""
import json
import os
import re
import unicodedata
import subprocess

CLDR = "49.0.0"
BASE = "https://raw.githubusercontent.com/unicode-org/cldr-json/%s/cldr-json/" % CLDR
HERE = os.path.dirname(os.path.abspath(__file__))
DST = os.path.join(HERE, "..", "core", "combs", "langdata.py")


def get(path):
    # curl, not urllib: the python.org build on macOS ships without root certificates
    out = subprocess.run(["curl", "-sSfL", "--max-time", "60", BASE + path], capture_output=True, check=True).stdout
    return json.loads(out.decode("utf-8"))


def parse_exemplar(raw):
    """CLDR UnicodeSet syntax as our locale-compare-tool reads it: [a-c ä {ch}]"""
    body = raw.strip()[1:-1]
    out = []
    for tok in re.findall(r"\{[^}]+\}|\\.|\S+", body):
        if tok.startswith("{"):
            out.append(tok[1:-1])
            continue
        tok = tok.replace("\\", "")
        # ranges like a-z inside a token; any other run of letters is one letter each
        i = 0
        while i < len(tok):
            if i + 2 < len(tok) and tok[i + 1] == "-":
                a, b = ord(tok[i]), ord(tok[i + 2])
                if 0 <= b - a <= 80:
                    out.extend(chr(c) for c in range(a, b + 1))
                    i += 3
                    continue
            # a letter followed by combining marks stays together
            j = i + 1
            while j < len(tok) and unicodedata.category(tok[j]).startswith("M"):
                j += 1
            out.append(tok[i:j])
            i = j
    return out


def letters(raw):
    keep = []
    for t in parse_exemplar(raw):
        nfd = unicodedata.normalize("NFD", t)
        base = [c for c in nfd if not unicodedata.category(c).startswith("M")]
        if len(base) != 1 or not unicodedata.category(base[0]).startswith("L"):
            continue  # digraphs and the like: not a mark question
        for v in (t, t.upper()):
            v = unicodedata.normalize("NFC", v)
            if len(unicodedata.normalize("NFD", v)) == len(nfd) and v not in keep:
                keep.append(v)
    return keep


cov = get("cldr-core/coverageLevels.json")["effectiveCoverageLevels"]
modern = sorted(loc for loc, lvl in cov.items() if lvl == "modern")
# one per language+script: drop regional variants (xx-YY, xx-Scrp-YY)
plain = [loc for loc in modern if not re.search(r"-([A-Z]{2}|\d{3})$", loc)]
names = {lang: get("cldr-localenames-full/main/%s/languages.json" % lang)["main"][lang]["localeDisplayNames"]["languages"]
         for lang in ("en", "ru")}
scripts = {lang: get("cldr-localenames-full/main/%s/scripts.json" % lang)["main"][lang]["localeDisplayNames"]["scripts"]
           for lang in ("en", "ru")}
langs = []
for loc in plain:
    try:
        ch = get("cldr-misc-full/main/%s/characters.json" % loc)["main"][loc]["characters"]["exemplarCharacters"]
    except Exception as e:  # noqa: BLE001
        print("skip", loc, e)
        continue
    code = loc.split("-")[0]
    sc = loc.split("-")[1] if "-" in loc else ""
    nm = {}
    for ui in ("en", "ru"):
        n = names[ui].get(loc)
        if not n:  # sr-Latn: "Serbian (Latin)"; zh-Hans already has a name of its own
            n = names[ui].get(code) or loc
            if sc:
                n += " (%s)" % scripts[ui].get(sc, sc)
        if False:
            n += " (%s)" % scripts[ui].get(sc, sc)
        nm[ui] = n
    ls = letters(ch)
    if len(ls) > 400:
        print("skip", loc, "— %d letters (ideographs: no combining marks)" % len(ls))
        continue
    lstr = " ".join(ls)
    twin = next((x["tag"] for x in langs if x["letters"] == lstr and x["tag"].split("-")[0] == code), None)
    if twin or code == "und":
        print("skip", loc, "— same letters as %s" % twin if twin else "— undetermined language")
        continue
    langs.append({"tag": loc, "en": nm["en"], "ru": nm["ru"], "letters": lstr})
    print(loc, nm["en"], len(ls))

with open(DST, "w", encoding="utf-8") as f:
    f.write('"""Languages for the "by language" view: Unicode CLDR %s, locales with modern coverage, main\n'
            'exemplar letters (both cases). Made by scripts/make_langdata.py — do not edit by hand.\n'
            'Derived from Unicode CLDR, Copyright © Unicode, Inc., Unicode License v3 (docs/licenses/CLDR-LICENSE.txt)."""\n\n' % CLDR)
    f.write("CLDR_VERSION = %r\n\n" % CLDR)
    f.write("LANGUAGES = [\n")
    for x in langs:
        f.write("    %s,\n" % json.dumps(x, ensure_ascii=False))
    f.write("]\n")
print("→", DST, len(langs), "languages")
