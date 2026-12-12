# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 homerjatmoes. See LICENSE.
"""
The design library: .lyl files kept on disk (DATA_DIR, a Docker volume) so they can be opened
again later. Metadata lives in a small SQLite database next to the files.
"""
from __future__ import annotations

import hashlib
import io
import os
import sqlite3
import threading
import time
import uuid
import zipfile

DATA_DIR = os.environ.get("DATA_DIR", "/data")
FILES_DIR = os.path.join(DATA_DIR, "designs")
DB_PATH = os.path.join(DATA_DIR, "library.db")

_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS designs (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    filename TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size INTEGER NOT NULL,
    project_name TEXT,
    note TEXT DEFAULT '',
    uploaded_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    last_used_at REAL,
    times_used INTEGER DEFAULT 0,
    has_thumbnail INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS designs_sha ON designs(sha256);
"""


def _connect():
    os.makedirs(FILES_DIR, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def init():
    with _lock, _connect() as con:
        con.executescript(SCHEMA)


def _path(design_id: str) -> str:
    if not design_id or not all(c in "0123456789abcdef" for c in design_id):
        raise KeyError(design_id)
    return os.path.join(FILES_DIR, f"{design_id}.lyl")


def _row(r) -> dict:
    d = dict(r)
    d["has_thumbnail"] = bool(d["has_thumbnail"])
    return d


def _thumbnail_in(data: bytes) -> bytes | None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            raw = zf.read("thumbnail.png")
            return raw if raw[:8] == b"\x89PNG\r\n\x1a\n" else None
    except Exception:
        return None


def list_designs() -> list[dict]:
    with _lock, _connect() as con:
        rows = con.execute("SELECT * FROM designs ORDER BY COALESCE(last_used_at, uploaded_at) DESC").fetchall()
    return [_row(r) for r in rows]


def get(design_id: str) -> dict | None:
    with _lock, _connect() as con:
        r = con.execute("SELECT * FROM designs WHERE id = ?", (design_id,)).fetchone()
    return _row(r) if r else None


def find_by_hash(sha: str) -> dict | None:
    with _lock, _connect() as con:
        r = con.execute("SELECT * FROM designs WHERE sha256 = ?", (sha,)).fetchone()
    return _row(r) if r else None


def add(data: bytes, filename: str, project_name: str) -> tuple[dict, bool]:
    """Stores a design. Returns (record, created); the same file uploaded twice is kept once."""
    sha = hashlib.sha256(data).hexdigest()
    existing = find_by_hash(sha)
    if existing:
        return existing, False
    design_id = uuid.uuid4().hex
    tmp = _path(design_id) + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, _path(design_id))
    now = time.time()
    name = os.path.splitext(os.path.basename(filename))[0] or project_name or "Design"
    with _lock, _connect() as con:
        con.execute(
            "INSERT INTO designs (id, name, filename, sha256, size, project_name, uploaded_at, updated_at, has_thumbnail)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (design_id, name, os.path.basename(filename), sha, len(data), project_name, now, now, int(_thumbnail_in(data) is not None)),
        )
    return get(design_id), True


def replace_file(design_id: str, data: bytes, filename: str, project_name: str) -> dict:
    """A newer version of a stored design: same entry (name, note), new file."""
    if not get(design_id):
        raise KeyError(design_id)
    tmp = _path(design_id) + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, _path(design_id))
    with _lock, _connect() as con:
        con.execute(
            "UPDATE designs SET filename = ?, sha256 = ?, size = ?, project_name = ?, updated_at = ?, has_thumbnail = ? WHERE id = ?",
            (os.path.basename(filename), hashlib.sha256(data).hexdigest(), len(data), project_name, time.time(),
             int(_thumbnail_in(data) is not None), design_id),
        )
    return get(design_id)


def read(design_id: str) -> bytes:
    with open(_path(design_id), "rb") as fh:
        return fh.read()


def thumbnail(design_id: str) -> bytes | None:
    try:
        return _thumbnail_in(read(design_id))
    except (OSError, KeyError):
        return None


def touch(design_id: str):
    with _lock, _connect() as con:
        con.execute("UPDATE designs SET last_used_at = ?, times_used = times_used + 1 WHERE id = ?", (time.time(), design_id))


def update(design_id: str, name: str | None = None, note: str | None = None) -> dict:
    if not get(design_id):
        raise KeyError(design_id)
    with _lock, _connect() as con:
        if name is not None:
            con.execute("UPDATE designs SET name = ? WHERE id = ?", (name.strip()[:120] or "Design", design_id))
        if note is not None:
            con.execute("UPDATE designs SET note = ? WHERE id = ?", (note.strip()[:500], design_id))
    return get(design_id)


def delete(design_id: str) -> bool:
    path = _path(design_id)
    with _lock, _connect() as con:
        cur = con.execute("DELETE FROM designs WHERE id = ?", (design_id,))
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    return cur.rowcount > 0


def usage() -> dict:
    with _lock, _connect() as con:
        r = con.execute("SELECT COUNT(*) AS n, COALESCE(SUM(size), 0) AS bytes FROM designs").fetchone()
    return {"count": r["n"], "bytes": r["bytes"]}
