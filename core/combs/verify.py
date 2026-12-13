"""Reading the result back and checking it against the source."""
import io
import re
import json
import statistics
import unicodedata
from collections import Counter, defaultdict

from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables import otTables as ot
from fontTools.ttLib.tables._g_l_y_f import Glyph, GlyphCoordinates
from fontTools.ttLib.tables import ttProgram

from .i18n import *  # noqa: F401,F403
from .glyphs import *  # noqa: F401,F403


# tables this tool writes; head/hhea/maxp/loca are recalculated on save
TOUCHED = ["head", "hhea", "maxp", "OS/2", "hmtx", "loca", "glyf", "CFF ", "gvar", "HVAR", "cmap", "post", "GDEF", "GSUB", "GPOS",
           "vhea", "vmtx"]


DROPPED = ["DSIG", "hdmx", "LTSH"]


# per-glyph tables that would need an entry for every new glyph; refused rather than half-updated
DEPENDS_ON_GLYPH_COUNT = ["sbix", "kerx", "morx", "ankr", "Zapf"]


# hinting sources of Microsoft VTT: not used for rendering, so kept as they are, with a warning
VTT_SOURCES = ["TSI0", "TSI1", "TSI2", "TSI3", "TSI5", "TSIV", "TSIB", "TSIC", "TSID", "TSIJ", "TSIP", "TSIS"]


def verify_output(orig, out, plan, also_touched=()):
    a = TTFont(io.BytesIO(orig))
    b = TTFont(io.BytesIO(out))
    res = {"ok": True, "checks": []}

    def check(cond, text):
        res["checks"].append({"ok": bool(cond), "text": text})
        if not cond:
            res["ok"] = False

    oa, ob = a.getGlyphOrder(), b.getGlyphOrder()
    check(ob[:len(oa)] == oa, L("старые знаки на своих местах (%d)") % len(oa))
    if "glyf" in a:
        ra, rb = raw_glyphs(a), raw_glyphs(b)
        changed = [oa[i] for i in range(len(oa)) if i >= len(rb) or not same_glyph_bytes(ra[i], rb[i])]
    else:
        ca_, cb_ = a["CFF "].cff.topDictIndex[0].CharStrings, b["CFF "].cff.topDictIndex[0].CharStrings
        changed = [n for n in oa if ca_[n].bytecode != cb_[n].bytecode]
    check(not changed, L("старые знаки не изменились — байт в байт, с хинтами (%d)%s") % (
        len(oa), (L(": отличаются ") + ", ".join(changed[:10])) if changed else ""))
    check(all(a["hmtx"][n] == b["hmtx"][n] for n in oa), L("ширины и поля старых знаков не изменились"))
    if "gvar" in a:
        va, vb = a["gvar"].variations, b["gvar"].variations
        moved = [n for n in oa if va.get(n, []) != vb.get(n, [])]
        check(not moved, L("вариации старых знаков (gvar) не изменились%s") % ((": " + ", ".join(moved[:10])) if moved else ""))
    ca, cb = a.getBestCmap(), b.getBestCmap()
    check(all(cb.get(k) == v for k, v in ca.items()), L("старые юникоды на месте"))
    check(all(e["cp"] in cb for e in plan), L("новые юникоды на месте (%d)") % len(plan))
    check(all(b["hmtx"][cb[e["cp"]]][0] == 0 for e in plan if not e.get("attach")), L("у новых меток ширина 0"))
    check(b["head"].flags == a["head"].flags, L("head.flags как в исходнике"))
    if "name" in also_touched:
        ra_, rb_ = round(a["head"].fontRevision, 3), round(b["head"].fontRevision, 3)
        check(round(rb_ - ra_, 3) == 0.001, L("версия шрифта: %.3f → %.3f") % (ra_, rb_))
    untouched = [t for t in a.reader.keys() if t not in TOUCHED and t not in DROPPED and t not in also_touched]
    differ = [t for t in untouched if t in b.reader.keys() and a.reader[t] != b.reader[t]]
    gone = [t for t in untouched if t not in b.reader.keys()]
    check(not differ and not gone, L("остальные таблицы скопированы байт в байт (%s)%s") % (
        ", ".join(t.strip() for t in sorted(untouched)),
        (L(": отличаются ") + ", ".join(differ + gone)) if differ or gone else ""))
    return res
