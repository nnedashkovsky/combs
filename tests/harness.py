"""Checks a built font against its source by shaping with HarfBuzz.

* marks: every precomposed letter of the source is compared with "base + mark" shaped through the new
  GPOS. The precomposed letters are removed from the cmap of a test copy first, otherwise HarfBuzz would
  quietly recompose the sequence and the marks would never be used.
* kern: for every pair of the old `kern` table, the position of the second glyph before and after.
  Positions, not advances: HarfBuzz splits an old-table pair between the two glyphs.
* old marks: letter + mark that already existed in the source shape exactly as before.
* CoreText (macOS only): the same letter + mark sequences set by CoreText, the engine of Safari, Pages
  and other Mac apps, must give the same glyphs and positions as HarfBuzz; pairs of the old `kern`
  table must sit where CoreText put them in the source.
"""

import io
import unicodedata

import uharfbuzz as hb
from fontTools.pens.recordingPen import DecomposingRecordingPen, RecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont


class _Pen(DecomposingRecordingPen):
    skipMissingComponents = True


def shape(data, text):
    font = hb.Font(hb.Face(data))
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(font, buf, {})
    return buf.glyph_infos, buf.glyph_positions


def ink(data, tt, text):
    infos, poss = shape(data, text)
    gs = tt.getGlyphSet()
    order = tt.getGlyphOrder()
    pen = RecordingPen()
    x = 0
    for info, pos in zip(infos, poss):
        n = order[info.codepoint]
        dp = _Pen(gs)
        gs[n].draw(dp)
        dp.replay(TransformPen(pen, (1, 0, 0, 1, x + pos.x_offset, pos.y_offset)))
        x += pos.x_advance
    rec = sorted((op, tuple(None if p is None else (round(p[0]), round(p[1])) for p in a)) for op, a in pen.value)
    return rec, x


def positions(data, text):
    infos, poss = shape(data, text)
    x, out = 0, []
    for info, p in zip(infos, poss):
        out.append((info.codepoint, x + p.x_offset, p.y_offset))
        x += p.x_advance
    return out + [x]


def deviation(a, b):
    if len(a) != len(b) or any(x[0] != y[0] or len(x[1]) != len(y[1]) for x, y in zip(a, b)):
        return None
    return max([0] + [max(abs(p[0] - q[0]), abs(p[1] - q[1])) for x, y in zip(a, b) for p, q in zip(x[1], y[1])
                      if p is not None and q is not None])


def stripped(out_bytes):
    """A copy of the built font without precomposed letters in the cmap: otherwise the shaper picks
    the ready-made á for a + ◌́ and the marks are never used (both HarfBuzz and CoreText do this)."""
    t = TTFont(io.BytesIO(out_bytes))
    cm = t.getBestCmap()
    pre = []
    for cp in cm:
        d = unicodedata.normalize("NFD", chr(cp))
        if len(d) > 1 and 0x300 <= ord(d[-1]) <= 0x36F:
            pre.append(cp)
    for sub in t["cmap"].tables:
        for cp in pre:
            sub.cmap.pop(cp, None)
    b = io.BytesIO()
    t.save(b)
    return b.getvalue(), pre


def marks_vs_precomposed(src_bytes, out_bytes):
    src = TTFont(io.BytesIO(src_bytes))
    t = TTFont(io.BytesIO(out_bytes))
    cm = t.getBestCmap()
    pre = []
    for cp in cm:
        d = unicodedata.normalize("NFD", chr(cp))
        if len(d) > 1 and 0x300 <= ord(d[-1]) <= 0x36F:
            pre.append(cp)
    for sub in t["cmap"].tables:
        for cp in pre:
            sub.cmap.pop(cp, None)
    b = io.BytesIO()
    t.save(b)
    td = b.getvalue()
    tt = TTFont(io.BytesIO(td))
    tcm = tt.getBestCmap()
    res = {"exact": [], "near": [], "width_only": [], "differ": [], "untestable": []}
    for cp in sorted(pre):
        d = unicodedata.normalize("NFD", chr(cp))
        if not all(ord(c) in tcm for c in d):
            res["untestable"].append(chr(cp))
            continue
        a, wa = ink(src_bytes, src, chr(cp))
        c, wc = ink(td, tt, d)
        if a == c:
            (res["exact"] if wa == wc else res["width_only"]).append(chr(cp))
            continue
        dev = deviation(a, c) if wa == wc else None
        (res["near"] if dev is not None and dev <= 2 else res["differ"]).append(chr(cp))
    return {k: "".join(v) for k, v in res.items()}


