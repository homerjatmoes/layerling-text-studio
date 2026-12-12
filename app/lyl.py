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


def _load_source_mesh(raw: bytes, fmt: str) -> np.ndarray | None:
    """An imported STL/OBJ/3MF read back with trimesh, as a triangle soup in Layerling's Y-up frame."""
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
                if raw is not None and fmt in ("stl", "obj", "3mf"):
                    soup = _load_source_mesh(raw, fmt)
                    if soup is not None:
                        shape["_meshApproximate"] = True
            if key:
                self._mesh_cache[key] = soup
            shape["_mesh"] = soup
            shape["_meshBase"] = (ref.get("baseWidth"), ref.get("baseHeight"), ref.get("baseDepth"))
        children = node.get("groupedShapeNodeIds") or []
        if children:
            shape["groupedShapes"] = [self._restore(c, seen) for c in children]
        return shape
