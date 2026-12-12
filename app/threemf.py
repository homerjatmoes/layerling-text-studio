# SPDX-License-Identifier: AGPL-3.0-only
# Parts of this file are ported from Layerling (https://github.com/henmedia/layerling),
# Copyright Layerling contributors, licensed AGPL-3.0-only. See LICENSES/AGPL-3.0.txt.
"""
3MF writer, laid out the way Layerling writes its own 3MF (threemfExport.ts).

Every body is an object of its own with its name and colour. Colours go in twice: a
core `basematerials` group (for readers that only know the core spec) and one Materials
extension `m:colorgroup` per colour, which Bambu Studio and OrcaSlicer read as one
filament per group, in order. Each object points at the group of its colour, so in the
slicer every colour arrives as its own filament slot. Millimetres, Z-up.
"""
from __future__ import annotations

import io
import zipfile
from xml.sax.saxutils import escape

import numpy as np

CORE_NS = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
MATERIAL_NS = "http://schemas.microsoft.com/3dmanufacturing/material/2015/02"
MODEL_REL = "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>
</Types>
"""

RELS = f"""<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Target="/3D/3dmodel.model" Id="rel0" Type="{MODEL_REL}"/>
</Relationships>
"""


def _xml(text: str) -> str:
    cleaned = "".join(ch for ch in text if ch in "\t\n\r" or ord(ch) >= 0x20)
    return escape(cleaned, {'"': "&quot;"})


def _coord(values: np.ndarray) -> list[str]:
    rounded = np.round(values, 6) + 0.0  # +0.0 turns -0 into 0
    return [format(v, ".6f").rstrip("0").rstrip(".") or "0" for v in rounded]


def write_3mf(bodies, title: str = "", color_order: list[str] | None = None) -> bytes:
    bodies = [b for b in bodies if len(b.soup.faces)]
    if not bodies:
        raise ValueError("Nothing to export: the design has no printable bodies")
    found = list(dict.fromkeys(b.color.upper() for b in bodies))
    ordered = [c for c in dict.fromkeys((c.upper() for c in (color_order or []))) if c in found]
    colors = ordered + [c for c in found if c not in ordered]
    group_id = lambda index: len(bodies) + 2 + index

    out = io.StringIO()
    out.write(f'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" xmlns="{CORE_NS}" xmlns:m="{MATERIAL_NS}">\n')
    if title.strip():
        out.write(f'  <metadata name="Title">{_xml(title.strip())}</metadata>\n')
    out.write('  <metadata name="Application">Layerling Text Studio</metadata>\n <resources>\n')
    out.write('  <basematerials id="1">' + "".join(f'<base name="Color {i + 1}" displaycolor="{c}"/>' for i, c in enumerate(colors)) + "</basematerials>\n")
    for i, c in enumerate(colors):
        out.write(f'  <m:colorgroup id="{group_id(i)}"><m:color color="{c}"/></m:colorgroup>\n')
    items = []
    for index, body in enumerate(bodies):
        oid = index + 2
        gid = group_id(colors.index(body.color.upper()))
        out.write(f'  <object id="{oid}" type="model" name="{_xml(body.name or f"Body {index + 1}")}" pid="{gid}" pindex="0"><mesh><vertices>')
        v = body.soup.verts
        xs, ys, zs = _coord(v[:, 0]), _coord(v[:, 1]), _coord(v[:, 2])
        out.write("".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in zip(xs, ys, zs)))
        out.write("</vertices><triangles>")
        tail = f' pid="{gid}" p1="0"/>'
        out.write("".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"{tail}' for a, b, c in body.soup.faces.tolist()))
        out.write("</triangles></mesh></object>\n")
        items.append(f'  <item objectid="{oid}"/>')
    out.write(" </resources>\n <build>\n" + "\n".join(items) + "\n </build>\n</model>\n")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", CONTENT_TYPES)
        zf.writestr("_rels/.rels", RELS)
        zf.writestr("3D/3dmodel.model", out.getvalue())
    return buf.getvalue()
