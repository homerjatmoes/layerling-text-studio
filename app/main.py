# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 homerjatmoes. See LICENSE.
"""Layerling Text Studio - change the words and colours of a Layerling design and export a 3MF."""
from __future__ import annotations

import base64
import os
import re
import threading
import time
import uuid
from urllib.parse import quote, unquote

import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import library
from geometry import build, normalize_color, walk_texts
from lyl import Design, LylError
from threemf import write_3mf
from typeface import FontRegistry

STATIC = os.path.join(os.path.dirname(__file__), "static")
MAX_UPLOAD = int(os.environ.get("MAX_UPLOAD_MB", "200")) * 1024 * 1024
SESSION_TTL = int(os.environ.get("SESSION_TTL_HOURS", "12")) * 3600
MAX_SESSIONS = int(os.environ.get("MAX_SESSIONS", "20"))

app = FastAPI(title="Layerling Text Studio")
library.init()
app.mount("/static", StaticFiles(directory=STATIC), name="static")

_sessions: dict[str, dict] = {}
_lock = threading.Lock()


class TextEdit(BaseModel):
    text: str | None = Field(default=None, max_length=2000)
    font: str | None = None
    back: str | None = Field(default=None, max_length=200)


class Edits(BaseModel):
    texts: dict[str, TextEdit] = {}
    colors: dict[str, str] = {}
    keepSize: bool = True
    filename: str | None = Field(default=None, max_length=300)


def _session(design_id: str) -> dict:
    with _lock:
        s = _sessions.get(design_id)
        if not s:
            raise HTTPException(404, "This design is no longer loaded - open the .lyl file again")
        s["seen"] = time.time()
        return s


def _prune():
    now = time.time()
    with _lock:
        for key in [k for k, v in _sessions.items() if now - v["seen"] > SESSION_TTL]:
            del _sessions[key]
        while len(_sessions) >= MAX_SESSIONS:
            del _sessions[min(_sessions, key=lambda k: _sessions[k]["seen"])]


def _text_items(shapes, fonts):
    items, seen_layered = [], {}
    for entry in walk_texts(shapes):
        s, layered, label = entry["shape"], entry["layered"], entry["label"]
        back = s.get("textBack") if isinstance(s.get("textBack"), dict) else None
        if layered:
            item = seen_layered.get(layered)
            if item:
                item["layers"] += 1
                if back and item.get("back") is None:
                    item["back"] = back.get("text") or ""
                continue
            item = {"id": layered, "kind": "nametag", "layers": 1}
            seen_layered[layered] = item
        else:
            item = {"id": s.get("id"), "kind": "label" if label is not None else "text", "layers": 1}
        item.update({
            "name": s.get("name") or "Text",
            "text": s.get("text") if s.get("text") is not None else "TEXT",
            "font": s.get("font") or "Multilanguage",
            "curved": bool(s.get("textCurved")),
            "back": back.get("text") or "" if back else None,
        })
        if label is not None:
            shelf = label.get("gridfinityLabelShelf")
            where = (f"compartment {shelf}" if "," in shelf else f"{shelf} shelf") if isinstance(shelf, str) and shelf else ""
            item["name"] = f"Gridfinity label{f' ({where})' if where else ''}"
        items.append(item)
    for item in items:
        if item["kind"] == "nametag":
            item["name"] = f"Name tag ({item['layers']} layers)"
        item["layered"] = item["kind"] == "nametag"
    return items


def _edits(edits: Edits):
    texts = {k: v.model_dump(exclude_none=True) for k, v in edits.texts.items()}
    colors = {}
    for k, v in edits.colors.items():
        c = normalize_color(v, "")
        if c:
            colors[k] = c
    return texts, colors


def _b64(array: np.ndarray, dtype) -> str:
    return base64.b64encode(np.ascontiguousarray(array, dtype=dtype).tobytes()).decode()


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(os.path.join(STATIC, "favicon.ico"), media_type="image/x-icon")


@app.get("/healthz")
def health():
    return {"ok": True}


def _read_upload(file: UploadFile) -> tuple[bytes, str]:
    raw = file.file.read(MAX_UPLOAD + 1)
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(413, "The file is too large")
    name = file.filename or "design.lyl"
    if not name.lower().endswith((".lyl", ".skf")):
        raise HTTPException(400, "Please use a Layerling design file (.lyl). STL, 3MF and STEP exports no longer contain editable text.")
    return raw, name


def _parse(raw: bytes) -> Design:
    try:
        return Design(raw)
    except LylError as exc:
        raise HTTPException(400, str(exc)) from exc


def _open(design: Design, name: str, library_id: str | None = None):
    fonts = FontRegistry(design.fonts)
    bodies, notes, skipped = build(design.shapes, fonts)
    _prune()
    design_id = uuid.uuid4().hex
    with _lock:
        _sessions[design_id] = {"design": design, "fonts": fonts, "seen": time.time(), "filename": name}
    return {
        "id": design_id,
        "libraryId": library_id,
        "name": design.name,
        "filename": name,
        "texts": _text_items(design.shapes, fonts),
        "bodies": [{"id": b.id, "name": b.name, "color": b.color} for b in bodies],
        "fonts": fonts.choices(),
        "notes": notes,
        "skipped": skipped,
    }


@app.post("/api/designs")
def load_design(file: UploadFile = File(...)):
    """Open a design without keeping it in the library."""
    raw, name = _read_upload(file)
    return _open(_parse(raw), name)


# ---------------------------------------------------------------- library

