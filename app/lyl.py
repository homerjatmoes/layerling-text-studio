# SPDX-License-Identifier: AGPL-3.0-only
# Parts of this file are ported from Layerling (https://github.com/henmedia/layerling),
# Copyright Layerling contributors, licensed AGPL-3.0-only. See LICENSES/AGPL-3.0.txt.
"""
Reader for Layerling's native design file (.lyl).

A .lyl is a ZIP package (media type application/vnd.layerling.project+zip) with a
project.json that holds every undo state of the design. Each state is a list of shape
nodes; a node's `definition` is the shape with all its settings (kind, colour, position,
size, and for text: text, font, fill, key ring ...). Groups list their parts by node id.
Meshes Layerling has baked (imported files, the result of a boolean group) are stored
as `derived-mesh` assets: "LYLMSH1\\0", two uint32 counts, then float64 positions.
"""
from __future__ import annotations

import io
import json
import struct
import zipfile

import numpy as np

MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_EXPANDED_BYTES = 1024 * 1024 * 1024
SCHEMAS = {"com.layerling.project", "com.sketchforge.project"}


class LylError(ValueError):
    pass


def _decode_mesh_cache(raw: bytes) -> np.ndarray:
    if len(raw) < 16 or raw[:8] not in (b"LYLMSH1\0", b"SKFMSH1\0"):
        raise LylError("A baked mesh in the design has an invalid header")
    n_pos, n_norm = struct.unpack_from("<II", raw, 8)
    if 16 + (n_pos + n_norm) * 8 != len(raw):
        raise LylError("A baked mesh in the design is truncated")
    pos = np.frombuffer(raw, dtype="<f8", count=n_pos, offset=16)
    return pos.reshape(-1, 3).copy()  # triangle soup, Layerling's Y-up frame


def _step_triangles(raw: bytes) -> np.ndarray | None:
    """
    A STEP file tessellated with OpenCascade (the kernel Layerling reads STEP with), as a Z-up
    triangle soup in millimeters. OCP is imported here, only when a design has a STEP part.
    """
    import os
    import tempfile

    from OCP.BRep import BRep_Tool
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    fd, path = tempfile.mkstemp(suffix=".step")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
        reader = STEPControl_Reader()
        if reader.ReadFile(path) != IFSelect_RetDone:
            return None
        reader.TransferRoots()
        shape = reader.OneShape()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    if shape is None or shape.IsNull():
        return None
    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box)
    if box.IsVoid():
        return None
    lo_pt, hi_pt = box.CornerMin(), box.CornerMax()
    x0, y0, z0, x1, y1, z1 = lo_pt.X(), lo_pt.Y(), lo_pt.Z(), hi_pt.X(), hi_pt.Y(), hi_pt.Z()
    diagonal = ((x1 - x0) ** 2 + (y1 - y0) ** 2 + (z1 - z0) ** 2) ** 0.5
    # fine enough for printing, the way Layerling meshes exact bodies (cadMeshExact.ts)
    BRepMesh_IncrementalMesh(shape, max(0.01, diagonal * 2e-4), False, 0.16, True)
    tris = []
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        face = TopoDS.Face(explorer.Current())
        location = TopLoc_Location()
        triangulation = BRep_Tool.Triangulation_s(face, location)
        if triangulation is not None:
            trsf = location.Transformation()
            nodes = np.array([
                (p.X(), p.Y(), p.Z()) for p in
                (triangulation.Node(i).Transformed(trsf) for i in range(1, triangulation.NbNodes() + 1))
            ])
            faces = np.array([triangulation.Triangle(i).Get() for i in range(1, triangulation.NbTriangles() + 1)]) - 1
            if face.Orientation() == TopAbs_REVERSED:
                faces = faces[:, [0, 2, 1]]
            tris.append(nodes[faces].reshape(-1, 3))
        explorer.Next()
    return np.concatenate(tris) if tris else None


