# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 homerjatmoes. See LICENSE.
"""
Numbered copies: one design built many times with a number in one of its texts counted
up (S-1-01, S-1-02, ...), the copies laid out in a grid so they all go into one 3MF.
"""
from __future__ import annotations

import re

import numpy as np

from geometry import Body, Soup, build

NUMBER = re.compile(r"\d+")
MAX_COPIES = 200


class SeriesError(ValueError):
    pass


def numbers_in(text: str):
    return list(NUMBER.finditer(text or ""))


def series_values(start: int, end: int, step: int) -> list[int]:
    step = abs(int(step)) or 1
    if end >= start:
        values = list(range(start, end + 1, step))
    else:
        values = list(range(start, end - 1, -step))
    if not values:
        raise SeriesError("The range is empty")
    if len(values) > MAX_COPIES:
        raise SeriesError(f"That's {len(values)} copies; the most is {MAX_COPIES}. Use a smaller range or a bigger step.")
    return values


def series_texts(text: str, occurrence: int, values: list[int], pad: int) -> list[str]:
    found = numbers_in(text)
    if not found:
        raise SeriesError("The chosen text has no number to count up")
    match = found[min(max(0, occurrence), len(found) - 1)]
    pad = max(0, min(12, int(pad)))
    out = []
    for v in values:
        digits = str(abs(v)).zfill(pad)
        out.append(text[:match.start()] + ("-" if v < 0 else "") + digits + text[match.end():])
    return out


def _bounds(bodies):
    lo = np.min([b.soup.verts.min(axis=0) for b in bodies], axis=0)
    hi = np.max([b.soup.verts.max(axis=0) for b in bodies], axis=0)
    return lo, hi


def build_series(shapes, fonts, texts: dict, colors: dict, keep_size: bool, item_id: str, labels: list[str],
                 columns: int = 0, gap: float = 5.0, limit: int | None = None):
    """
    Every copy built and placed in a grid (left to right, then rows towards the front).
    Returns (bodies, notes, skipped, count, layout) with layout = (width mm, depth mm, columns, rows) of all copies. `limit` builds only the first copies (for the preview).
    """
    copies = []
    notes, skipped = [], []
    for label in labels[: limit or len(labels)]:
        edit = dict(texts.get(item_id) or {})
        edit["text"] = label
        copy_texts = dict(texts)
        copy_texts[item_id] = edit
        bodies, n, s = build(shapes, fonts, copy_texts, colors, keep_size)
        if not bodies:
            continue
        notes += n
        skipped += s
        copies.append((label, bodies, _bounds(bodies)))
    if not copies:
        raise SeriesError("Nothing to export: the design has no printable bodies")

    count = len(labels)
    cell_w = max(hi[0] - lo[0] for _, _, (lo, hi) in copies)
    cell_d = max(hi[1] - lo[1] for _, _, (lo, hi) in copies)
    gap = max(0.0, float(gap))
    if columns and columns > 0:
        cols = int(columns)
    else:  # about as wide as deep on the plate
        cols = max(1, min(count, round((count * (cell_d + gap) / max(1e-6, cell_w + gap)) ** 0.5)))
    rows = -(-count // cols)
    layout = (round(cols * cell_w + (cols - 1) * gap, 1), round(rows * cell_d + (rows - 1) * gap, 1), cols, rows)
    first_lo, first_hi = copies[0][2]
    out: list[Body] = []
    for index, (label, bodies, (lo, hi)) in enumerate(copies):
        col, row = index % cols, index // cols
        # top-left corner of the copy goes to the top-left corner of its cell
        dx = first_lo[0] + col * (cell_w + gap) - lo[0]
        dy = first_hi[1] - row * (cell_d + gap) - hi[1]
        shift = np.array([dx, dy, 0.0])
        tag = label.split("\n")[0].strip()
        for b in bodies:
            name = b.name if b.name.strip() == tag else f"{tag} - {b.name}"
            out.append(Body(id=f"{b.id}#{index}", name=name, color=b.color, soup=Soup(b.soup.verts + shift, b.soup.faces), scope=b.scope))
    return out, list(dict.fromkeys(notes)), list(dict.fromkeys(skipped)), count, layout