class LibraryPatch(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=500)


def _entry(design_id: str) -> dict:
    entry = library.get(design_id)
    if not entry:
        raise HTTPException(404, "That design is not in the library")
    return entry


@app.get("/api/library")
def library_list():
    return {"designs": library.list_designs(), "usage": library.usage()}


@app.post("/api/library")
def library_add(file: UploadFile = File(...), open_now: bool = Form(True)):
    raw, name = _read_upload(file)
    design = _parse(raw)
    entry, created = library.add(raw, name, design.name)
    result = {"entry": entry, "created": created}
    if open_now:
        library.touch(entry["id"])
        result["design"] = _open(design, entry["filename"], entry["id"])
    return result


@app.post("/api/library/{design_id}/open")
def library_open(design_id: str):
    entry = _entry(design_id)
    try:
        raw = library.read(design_id)
    except (OSError, KeyError) as exc:
        raise HTTPException(410, "The stored file is missing - delete this entry and upload the design again") from exc
    design = _parse(raw)
    library.touch(design_id)
    return _open(design, entry["filename"], design_id)


@app.put("/api/library/{design_id}/file")
def library_replace(design_id: str, file: UploadFile = File(...)):
    _entry(design_id)
    raw, name = _read_upload(file)
    design = _parse(raw)
    return {"entry": library.replace_file(design_id, raw, name, design.name)}


@app.patch("/api/library/{design_id}")
def library_patch(design_id: str, patch: LibraryPatch):
    _entry(design_id)
    return {"entry": library.update(design_id, patch.name, patch.note)}


@app.delete("/api/library/{design_id}")
def library_delete(design_id: str):
    _entry(design_id)
    library.delete(design_id)
    return {"deleted": design_id}


@app.get("/api/library/{design_id}/download")
def library_download(design_id: str):
    entry = _entry(design_id)
    try:
        raw = library.read(design_id)
    except (OSError, KeyError) as exc:
        raise HTTPException(410, "The stored file is missing") from exc
    safe = re.sub(r'[^\w\- .]+', "_", entry["filename"]) or "design.lyl"
    return Response(raw, media_type="application/vnd.layerling.project+zip", headers={"Content-Disposition": f'attachment; filename="{safe}"'})


@app.get("/api/library/{design_id}/thumbnail")
def library_thumbnail(design_id: str):
    _entry(design_id)
    png = library.thumbnail(design_id)
    if not png:
        raise HTTPException(404, "No picture in this design")
    return Response(png, media_type="image/png", headers={"Cache-Control": "max-age=300"})


@app.post("/api/designs/{design_id}/preview")
def preview(design_id: str, edits: Edits):
    s = _session(design_id)
    texts, colors = _edits(edits)
    bodies, notes, skipped = build(s["design"].shapes, s["fonts"], texts, colors, edits.keepSize)
    return {
        "bodies": [{
            "id": b.id, "name": b.name, "color": b.color,
            "positions": _b64(b.soup.verts, "<f4"),
            "indices": _b64(b.soup.faces, "<u4"),
        } for b in bodies],
        "notes": notes,
        "skipped": skipped,
    }


MAX_NAME_LENGTH = 150


def _clean_name_part(text: str) -> str:
    """Letters of any language, digits, spaces and . _ - only (what file systems and the desktop keep intact)."""
    cleaned = re.sub(r"[^\w .\-]+", " ", text, flags=re.UNICODE).replace("_", " ")
    return re.sub(r"\s+", " ", cleaned).strip(" .-")


def export_name(session: dict, texts: dict) -> str:
    """The input file's name followed by every line of the design's texts, as they will be exported."""
    stem = _clean_name_part(os.path.splitext(os.path.basename(session["filename"]))[0]) or "design"
    lines = []
    for item in _text_items(session["design"].shapes, session["fonts"]):
        edit = texts.get(item["id"]) or {}
        text = edit.get("text") if edit.get("text") is not None else item["text"]
        for line in str(text).splitlines():
            part = _clean_name_part(line)
            if part and part not in lines:
                lines.append(part)
    name = " - ".join([stem, *lines])
    if len(name) > MAX_NAME_LENGTH:
        name = name[:MAX_NAME_LENGTH].rsplit(" ", 1)[0].rstrip(" -.") or stem
    return name


@app.post("/api/designs/{design_id}/export")
def export(design_id: str, edits: Edits):
    s = _session(design_id)
    texts, colors = _edits(edits)
    bodies, _notes, _skipped = build(s["design"].shapes, s["fonts"], texts, colors, edits.keepSize)
    chosen = re.sub(r"\.3mf$", "", (edits.filename or "").strip(), flags=re.IGNORECASE)
    name = _clean_name_part(chosen)[:MAX_NAME_LENGTH].rstrip(" -.") if chosen else ""
    name = name or export_name(s, texts)
    try:
        data = write_3mf(bodies, title=name)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    ascii_name = name.encode("ascii", "ignore").decode() or "design"
    disposition = f'attachment; filename="{ascii_name}.3mf"; filename*=UTF-8\'\'{quote(name + ".3mf")}'
    return Response(data, media_type="model/3mf", headers={"Content-Disposition": disposition, "X-Export-Name": quote(name + ".3mf")})


@app.post("/api/designs/{design_id}/export-name")
def export_name_preview(design_id: str, edits: Edits):
    s = _session(design_id)
    texts, _ = _edits(edits)
    return {"name": export_name(s, texts) + ".3mf"}