def _load_source_mesh(raw: bytes, fmt: str) -> np.ndarray | None:
    """An imported STL/OBJ/3MF/STEP file read back, as a triangle soup in Layerling's Y-up frame."""
    if fmt in ("step", "stp"):
        try:
            tris = _step_triangles(raw)
        except Exception:
            return None
        if tris is None or not len(tris):
            return None
    else:
        try:
            import trimesh
        except ImportError:  # pragma: no cover
            return None
        try:
            loaded = trimesh.load(io.BytesIO(raw), file_type=fmt, force="mesh")
        except Exception:
            return None
        if loaded is None or len(getattr(loaded, "faces", [])) == 0:
            return None
        tris = np.asarray(loaded.vertices)[np.asarray(loaded.faces)].reshape(-1, 3)
    # Files are Z-up; Layerling's frame is Y-up with -Z towards the back.
    yup = np.column_stack([tris[:, 0], tris[:, 2], -tris[:, 1]])
    lo, hi = yup.min(axis=0), yup.max(axis=0)
    centre = np.array([(lo[0] + hi[0]) / 2, lo[1], (lo[2] + hi[2]) / 2])
    return yup - centre


class Design:
    """The current state of a .lyl design as a tree of shape dicts."""

    def __init__(self, data: bytes):
        if len(data) > MAX_ARCHIVE_BYTES:
            raise LylError("The file is too large")
        try:
            self.zip = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as exc:
            raise LylError("This is not a Layerling .lyl design (not a ZIP package)") from exc
        total = sum(info.file_size for info in self.zip.infolist())
        if total > MAX_EXPANDED_BYTES:
            raise LylError("The design expands to more than 1 GB")
        try:
            doc = json.loads(self.zip.read("project.json"))
        except KeyError as exc:
            raise LylError("The package has no project.json - is this a .lyl file?") from exc
        if doc.get("schema") not in SCHEMAS:
            raise LylError("project.json is not a Layerling project")
        self.doc = doc
        self.format_version = doc.get("formatVersion")
        self.name = (doc.get("metadata") or {}).get("projectName") or "layerling design"
        self.fonts = doc.get("fonts") or []
        self.assets = {a["id"]: a for a in doc.get("assets", [])}
        state_id = doc.get("sceneStateId")
        states = doc.get("states") or []
        state = next((s for s in states if s.get("id") == state_id), None)
        if state is None:
            history = doc.get("history") or {}
            entries = history.get("entries") or []
            index = history.get("index", len(entries) - 1)
            if entries and 0 <= index < len(entries):
                sid = entries[index].get("stateId")
                state = next((s for s in states if s.get("id") == sid), None)
        if state is None and states:
            state = states[-1]
        if state is None:
            raise LylError("The design has no saved state")
        self._nodes = {n["nodeId"]: n for n in state.get("nodes", [])}
        self._mesh_cache: dict = {}
        self.shapes = [self._restore(nid, set()) for nid in state.get("rootNodeIds", [])]

    def _asset_bytes(self, asset_id):
        record = self.assets.get(asset_id)
        if not record:
            return None, None
        try:
            return self.zip.read(record["path"]), record
        except KeyError:
            return None, record

    def _restore(self, node_id, seen):
        if node_id in seen:
            raise LylError("The design has a cyclic group")
        node = self._nodes.get(node_id)
        if node is None:
            raise LylError(f"Missing shape node {node_id}")
        seen = seen | {node_id}
        shape = dict(node.get("definition") or {})
        shape.setdefault("id", node.get("objectId"))
        shape["_objectType"] = node.get("objectType")
        ref = node.get("importedMesh")
        if ref:
            soup = None
            key = ref.get("meshAssetId") or ref.get("sourceAssetId")
            if key in self._mesh_cache:
                soup = self._mesh_cache[key]
            elif ref.get("meshAssetId"):
                raw, _ = self._asset_bytes(ref["meshAssetId"])
                if raw is not None:
                    soup = _decode_mesh_cache(raw)
            elif ref.get("sourceAssetId"):
                raw, record = self._asset_bytes(ref["sourceAssetId"])
                fmt = (record or {}).get("sourceFormat") or ref.get("sourceFormat")
                if raw is not None and fmt in ("stl", "obj", "3mf", "step", "stp"):
                    soup = _load_source_mesh(raw, fmt)
                    if soup is not None:
                        shape["_meshApproximate"] = True
            if key:
                self._mesh_cache[key] = soup
            if soup is None:
                shape["_meshSource"] = (ref.get("sourceFormat") or "").upper() or None
            shape["_mesh"] = soup
            shape["_meshBase"] = (ref.get("baseWidth"), ref.get("baseHeight"), ref.get("baseDepth"))
        children = node.get("groupedShapeNodeIds") or []
        if children:
            shape["groupedShapes"] = [self._restore(c, seen) for c in children]
        return shape
