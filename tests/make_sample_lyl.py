# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 homerjatmoes. See LICENSE.
"""Writes a synthetic .lyl in Layerling's package layout, for testing (the real thing comes from Layerling)."""
import hashlib
import json
import struct
import sys
import zipfile

import manifold3d as m3d
import numpy as np


def shape(**kw):
    base = {"name": "Shape", "kind": "box", "color": "#888888", "x": 0, "z": 0, "elevation": 0, "size": 20, "width": 20,
            "depth": 20, "height": 20, "rotation": 0, "locked": False, "hidden": False}
    base.update(kw)
    return base


def mesh_asset(manifold):
    mesh = manifold.to_mesh()
    v = np.asarray(mesh.vert_properties)[:, :3]
    f = np.asarray(mesh.tri_verts)
    tris_zup = v[f].reshape(-1, 3)
    yup = np.column_stack([tris_zup[:, 0], tris_zup[:, 2], -tris_zup[:, 1]])
    lo, hi = yup.min(0), yup.max(0)
    yup = yup - np.array([(lo[0] + hi[0]) / 2, lo[1], (lo[2] + hi[2]) / 2])
    pos = yup.reshape(-1)
    raw = b"LYLMSH1\0" + struct.pack("<II", len(pos), 0) + pos.astype("<f8").tobytes()
    return raw, (hi - lo)