def kern_pairs_kept(src_bytes, out_bytes):
    t = TTFont(io.BytesIO(src_bytes))
    if "kern" not in t:
        return {"pairs": 0, "moved": ""}
    rev = {}
    for cp, n in sorted(t.getBestCmap().items()):
        rev.setdefault(n, cp)
    pairs = [k for st in t["kern"].kernTables if hasattr(st, "kernTable") for k in st.kernTable
             if k[0] in rev and k[1] in rev]
    moved = []
    for l, r in pairs:
        s = chr(rev[l]) + chr(rev[r])
        if positions(src_bytes, s)[:2] != positions(out_bytes, s)[:2]:
            moved.append(s)
    return {"pairs": len(pairs), "moved": " ".join(moved[:20])}


def old_marks_kept(src_bytes, out_bytes):
    """Only pairs the source already positioned: a mark the tool attaches, or attaches to more
    letters ("extend"), is meant to move where it used to stay put."""
    from core.combs import attached_marks
    t = TTFont(io.BytesIO(src_bytes))
    cm = t.getBestCmap()
    att = attached_marks(t)
    marks = [cp for cp in cm if 0x300 <= cp <= 0x36F and cm[cp] in att]
    bases = [cp for cp in cm if unicodedata.category(chr(cp)) in ("Lu", "Ll") and cp < 0x500]
    moved = []
    checked = 0
    for m in marks:
        for b in bases:
            s = chr(b) + chr(m)
            _, poss = shape(src_bytes, s)
            if len(poss) > 1 and all(p.x_offset == 0 and p.y_offset == 0 for p in poss[1:]):
                continue  # the source left this mark loose on this letter
            checked += 1
            if positions(src_bytes, s) != positions(out_bytes, s):
                moved.append(s)
    return {"checked": checked, "moved": " ".join(moved[:20])}


def ots_ok(out_bytes):
    import os
    import tempfile
    import ots
    with tempfile.NamedTemporaryFile(suffix=".ttf", delete=False) as fh:
        fh.write(out_bytes)
        p = fh.name
    try:
        r = ots.sanitize(p, capture_output=True)
        return r.returncode == 0, r.stderr.decode(errors="replace")[:300]
    finally:
        os.unlink(p)


# ---------------------------------------------------------------------------------------------
# CoreText
# ---------------------------------------------------------------------------------------------

