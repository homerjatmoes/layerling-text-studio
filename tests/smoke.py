# SPDX-License-Identifier: GPL-3.0-or-later
"""Builds every fixture design and writes a 3MF: run inside the image to check it works end to end."""
import glob
import os
import sys

sys.path.insert(0, os.environ.get("APP_DIR", "/app"))

from geometry import build  # noqa: E402
from lyl import Design, _step_triangles  # noqa: E402
from threemf import write_3mf  # noqa: E402
from typeface import FontRegistry  # noqa: E402

here = os.path.dirname(os.path.abspath(__file__))
tris = _step_triangles(open(os.path.join(here, "fixtures", "wire_shelf_tag.step"), "rb").read())
assert tris is not None and len(tris) > 100, "STEP tessellation failed"
print(f"STEP: {len(tris) // 3} triangles")

for path in sorted(glob.glob(os.path.join(here, "fixtures", "*.lyl"))):
    design = Design(open(path, "rb").read())
    bodies, notes, skipped = build(design.shapes, FontRegistry(design.fonts))
    assert bodies, f"{path}: no bodies"
    unread = [x for x in skipped if "could not be read" in x or "without data" in x]
    assert not unread, f"{path}: {unread}"
    data = write_3mf(bodies, title=os.path.basename(path))
    print(f"{os.path.basename(path)}: {len(bodies)} bodies, 3MF {len(data)} bytes")
print("smoke test passed")