def main(out):
    nodes, roots, assets, files = [], [], [], {}

    def add(s, node_id, children=None, imported=None):
        node = {"nodeId": node_id, "objectId": s["id"], "objectType": "group" if children else "native",
                "workplaneId": "workplane-base", "definition": s}
        if children:
            node["groupedShapeNodeIds"] = children
        if imported:
            node["objectType"] = "group" if children else "imported"
            node["importedMesh"] = imported
        nodes.append(node)
        return node_id

    # Name tag: three layers of "Sarah", key ring on the left (bundle, layeredText)
    letters = {"kind": "text", "text": "Sarah", "font": "Sans", "textKerning": True}
    lw, ld = 60.0, 18.0
    layers = [(0, 1.2, "#ffffff", False), (1.5, 1.2, "#d41721", False), (3, 3.0, "#2b2b2b", True)]
    below = 0.0
    parts = []
    for idx, (grow, h, color, sil) in reversed(list(enumerate(layers))):
        keyring = {"side": "left", "diameter": 4, "offset": 4.5 - (3 - grow), "ear": sil}
        s = shape(id=f"tag-layer-{idx + 1}", name=f"Sarah {idx + 1}", color=color, height=h, elevation=below, **letters)
        if grow:
            s["textStroke"] = {"width": grow, "align": "grow", "join": "round", "cap": "flat"}
        if sil:
            s["textSilhouette"] = True
        s["textKeyring"] = keyring
        if sil:
            s["textBack"] = {"text": "If found please call\n555-0123", "size": 4, "depth": 0.8, "fill": "#ffffff"}
        reach = max(0, keyring["offset"] + 2 + 1.75 - grow) if sil else 0
        s["width"] = lw + 2 * grow + reach
        s["depth"] = ld + 2 * grow
        s["x"] = -reach / 2  # letters stay put; the box grows on the ear's side
        s["size"] = max(s["width"], s["depth"])
        parts.append(s)
        below += h
    parts.reverse()
    bottom = parts[-1]
    fill = dict(bottom, id="tag-back", name="Sarah back", color="#ffffff", height=0.8, elevation=0, textBackFill=True)
    parts.append(fill)
    gx_min = min(p["x"] - p["width"] / 2 for p in parts)
    gx_max = max(p["x"] + p["width"] / 2 for p in parts)
    gw, gd, gh = gx_max - gx_min, max(p["depth"] for p in parts), below
    gcx = (gx_min + gx_max) / 2
    child_ids = []
    for p in parts:
        p = dict(p, x=p["x"] - gcx)
        child_ids.append(add(p, f"tag/group/{p['id']}"))
    bundle = shape(id="tag", name="Sarah", kind="mesh", color="#ffffff", x=gcx + 0, z=-20, width=gw, depth=gd, height=gh, size=gw,
                   groupOperation="bundle", layeredText=True, groupedBaseWidth=gw, groupedBaseDepth=gd, groupedBaseHeight=gh)
    bundle["kind"] = "box"
    roots.append(add(bundle, "tag", child_ids))

    # Plate with a hole: a boolean group with its baked mesh
    plate = m3d.Manifold.cube((90, 40, 3)).translate((-45, -20, 0))
    hole = m3d.Manifold.cylinder(10, 2.5, -1, 48).translate((-38, 0, -2))
    raw, span = mesh_asset(plate - hole)
    sha = hashlib.sha256(raw).hexdigest()
    assets.append({"id": "asset-1", "kind": "derived-mesh", "path": "assets/asset-1.lylmesh", "mediaType": "application/vnd.layerling.mesh",
                   "byteLength": len(raw), "sha256": sha})
    files["assets/asset-1.lylmesh"] = raw
    c1 = add(shape(id="plate", name="Plate", color="#1e3a8a", width=90, depth=40, height=3, size=90), "grp/group/plate")
    c2 = add(shape(id="hole", name="Hole", kind="cylinder", hole=True, x=-38, width=5, depth=5, size=5, height=10, elevation=-2), "grp/group/hole")
    grp = shape(id="grp", name="Plate", kind="mesh", color="#1e3a8a", x=0, z=40, width=90, depth=40, height=3, size=90,
                groupedBaseWidth=90, groupedBaseDepth=40, groupedBaseHeight=3)
    roots.append(add(grp, "grp", [c1, c2], {"meshAssetId": "asset-1", "baseWidth": float(span[0]), "baseDepth": float(span[2]),
                                            "baseHeight": float(span[1]), "triangleCount": 0, "sourceFormat": "json"}))

    roots.append(add(shape(id="label", name="Label", kind="text", color="#facc15", x=3, z=40, elevation=3, width=70, depth=24, size=70,
                           height=1, text="WORKSHOP\nBay 2", font="Serif"), "label"))
    roots.append(add(shape(id="angled", name="Angled", kind="text", color="#16a34a", x=70, z=-10, width=40, depth=10, size=40, height=2,
                           rotation=30, text="Hi!", font="Rounded"), "angled"))
    roots.append(add(shape(id="coin", name="Coin", kind="cylinder", color="#dc2626", x=-70, z=-10, width=20, depth=20, size=20, height=4), "coin"))
    roots.append(add(shape(id="star", name="Star", kind="star", color="#ff00ff", x=-70, z=30), "star"))

    # Gridfinity bin with a swappable label (the label is a bundle: a sketch plate + a text)
    roots.append(add(shape(id="bin", name="Bin 2x1", kind="gridfinity", color="#4b5563", x=80, z=60, width=83.5, depth=41.5,
                           height=28, gridfinityLabelSwap=True, gridfinityLabelTextSize=5, gridfinityLabelTextBack="Screws M3"), "bin"))
    label_plate = m3d.Manifold.cube((40, 1, 11)).translate((-20, -0.5, 0))  # local Z-up: X=x, Y=-z (thickness), Z=y (extrusion)
    raw2, span2 = mesh_asset(label_plate)
    assets.append({"id": "asset-2", "kind": "derived-mesh", "path": "assets/asset-2.lylmesh", "mediaType": "application/vnd.layerling.mesh",
                   "byteLength": len(raw2), "sha256": hashlib.sha256(raw2).hexdigest()})
    files["assets/asset-2.lylmesh"] = raw2
    sys.path.insert(0, __file__.rsplit("/tests/", 1)[0] + "/app")
    from geometry import ink_box, text_glyphs
    from typeface import FontRegistry
    label_text = shape(id="label-text", name="Screws M3", kind="text", color="#f8fafc", text="Screws M3", font="Multilanguage", textKerning=True,
                       elevation=1, height=0.4)
    ink = ink_box(text_glyphs(label_text, FontRegistry()))
    k = min((40 - 2.0) / (ink[1] - ink[0]), (11 - 0.8) / (ink[3] - ink[2]))
    label_text.update(width=(ink[1] - ink[0]) * k, depth=(ink[3] - ink[2]) * k)
    label_text["size"] = max(label_text["width"], label_text["depth"])
    p1 = add(shape(id="label-plate", name="Label", kind="sketch", color="#4b5563", width=40, depth=1, height=11, size=40, rotationX=90,
                   elevation=0.5 - 5.5), "lbl/group/plate",
             imported={"meshAssetId": "asset-2", "baseWidth": float(span2[0]), "baseDepth": float(span2[2]), "baseHeight": float(span2[1]),
                       "triangleCount": 0, "sourceFormat": "json"})
    p2 = add(label_text, "lbl/group/text")
    roots.append(add(shape(id="lbl", name="Label", kind="box", color="#4b5563", x=80, z=100, width=40, depth=11, height=1.4, size=40,
                           groupOperation="bundle", gridfinityLabelOf="bin", gridfinityLabelShelf="back",
                           groupedBaseWidth=40, groupedBaseDepth=11, groupedBaseHeight=1.4), "lbl", [p1, p2]))

    doc = {
        "schema": "com.layerling.project", "formatVersion": 2, "minimumReaderVersion": 2, "createdWithVersion": "1.200.0",
        "metadata": {"projectName": "Sample", "units": "mm", "createdAt": "2026-12-12T00:00:00Z", "modifiedAt": "2026-12-12T00:00:00Z"},
        "assets": assets, "sceneStateId": "state-1",
        "states": [{"id": "state-1", "rootNodeIds": roots, "nodes": nodes}],
        "history": {"entries": [{"stateId": "state-1"}], "index": 0},
        "sketches": [], "features": [], "groups": [], "workplanes": [{"id": "workplane-base", "kind": "base", "elevation": 0}],
    }
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("project.json", json.dumps(doc))
        for path, data in files.items():
            zf.writestr(path, data)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "sample.lyl")
