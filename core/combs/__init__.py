"""Combining marks for a finished static TrueType font.

The tool takes a TTF that has accented letters but no combining marks (U+0300…) and adds them so that
decomposed text (macOS file names, text copied from PDFs, Vietnamese typed with combining keyboards)
renders the way the font's own precomposed letters do.

Why it is built this way
------------------------
* The font's own precomposed letters are the ground truth. `é` already says what the acute looks like
  and where it sits over `e`. So the mark's outline is *extracted*: the contours of `é` minus the
  contours of `e` (after finding the offset at which `e` sits inside `é`). Works the same for
  composite and for outline-drawn letters, because composites are decomposed first. The anchors are
  measured from the same match, which is why decomposed text reproduces the precomposed letters
  exactly, unit for unit.
* A mark may look different over capitals or over Cyrillic letters (`й` often has its own breve).
  Shapes are grouped per context (script x case); a context whose shape differs from the Latin
  lowercase one gets its own glyph (`.case`, `.cy`, ...) and a contextual substitution in `ccmp`.
* Every mark has its own mark class in GPOS, so each base can carry a different anchor per mark.
  That costs a little size and buys exactness: a font that puts the acute 20 units further right
  than the grave keeps doing so.
* Bases without a precomposed letter for a mark get *estimated* anchors: the centre of the top (or
  bottom) zone of the ink plus the median offset the font itself uses for that mark and case. The
  report says which anchors are measured and which are estimated.
* "As is" means the contours are copied without changing a point (extracted, a spacing accent, the
  dot of `i`, the same shape moved under the letter). "Modified" means a new shape made from the
  font's own parts (mirror, flip, doubled, scaled). The second group is off by default.
* Existing tables are extended, never rebuilt: new glyphs go to the end of the glyph order, so no
  glyph id changes; new lookups are appended; features get our lookups added in every script and
  language system the font already has. Tables that list every glyph and cannot be extended cheaply
  (hdmx, LTSH) are dropped, as is DSIG, which any change invalidates.

The module is pure fontTools so it runs both in the terminal and in the browser under Pyodide.

The code lives in modules, lowest first: i18n, catalog, geometry, analysis, variable, layout, glyphs, verify, build, views, ufo.
Every public name is re-exported here, so callers keep writing combs.build(...)."""
from .i18n import *  # noqa: F401,F403
from .catalog import *  # noqa: F401,F403
from .geometry import *  # noqa: F401,F403
from .analysis import *  # noqa: F401,F403
from .variable import *  # noqa: F401,F403
from .layout import *  # noqa: F401,F403
from .glyphs import *  # noqa: F401,F403
from .verify import *  # noqa: F401,F403
from .build import *  # noqa: F401,F403
from .views import *  # noqa: F401,F403
from .ufo import *  # noqa: F401,F403
from .catalog import _RU_VOWELS  # noqa: F401
from . import i18n as _i18n


def set_lang(lang):
    """ru or en, for the strings the core returns."""
    _i18n.LANG = lang
