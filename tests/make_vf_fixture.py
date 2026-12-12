"""Makes tests/fixtures/GolosText-VF-test.ttf: a variable test font (wght 400–700) built by varLib from
Golos Text Regular and Bold (SIL OFL 1.1). Not a real Golos VF: glyphs whose masters are incompatible
keep the Regular outline (varLib skips their variations), so some precomposed letters do not get
wider at 700 — the per-master check reports them as "width only", which is expected.

    python3 tests/make_vf_fixture.py
"""
import os

from fontTools import varLib
from fontTools.designspaceLib import AxisDescriptor, DesignSpaceDocument, SourceDescriptor
from fontTools.ttLib import TTFont

HERE = os.path.dirname(os.path.abspath(__file__))
ds = DesignSpaceDocument()
a = AxisDescriptor()
a.tag, a.name, a.minimum, a.default, a.maximum = "wght", "Weight", 400, 400, 700
ds.addAxis(a)
for w, n in ((400, "GolosText-Regular.ttf"), (700, "GolosText-Bold.ttf")):
    s = SourceDescriptor()
    s.path = os.path.join(HERE, "fixtures", n)
    s.font = TTFont(s.path)
    s.location = {"Weight": w}
    ds.addSource(s)
vf, _, _ = varLib.build(ds, exclude=["MVAR"])
dst = os.path.join(HERE, "fixtures", "GolosText-VF-test.ttf")
vf.save(dst)
print("→", dst, os.path.getsize(dst) // 1024, "KB")