def ct_tool():
    """Path of the compiled CoreText shaper, built from ctshape.swift when missing or older; None
    off macOS or without swiftc."""
    import os
    import shutil
    import subprocess
    import sys
    if sys.platform != "darwin" or not shutil.which("swiftc") or os.environ.get("COMBS_NO_CORETEXT"):
        return None  # COMBS_NO_CORETEXT=1: run as on Linux CI
    here = os.path.dirname(os.path.abspath(__file__))
    src = os.path.join(here, "ctshape.swift")
    exe = os.path.join(here, ".build", "ctshape")
    if not os.path.exists(exe) or os.path.getmtime(exe) < os.path.getmtime(src):
        os.makedirs(os.path.dirname(exe), exist_ok=True)
        r = subprocess.run(["swiftc", "-O", src, "-o", exe], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError("ctshape не собрался: " + r.stderr[-500:])
    return exe


def ct_shape(data, texts):
    import json
    import os
    import subprocess
    import tempfile
    exe = ct_tool()
    with tempfile.NamedTemporaryFile(suffix=".ttf", delete=False) as fh:
        fh.write(data)
        p = fh.name
    try:
        r = subprocess.run([exe], input=json.dumps({"font": p, "texts": texts}).encode(), capture_output=True)
        if r.returncode:
            raise RuntimeError("ctshape: " + r.stderr.decode(errors="replace"))
        return json.loads(r.stdout)
    finally:
        os.unlink(p)


def hb_glyphs(data, text):
    infos, poss = shape(data, text)
    x, g, xs, ys = 0, [], [], []
    for info, p in zip(infos, poss):
        g.append(info.codepoint)
        xs.append(x + p.x_offset)
        ys.append(p.y_offset)
        x += p.x_advance
    return g, xs, ys, x


def ct_samples(td):
    """What to compare: every precomposed letter of the font spelled out, plus letters without a
    ready-made form under every combining mark the font has (b́, ӣ…)."""
    tt = TTFont(io.BytesIO(td))
    cm = tt.getBestCmap()
    out = []
    marks = [cp for cp in cm if 0x300 <= cp <= 0x36F]
    for cp in range(0xC0, 0x1FFF):
        d = unicodedata.normalize("NFD", chr(cp))
        # a letter under the marks (΅ = ¨ + ́ and U+0344 have none: not what the tool positions)
        if len(d) > 1 and unicodedata.category(d[0]).startswith("L") and all(ord(c) in cm for c in d) \
                and 0x300 <= ord(d[-1]) <= 0x36F:
            out.append(d)
    bases = [c for c in "abdhknoxyAHKOBDабвиБИ" if ord(c) in cm]
    for m in marks:
        for b in bases:
            seq = b + chr(m)
            if seq not in out:
                out.append(seq)
    return out


def coretext_vs_harfbuzz(out_bytes, tol=1.0):
    """Letter + mark sequences: CoreText and HarfBuzz must pick the same glyphs (ccmp: .case, dotless i)
    and put them in the same place (GPOS mark/mkmk), within tol units (CoreText works in floats)."""
    if not ct_tool():
        return None
    td, _ = stripped(out_bytes)
    texts = ct_samples(td)
    ct = ct_shape(td, texts)
    res = {"checked": len(texts), "same": 0, "differ": [], "glyphs": [], "fallback": [], "unattached": []}
    for text, c in zip(texts, ct):
        g, xs, ys, adv = hb_glyphs(td, text)
        _, poss = shape(td, text)
        loose = len(poss) > 1 and all(p.x_offset == 0 and p.y_offset == 0 for p in poss[1:])
        if c["fallback"]:
            res["fallback"].append(text)
        elif c["g"] != g:
            res["glyphs"].append(text)
        elif max([abs(a - b) for a, b in zip(c["x"], xs)] + [abs(a - b) for a, b in zip(c["y"], ys)] + [abs(c["adv"] - adv)]) > tol:
            # GPOS does not attach the mark to this letter at all (not in source, not by the tool):
            # HarfBuzz leaves it where it is, CoreText guesses a place. A gap of the font, not of the engines
            (res["unattached"] if loose else res["differ"]).append(text)
        else:
            res["same"] += 1
    return {k: (" ".join(v) if isinstance(v, list) else v) for k, v in res.items()}


def wide_marks(td, texts, full):
    """Letter + mark sequences whose width is not the letter's own: the mark adds width of its own.
    The letter's own width is that of the ready-made letter in the full font (full: td before
    stripped()) when it has one (Arial Narrow: ì í are 467 wide like ı, narrower than i), else that
    of the base letter. HarfBuzz, and CoreText when it is there."""
    cm = TTFont(io.BytesIO(full)).getBestCmap()
    # i j і ј lose their dot under a top mark: with no ready-made form (ǐ, ḯ) the letter is as wide as
    # the font's ready-made í ì î ï (the tool sets dotless i to that width on purpose)
    dotted = {}
    for cp in sorted(cm):
        d = unicodedata.normalize("NFD", chr(cp))
        if len(d) == 2 and d[0] in "ijіј" and unicodedata.combining(d[1]) == 230:
            dotted.setdefault(d[0], chr(cp))

    def ref(t):
        c = unicodedata.normalize("NFC", t)
        if len(c) == 1 and ord(c) in cm:
            return full, c
        if t[0] in dotted and len(t) > 1 and unicodedata.combining(t[1]) == 230:
            return full, dotted[t[0]]
        return td, t[0]
    refs = [ref(t) for t in texts]
    ct = ct_shape(td, texts + [t[0] for t in texts]) if ct_tool() else None
    out = set()
    for i, t in enumerate(texts):
        if hb_glyphs(td, t)[3] != hb_glyphs(*refs[i])[3]:
            out.add(t)
        if ct and abs(ct[i]["adv"] - ct[len(texts) + i]["adv"]) > 1.0:
            out.add(t)
    return out


def marks_add_width(src_bytes, out_bytes):
    """A mark must not widen its letter where it did not in the source. PT Sans: the capital acute
    uniF401 has a width of 2; with no GDEF the engines zeroed it, a GDEF made without it in the Mark
    class let the 2 units show (А́ 585 → 587)."""
    td, _ = stripped(out_bytes)
    ts, _ = stripped(src_bytes)
    texts = ct_samples(td)
    new = wide_marks(td, texts, out_bytes) - wide_marks(ts, texts, src_bytes)
    return {"checked": len(texts), "wider": " ".join(t for t in texts if t in new)}


def coretext_kern_kept(src_bytes, out_bytes, tol=1.0):
    """Pairs of the old `kern` table: CoreText must place the second glyph where it did in the source,
    also after a GPOS appeared in the font."""
    if not ct_tool():
        return None
    t = TTFont(io.BytesIO(src_bytes))
    if "kern" not in t:
        return {"pairs": 0, "moved": ""}
    rev = {}
    for cp, n in sorted(t.getBestCmap().items()):
        rev.setdefault(n, cp)
    texts = [chr(rev[l]) + chr(rev[r]) for st in t["kern"].kernTables if hasattr(st, "kernTable")
             for l, r in st.kernTable if l in rev and r in rev]
    a = ct_shape(src_bytes, texts)
    b = ct_shape(out_bytes, texts)
    # whole runs compared: a pair can come out as one glyph (a ligature) in both
    moved = [s for s, p, q in zip(texts, a, b)
             if p["g"] != q["g"] or max([abs(u - v) for u, v in zip(p["x"], q["x"])] + [abs(p["adv"] - q["adv"])]) > tol]
    return {"pairs": len(texts), "moved": " ".join(moved[:20])}


def per_master(src_bytes, out_bytes):
    """Variable font: the same comparison with precomposed letters, and CoreText, on static instances
    of source and result at every master. None for a static font."""
    from fontTools.varLib import instancer
    from core import combs
    t = TTFont(io.BytesIO(src_bytes))
    if "fvar" not in t:
        return None
    res = {}
    for loc in combs.var_masters(t):
        user = combs.to_user(t, loc)
        label = ",".join("%s=%g" % kv for kv in sorted(user.items()))

        def inst(d):
            f = TTFont(io.BytesIO(d))
            i = instancer.instantiateVariableFont(f, user)
            b = io.BytesIO()
            i.save(b)
            return b.getvalue()
        a, b = inst(src_bytes), inst(out_bytes)
        m = marks_vs_precomposed(a, b)
        m["ct"] = coretext_vs_harfbuzz(b)
        res[label] = m
    return res
