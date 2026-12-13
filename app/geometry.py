# SPDX-License-Identifier: AGPL-3.0-only
# Parts of this file are ported from Layerling (https://github.com/henmedia/layerling),
# Copyright Layerling contributors, licensed AGPL-3.0-only. See LICENSES/AGPL-3.0.txt.
"""
Builds printable bodies from a Layerling design, with edited text and colours.

Coordinates: Layerling works Y-up (x right, y up, z towards the viewer). 3MF is Z-up.
Every body here is built in a local Z-up frame (X = x, Y = -z, Z = y) and placed with
Layerling's own placement (editorMeshCore.shapePlacementOf): mirror, Euler XYZ rotation
about the body's middle, then the position, with the foot at `elevation`.
"""
from __future__ import annotations

import copy
import math
import re
from dataclasses import dataclass, field

import manifold3d as m3d
import numpy as np

from typeface import FontRegistry, layout_text

JOIN = {"round": m3d.JoinType.Round, "bevel": m3d.JoinType.Square, "miter": m3d.JoinType.Miter}
MITER_LIMIT = 4
KEYRING_TAB_WALL = 1.75
DEFAULT_ROUNDED_BOX_CORNER_FILLET = 5
LAYOUT_SIZE = 20
DEFAULT_COLOR = "#D97813"

# Y-up <-> Z-up
C = np.array([[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]], dtype=float)
C_INV = np.linalg.inv(C)


# ---------------------------------------------------------------------------
# Matrices (Layerling / three.js frame, Y-up)
# ---------------------------------------------------------------------------

def _t(x, y, z):
    m = np.eye(4)
    m[:3, 3] = (x, y, z)
    return m


def _s(x, y, z):
    return np.diag([x, y, z, 1.0])


def _euler_xyz(rx, ry, rz):
    a, b, c = math.radians(rx), math.radians(ry), math.radians(rz)
    ca, sa, cb, sb, cc, sc = math.cos(a), math.sin(a), math.cos(b), math.sin(b), math.cos(c), math.sin(c)
    rx_m = np.array([[1, 0, 0, 0], [0, ca, -sa, 0], [0, sa, ca, 0], [0, 0, 0, 1]])
    ry_m = np.array([[cb, 0, sb, 0], [0, 1, 0, 0], [-sb, 0, cb, 0], [0, 0, 0, 1]])
    rz_m = np.array([[cc, -sc, 0, 0], [sc, cc, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])
    return rx_m @ ry_m @ rz_m


def _num(value, default=0.0):
    try:
        v = float(value)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def width_of(s):
    return _num(s.get("width"), _num(s.get("size"), 10))


def depth_of(s):
    return _num(s.get("depth"), _num(s.get("size"), 10))


def placement(s):
    """Layerling's placement of a body's local frame (x/z centred, y from 0 to height) in its parent."""
    h = _num(s.get("height"), 1)
    sign = lambda flag: -1.0 if flag else 1.0
    return (
        _t(_num(s.get("x")), _num(s.get("elevation")) + h / 2, _num(s.get("z")))
        @ _euler_xyz(_num(s.get("rotationX")), _num(s.get("rotation")), _num(s.get("rotationZ")))
        @ _s(sign(s.get("mirrorX")), sign(s.get("mirrorY")), sign(s.get("mirrorZ")))
        @ _t(0, -h / 2, 0)
    )


def group_content_scale(g):
    """groupScale.groupedContentScale: a resized group stretches its parts."""
    def ratio(size, base):
        base = _num(base, 0)
        return size / base if base > 1e-6 else 1.0
    return _s(ratio(width_of(g), g.get("groupedBaseWidth")), ratio(_num(g.get("height"), 1), g.get("groupedBaseHeight")),
              ratio(depth_of(g), g.get("groupedBaseDepth")))


def _zup(matrix_yup):
    """A Y-up placement as a matrix that takes local Z-up coordinates to world Z-up coordinates."""
    return C @ matrix_yup @ C_INV


def _apply(manifold: m3d.Manifold, matrix_yup) -> m3d.Manifold:
    mz = _zup(matrix_yup)
    return manifold.transform(mz[:3, :4])


# ---------------------------------------------------------------------------
# 2D helpers (CrossSections are in local X = x, Y = -z)
# ---------------------------------------------------------------------------

def _cs_empty(cs):
    return cs is None or cs.is_empty() or cs.area() <= 1e-9


def _union(sections):
    sections = [s for s in sections if s is not None and not s.is_empty()]
    if not sections:
        return None
    if len(sections) == 1:
        return sections[0]
    return m3d.CrossSection.batch_boolean(sections, m3d.OpType.Add)


def _rect(x0, y0, x1, y1):
    xa, xb, ya, yb = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
    return m3d.CrossSection([[(xa, ya), (xb, ya), (xb, yb), (xa, yb)]])


def _disc(cx, cy, r):
    return m3d.CrossSection.circle(r, 64).translate((cx, cy))


def _without_holes(cs):
    def area(ring):
        a = 0.0
        n = len(ring)
        for i in range(n):
            x0, y0 = ring[i]
            x1, y1 = ring[(i + 1) % n]
            a += x0 * y1 - x1 * y0
        return a / 2
    outers = [np.asarray(r) for r in cs.to_polygons() if area(np.asarray(r)) > 0]
    return m3d.CrossSection(outers) if outers else cs


# ---------------------------------------------------------------------------
# Text (port of textGeometry.ts / textFill.ts / sketchStroke.ts for straight text)
# ---------------------------------------------------------------------------

def _stroke(s):
    st = s.get("textStroke")
    if not isinstance(st, dict):
        return None
    w = _num(st.get("width"), 0)
    if w <= 0:
        return None
    align = st.get("align") if st.get("align") in ("inside", "outside", "center", "grow", "shrink") else "center"
    join = st.get("join") if st.get("join") in ("round", "bevel", "miter") else "miter"
    return {"width": max(0.05, min(500, w)), "align": align, "join": join}


def fill_extent(s):
    st = _stroke(s)
    if not st:
        return 0.0
    if st["align"] in ("outside", "grow"):
        return st["width"]
    if st["align"] == "center":
        return st["width"] / 2
    return 0.0


def _keyring(s):
    k = s.get("textKeyring")
    if s.get("textCurved") or not isinstance(k, dict):
        return None
    d = _num(k.get("diameter"), 0)
    if d <= 0:
        return None
    out = {
        "side": k.get("side") if k.get("side") in ("left", "right", "top") else "left",
        "diameter": min(20, max(1, d)),
        "offset": _num(k.get("offset")),
        "along": _num(k.get("along")),
        "ear": bool(k.get("ear")),
    }
    f = k.get("free")
    if isinstance(f, dict):
        out["free"] = {
            "ax": -1 if _num(f.get("ax"), 1) < 0 else 1, "az": -1 if _num(f.get("az"), 1) < 0 else 1,
            "dx": _num(f.get("dx")), "dz": _num(f.get("dz")), "angle": _num(f.get("angle")) % 360, "length": max(0, _num(f.get("length"))),
        }
    return out


def ear_radius(d):
    return d / 2 + KEYRING_TAB_WALL


def _free_strip(cx, cz, d, free):
    r = ear_radius(d)
    a = math.radians(free["angle"])
    along = (math.cos(a), math.sin(a))
    across = (-along[1], along[0])
    end = (cx + along[0] * free["length"], cz + along[1] * free["length"])
    corner = lambda p, sgn: (p[0] + sgn * across[0] * r, p[1] + sgn * across[1] * r)
    return [corner((cx, cz), -1), corner(end, -1), corner(end, 1), corner((cx, cz), 1)]


def _free_extent(d, free):
    r = ear_radius(d)
    strip = _free_strip(0, 0, d, free)
    xs = [p[0] for p in strip]
    zs = [p[1] for p in strip]
    return min(-r, *xs), max(r, *xs), min(-r, *zs), max(r, *zs)


def keyring_reaches(s):
    none = {"left": 0.0, "right": 0.0, "top": 0.0, "bottom": 0.0}
    k = _keyring(s)
    if not k or not k["ear"]:
        return none
    ext = fill_extent(s)
    if "free" in k:
        f = k["free"]
        min_x, max_x, min_z, max_z = _free_extent(k["diameter"], f)
        return {
            "left": max(0, -(f["dx"] + min_x) - ext) if f["ax"] < 0 else 0,
            "right": max(0, f["dx"] + max_x - ext) if f["ax"] > 0 else 0,
            "top": max(0, -(f["dz"] + min_z) - ext) if f["az"] < 0 else 0,
            "bottom": max(0, f["dz"] + max_z - ext) if f["az"] > 0 else 0,
        }
    reach = max(0.0, k["offset"] + ear_radius(k["diameter"]) - ext)
    out = dict(none)
    out[k["side"]] = reach
    return out


def letter_box(s):
    ext = fill_extent(s)
    r = keyring_reaches(s)
    return (max(1.0, width_of(s) - 2 * ext - r["left"] - r["right"]),
            max(1.0, depth_of(s) - 2 * ext - r["top"] - r["bottom"]))


def letter_offset(s):
    r = keyring_reaches(s)
    return ((r["left"] - r["right"]) / 2, (r["top"] - r["bottom"]) / 2)


def _fit_scale(s, letters, ink):
    x = letters[0] / ink[0]
    y = letters[1] / ink[1]
    if s.get("textStretch") and not s.get("textCurved"):
        return x, y
    k = min(x, y)
    return k, k


def _display_text(s):
    text = s.get("text")
    text = "TEXT" if text is None else str(text)
    return text.strip() or " "


def text_glyphs(s, fonts: FontRegistry):
    font_name = s.get("font") or "Multilanguage"
    font = fonts.get(font_name)
    divisions = 1 if font_name == "Stencil" else 8
    spacing = max(-50.0, min(300.0, _num(s.get("textSpacing"))))
    glyphs = layout_text(font, _display_text(s), LAYOUT_SIZE, spacing=spacing,
                         kerning=bool(s.get("textKerning")) and not s.get("textVertical"),
                         vertical=bool(s.get("textVertical")), divisions=divisions)
    return glyphs


def ink_box(glyphs):
    pts = np.array([p for g in glyphs for r in g for p in r]) if glyphs else np.zeros((0, 2))
    if not len(pts):
        return None
    return pts[:, 0].min(), pts[:, 0].max(), pts[:, 1].min(), pts[:, 1].max()


def resize_text_keeping_letter_size(original, edited, fonts):
    """
    The box a text needs for new words at the letter size it had: Layerling fits text into
    its box, so new words in the old box would grow or shrink. The fit scale of the old
    words is kept and the box follows the new words; the letters' middle stays put.
    """
    old = ink_box(text_glyphs(original, fonts))
    new = ink_box(text_glyphs(edited, fonts))
    if not old or not new:
        return edited
    sx, sy = _fit_scale(original, letter_box(original), (max(1, old[1] - old[0]), max(1, old[3] - old[2])))
    letters_w = sx * max(1, new[1] - new[0])
    letters_d = sy * max(1, new[3] - new[2])
    ext = fill_extent(edited)
    r = keyring_reaches(edited)
    edited["width"] = letters_w + 2 * ext + r["left"] + r["right"]
    edited["depth"] = letters_d + 2 * ext + r["top"] + r["bottom"]
    edited["size"] = max(edited["width"], edited["depth"])
    return edited


def text_region(s, fonts: FontRegistry):
    """The 2D outline a straight text fills (in local X = x, Y = -z), or None."""
    glyphs = text_glyphs(s, fonts)
    box = ink_box(glyphs)
    if not box:
        return None
    min_x, max_x, min_y, max_y = box
    letters = letter_box(s)
    sx, sy = _fit_scale(s, letters, (max(1, max_x - min_x), max(1, max_y - min_y)))
    off = letter_offset(s)
    cx = -(sx * (min_x + max_x)) / 2 + off[0]
    cz_ = (sy * (min_y + max_y)) / 2 + off[1]

    def mapped(ring):
        # workplane x/z, then local Y = -z
        return [(sx * x + cx, -(-sy * y + cz_)) for x, y in ring]

    pieces = []
    for g in glyphs:
        rings = [mapped(r) for r in g if len(r) >= 3]
        if rings:
            pieces.append(m3d.CrossSection.even_odd(rings))
    region = _union(pieces)
    if _cs_empty(region):
        return None
    st = _stroke(s)
    if st:
        join = JOIN[st["join"]]

        def grow(delta):
            return region if delta == 0 else region.offset(delta, join, MITER_LIMIT, 48)
        if st["align"] == "grow":
            region = grow(st["width"])
        elif st["align"] == "shrink":
            region = grow(-st["width"])
        else:
            outer, inner = {"inside": (0, -st["width"]), "outside": (st["width"], 0)}.get(st["align"], (st["width"] / 2, -st["width"] / 2))
            region = grow(outer) - grow(inner)
    region = _with_ear(s, region)
    if s.get("textSilhouette"):
        region = _without_holes(region)
    region = _with_hole(s, region).simplify(1e-6)
    return None if _cs_empty(region) else region


def _keyring_centre(s):
    """Middle of the key ring hole in workplane x/z about the shape's centre (textKeyringCenter)."""
    k = _keyring(s)
    if not k:
        return None
    letters = letter_box(s)
    off = letter_offset(s)
    if "free" in k:
        f = k["free"]
        return off[0] + f["ax"] * letters[0] / 2 + f["dx"], off[1] + f["az"] * letters[1] / 2 + f["dz"]
    side, along = k["side"], k["along"]
    mx, mz = (off[0] + along, off[1]) if side == "top" else (off[0], off[1] - along)
    if side == "top":
        return mx, mz - letters[1] / 2 - k["offset"]
    direction = 1 if side == "right" else -1
    return mx + direction * (letters[0] / 2 + k["offset"]), mz


def _with_hole(s, region):
    k = _keyring(s)
    c = _keyring_centre(s)
    if not k or c is None:
        return region
    return region - _disc(c[0], -c[1], k["diameter"] / 2)


def _with_ear(s, region):
    k = _keyring(s)
    c = _keyring_centre(s)
    if not k or c is None or not k["ear"]:
        return region
    r = ear_radius(k["diameter"])
    cx, cy = c[0], -c[1]
    if "free" in k:
        strip = [(x, -z) for x, z in _free_strip(c[0], c[1], k["diameter"], k["free"])]
        return region + m3d.CrossSection([strip]) + _disc(cx, cy, r)
    if region.is_empty():
        return region
    (bx0, by0), (bx1, by1) = _bounds(region)
    top = k["side"] == "top"
    band = _rect(cx - r, by0, cx + r, by1) if top else _rect(bx0, cy - r, bx1, cy + r)
    near = region ^ band
    off = letter_offset(s)
    if near.is_empty():
        inner = -off[1] if top else off[0]
    else:
        (nx0, ny0), (nx1, ny1) = _bounds(near)
        if k["side"] == "right":
            inner = nx1 - r
        elif k["side"] == "left":
            inner = nx0 + r
        else:
            inner = ny1 - r  # towards -z is +Y here
    tab = _rect(cx - r, inner, cx + r, cy) if top else _rect(inner, cy - r, cx, cy + r)
    return region + tab + _disc(cx, cy, r)


def _bounds(cs):
    b = cs.bounds()
    # manifold3d returns (min_x, min_y, max_x, max_y)
    return (b[0], b[1]), (b[2], b[3])


# ---------------------------------------------------------------------------
# Text on a name tag's back (port of tagBack.ts / textFill.textBackInside)
# ---------------------------------------------------------------------------

DEFAULT_BACK_SIZE, MIN_BACK_SIZE, MAX_BACK_SIZE, MIN_FITTED_BACK_SIZE = 4.0, 2.0, 20.0, 2.5
DEFAULT_BACK_DEPTH, MIN_BACK_DEPTH, MAX_BACK_DEPTH = 0.8, 0.2, 3.0
MAX_BACK_LINES, MAX_BACK_LENGTH = 6, 200
BACK_EDGE_MARGIN, LINE_PITCH, FIT_STEP, MOST_TRIES = 1.0, 1.6, 0.25, 12


def tag_back_lines(text):
    lines = [line.strip() for line in re.split(r"\r?\n", (text or "")[:MAX_BACK_LENGTH])]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return lines[:MAX_BACK_LINES]


def normalize_tag_back(value):
    if not isinstance(value, dict):
        return None
    text = value.get("text") if isinstance(value.get("text"), str) else ""
    text = text[:MAX_BACK_LENGTH]
    if not tag_back_lines(text):
        return None
    size = _num(value.get("size"), DEFAULT_BACK_SIZE)
    depth = _num(value.get("depth"), DEFAULT_BACK_DEPTH)
    font = value.get("ownFont") or value.get("font") or None
    return {"text": text, "size": min(MAX_BACK_SIZE, max(MIN_BACK_SIZE, size)),
            "depth": min(MAX_BACK_DEPTH, max(MIN_BACK_DEPTH, depth)), "font": font}


def tag_back_region(back, middle, fonts):
    """The back text, mirrored to read from the back, lines centred, the block centred on `middle` (local X/Y)."""
    lines = tag_back_lines(back["text"])
    if not lines:
        return None
    font = fonts.get(back.get("font"))
    cap1 = font.cap_height(1.0)
    scale = back["size"] / cap1
    pitch = back["size"] * LINE_PITCH
    pieces = []
    for row, line in enumerate(lines):
        if not line:
            continue
        glyphs = layout_text(font, line, scale)
        pts = [p for g in glyphs for r in g for p in r]
        if not pts:
            continue
        xs = [p[0] for p in pts]
        shift = -(min(xs) + max(xs)) / 2
        baseline = -row * pitch
        for g in glyphs:
            # Layerling's frame: (-(x+shift), -(y+baseline)); here Y = -z
            rings = [[(-(x + shift), y + baseline) for x, y in r] for r in g if len(r) >= 3]
            if rings:
                pieces.append(m3d.CrossSection.even_odd(rings))
    block = _union(pieces)
    if _cs_empty(block):
        return None
    (x0, y0), (x1, y1) = _bounds(block)
    return block.translate((middle[0] - (x0 + x1) / 2, middle[1] - (y0 + y1) / 2))


def _back_in_room(back_cs, room, most, moves):
    if back_cs is None or back_cs.is_empty():
        return {"region": None, "clipped": False}
    whole = back_cs.area()
    if not moves:
        inside = back_cs ^ room
        return {"region": inside if inside.area() > 0 else None, "clipped": inside.area() < whole * 0.995}

    def in_room(dy):
        return (back_cs.translate((0, dy)) if dy else back_cs) ^ room
    centred = in_room(0)
    centred_kept = centred.area()
    if centred_kept >= whole * 0.995:
        return {"region": centred, "clipped": False}
    (bx0, by0), (bx1, by1) = _bounds(back_cs)
    (rx0, ry0), (rx1, ry1) = _bounds(room)
    lowest, highest = ry0 - by0, ry1 - by1
    if bx1 - bx0 <= rx1 - rx0 and lowest <= highest:
        places = []
        dy = math.ceil(lowest / FIT_STEP) * FIT_STEP
        while dy <= highest + 1e-9:
            places.append(dy)
            dy += FIT_STEP
        if not places:
            places.append((lowest + highest) / 2)
        places.sort(key=abs)
        for dy in places:
            if not dy:
                continue
            moved = in_room(dy)
            if moved.area() >= whole * 0.995:
                return {"region": moved, "clipped": False}
    if not most:
        return {"region": centred if centred_kept > 0 else None, "clipped": True}
    middle = (by0 + by1) / 2
    lo, hi = ry0 - middle, ry1 - middle
    best, kept, best_at = centred, centred_kept, 0.0

    def try_at(dy):
        nonlocal best, kept, best_at
        moved = in_room(dy)
        if moved.area() > kept + whole * 0.001:
            best, kept, best_at = moved, moved.area(), dy
    step = max(FIT_STEP, (hi - lo) / MOST_TRIES)
    dy = lo
    while dy <= hi + 1e-9:
        try_at(dy)
        dy += step
    around = best_at
    fine = FIT_STEP
    while fine < step:
        try_at(around - fine)
        try_at(around + fine)
        fine += FIT_STEP
    if kept < centred_kept + whole * 0.02:
        best = centred
    return {"region": None if best.is_empty() else best, "clipped": True}


def fitted_back_inside(back, middle, plate, fonts):
    room = plate.offset(-BACK_EDGE_MARGIN, m3d.JoinType.Round, 2, 12)
    moves = len(tag_back_lines(back["text"])) > 1

    def text(tenths):
        return tag_back_region(dict(back, size=tenths / 10), middle, fonts)
    asked_text = tag_back_region(back, middle, fonts)
    asked = _back_in_room(asked_text, room, False, moves)
    top = math.floor(back["size"] * 10 + 1e-6)
    floor = min(top, round(MIN_FITTED_BACK_SIZE * 10))
    if not asked["clipped"]:
        return asked
    if floor >= top or asked_text is None:
        return _back_in_room(asked_text, room, True, moves)
    (bx0, by0), (bx1, by1) = _bounds(asked_text)
    (rx0, ry0), (rx1, ry1) = _bounds(room)
    scale = min((rx1 - rx0) / max(1e-9, bx1 - bx0), (ry1 - ry0) / max(1e-9, by1 - by0))
    high = min(top + 1 if back["size"] * 10 > top else top, math.floor(back["size"] * 10 * scale) + 2)
    if high <= floor:
        return dict(_back_in_room(text(floor), room, True, moves), size=floor / 10)
    smallest = _back_in_room(text(floor), room, False, moves)
    if smallest["clipped"]:
        return dict(_back_in_room(text(floor), room, True, moves), size=floor / 10)
    low, fits = floor, smallest
    while high - low > 1:
        tenths = (low + high) // 2
        tried = _back_in_room(text(tenths), room, False, moves)
        if tried["clipped"]:
            high = tenths
        else:
            low, fits = tenths, tried
    return dict(fits, size=low / 10)


def text_plate_region(s, fonts):
    """The layer's outline without its key ring ear, where the letters stand: what the back text stays inside."""
    plain = {k: v for k, v in s.items() if k not in ("textKeyring", "textFlush", "textBack", "textBackFill")}
    lw, ld = letter_box(s)
    reach = fill_extent(s)
    plain["width"], plain["depth"] = lw + 2 * reach, ld + 2 * reach
    plain["size"] = max(plain["width"], plain["depth"])
    region = text_region(plain, fonts)
    if region is None:
        return None
    off = letter_offset(s)
    return region.translate((off[0], -off[1])) if (off[0] or off[1]) else region


def text_back_inside(s, back, fonts):
    plate = text_plate_region(s, fonts)
    if plate is None:
        return {"region": None, "clipped": False}
    off = letter_offset(s)
    return fitted_back_inside(back, (off[0], -off[1]), plate, fonts)


# ---------------------------------------------------------------------------
# Primitives (local Z-up: centred on X/Y, Z from 0 to height)
# ---------------------------------------------------------------------------

def _round_sides(s, w, d):
    if s.get("sides"):
        return max(3, int(_num(s.get("sides"), 64)))
    radius = max(0.01, max(w, d) / 2)
    needed = math.pi / math.acos(max(-1, min(1, 1 - 0.005 / radius)))
    return int(min(512, max(24, math.ceil(needed / 4) * 4)))


def _rounded_rect(w, d, radii):
    """Corners: back left, back right, front right, front left (back = -z = +Y)."""
    hw, hd = w / 2, d / 2
    lim = min(hw, hd)
    bl, br, fr, fl = [max(0.0, min(lim, r)) for r in radii]
    pts = []

    def arc(cx, cy, r, a0, a1):
        if r <= 1e-6:
            pts.append((cx, cy))
            return
        n = max(4, int(math.ceil(r * 4)))
        n = min(n, 32)
        for i in range(n + 1):
            a = a0 + (a1 - a0) * i / n
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    arc(hw - fr, -hd + fr, fr, -math.pi / 2, 0)          # front right
    arc(hw - br, hd - br, br, 0, math.pi / 2)            # back right
    arc(-hw + bl, hd - bl, bl, math.pi / 2, math.pi)     # back left
    arc(-hw + fl, -hd + fl, fl, math.pi, 1.5 * math.pi)  # front left
    return m3d.CrossSection([pts])


def _polygon(n, w, d, flat):
    pts = []
    start = math.pi / 2 + (math.pi / n if flat else 0)
    for i in range(n):
        a = start + 2 * math.pi * i / n
        pts.append((math.cos(a), math.sin(a)))
    arr = np.array(pts)
    arr[:, 0] *= w / max(1e-9, arr[:, 0].max() - arr[:, 0].min())
    arr[:, 1] *= d / max(1e-9, arr[:, 1].max() - arr[:, 1].min())
    arr[:, 0] -= (arr[:, 0].max() + arr[:, 0].min()) / 2
    arr[:, 1] -= (arr[:, 1].max() + arr[:, 1].min()) / 2
    return m3d.CrossSection([arr])


SUPPORTED_KINDS = {"text", "box", "roundedBox", "cylinder", "ellipse", "cone", "polygon", "sphere", "halfSphere", "tube", "mesh"}


def primitive_local(s, fonts, notes):
    """The body of one shape in its local Z-up frame, or None."""
    kind = s.get("kind")
    w, d, h = width_of(s), depth_of(s), _num(s.get("height"), 1)
    if w <= 0 or d <= 0 or h <= 0:
        return None
    if s.get("cadBrep") or s.get("edgeTreatmentHistory"):
        notes.append(f"'{s.get('name')}': rounded/chamfered edges are not reproduced")
    if kind == "text":
        if s.get("textCurved"):
            notes.append(f"'{s.get('name')}': curved text is not supported - skipped")
            return None
        for key, label in (("textLogo", "logo"), ("textEdge", "letter edge"), ("textFlush", "flush layers")):
            if s.get(key):
                notes.append(f"'{s.get('name')}': {label} is not reproduced")
        back = normalize_tag_back(s.get("textBack"))
        if back:
            inside = text_back_inside(s, back, fonts)
            if s.get("textBackFill"):
                pass
            elif inside.get("clipped"):
                notes.append(f"'{s.get('name')}': the back text does not fit and is cut off at the edge")
            elif inside.get("size"):
                notes.append(f"'{s.get('name')}': the back text was made smaller ({inside['size']:.1f} mm) to fit")
            if s.get("textBackFill"):
                region = inside.get("region")
                return region.extrude(max(1e-3, h)) if region else None
            region = text_region(s, fonts)
            if not region:
                return None
            solid = region.extrude(h)
            if inside.get("region"):
                solid = solid - inside["region"].extrude(back["depth"] + 0.01).translate((0, 0, -0.01))
            return solid
        region = text_region(s, fonts)
        return region.extrude(h) if region else None
    if kind == "box":
        return m3d.Manifold.cube((w, d, h)).translate((-w / 2, -d / 2, 0))
    if kind == "roundedBox":
        radii = s.get("cornerFillets")
        if not (isinstance(radii, list) and len(radii) == 4):
            r = _num(s.get("cornerFillet"), DEFAULT_ROUNDED_BOX_CORNER_FILLET)
            radii = [r] * 4
        if _num(s.get("topBottomFillet")) > 0 or _num(s.get("bottomFillet")) > 0:
            notes.append(f"'{s.get('name')}': top/bottom edge rounding is not reproduced")
        return _rounded_rect(w, d, [_num(r) for r in radii]).extrude(h)
    if kind in ("cylinder", "ellipse"):
        n = _round_sides(s, w, d)
        return m3d.CrossSection.circle(0.5, n).scale((w, d)).extrude(h)
    if kind == "tube":
        n = _round_sides(s, w, d)
        wall = _num(s.get("bevel"), min(w, d) * 0.1)
        outer = m3d.CrossSection.circle(0.5, n).scale((w, d))
        iw, idp = w - 2 * wall, d - 2 * wall
        if iw > 0 and idp > 0:
            outer = outer - m3d.CrossSection.circle(0.5, n).scale((iw, idp))
        return outer.extrude(h)
    if kind == "cone":
        n = _round_sides(s, w, d)
        base = _num(s.get("baseRadius"), w / 2)
        top = _num(s.get("topRadius"), 0)
        return m3d.Manifold.cylinder(h, base, top, n).scale((1, d / max(0.001, w), 1))
    if kind == "polygon":
        n = max(3, int(_num(s.get("sides"), 6)))
        if _num(s.get("cornerFillet")) > 0:
            notes.append(f"'{s.get('name')}': rounded polygon corners are not reproduced")
        return _polygon(n, w, d, bool(s.get("polygonFlat"))).extrude(h)
    if kind == "sphere":
        return m3d.Manifold.sphere(0.5, 64).scale((w, d, h)).translate((0, 0, h / 2))
    if kind == "halfSphere":
        ball = m3d.Manifold.sphere(1, 64).scale((w / 2, d / 2, h))
        return ball.trim_by_plane((0, 0, 1), 0)
    return None


def mesh_local(s):
    """A baked/imported mesh in its local Z-up frame, as Layerling scales it."""
    soup = s.get("_mesh")
    if soup is None or not len(soup):
        return None
    w, d, h = width_of(s), depth_of(s), _num(s.get("height"), 1)
    pts = soup.copy()
    if s.get("_meshApproximate"):
        lo, hi = pts.min(axis=0), pts.max(axis=0)
        span = np.maximum(hi - lo, 1e-9)
        scale = np.array([w, h, d]) / span
    else:
        bw, bh, bd = (_num(v, 0) for v in s.get("_meshBase") or (0, 0, 0))
        span = pts.max(axis=0) - pts.min(axis=0)
        bw = bw if bw > 1e-9 else max(span[0], 1e-9)
        bh = bh if bh > 1e-9 else max(span[1], 1e-9)
        bd = bd if bd > 1e-9 else max(span[2], 1e-9)
        scale = np.array([w / bw, h / bh, d / bd])
    pts = pts * scale
    zup = np.column_stack([pts[:, 0], -pts[:, 2], pts[:, 1]])
    return Soup.from_triangles(zup)


# ---------------------------------------------------------------------------
# Meshes
# ---------------------------------------------------------------------------

@dataclass
class Soup:
    verts: np.ndarray
    faces: np.ndarray

    @staticmethod
    def from_triangles(tris: np.ndarray) -> "Soup":
        rounded = np.round(tris, 6)
        uniq, inverse = np.unique(rounded, axis=0, return_inverse=True)
        faces = inverse.reshape(-1, 3)
        keep = (faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])
        return Soup(uniq.astype(float), faces[keep].astype(np.int64))

    @staticmethod
    def from_manifold(mf: m3d.Manifold) -> "Soup":
        mesh = mf.to_mesh()
        v = np.asarray(mesh.vert_properties)[:, :3].astype(float)
        f = np.asarray(mesh.tri_verts).astype(np.int64)
        return Soup(v, f)

    def transformed(self, matrix_yup) -> "Soup":
        mz = _zup(matrix_yup)
        v = self.verts @ mz[:3, :3].T + mz[:3, 3]
        f = self.faces
        if np.linalg.det(mz[:3, :3]) < 0:
            f = f[:, [0, 2, 1]]
        return Soup(v, f)

    def to_manifold(self):
        try:
            mesh = m3d.Mesh(vert_properties=self.verts.astype(np.float32), tri_verts=self.faces.astype(np.uint32))
            mf = m3d.Manifold(mesh)
            return None if mf.is_empty() else mf
        except Exception:
            return None

    def bounds(self):
        return self.verts.min(axis=0), self.verts.max(axis=0)


@dataclass
class Body:
    id: str
    name: str
    color: str
    soup: Soup
    scope: str | None = None
    text_ids: list = field(default_factory=list)


# ---------------------------------------------------------------------------
# The design
# ---------------------------------------------------------------------------

def normalize_color(value, fallback=DEFAULT_COLOR):
    if isinstance(value, str) and len(value) == 7 and value.startswith("#"):
        try:
            int(value[1:], 16)
            return value.upper()
        except ValueError:
            pass
    return fallback.upper()


SWAP_LABEL_ROOM_TRIM = 2 * (1.0 - 0.4 + 0.4)  # lips over the label's ends plus the edge margin, both ends
SWAP_LABEL_EDGE = 0.4
MIN_GRIDFINITY_LETTER = 3.0


def _all_shapes(shapes):
    for s in shapes:
        yield s
        yield from _all_shapes(s.get("groupedShapes") or [])


def walk_texts(shapes, out=None, layered_parent=None, label_parent=None):
    """
    Every text shape, with the name tag it is a layer of (its layers share their words) or the
    Gridfinity swappable label it is printed on.
    """
    out = [] if out is None else out
    for s in shapes:
        if s.get("kind") == "text" and not s.get("hidden") and not s.get("textBackFill") and not (s.get("textLogo") or {}).get("draw") == "only":
            out.append({"shape": s, "layered": layered_parent, "label": label_parent})
        children = s.get("groupedShapes")
        if children:
            walk_texts(children, out,
                       s.get("id") if s.get("layeredText") else layered_parent,
                       s if s.get("gridfinityLabelOf") else label_parent)
    return out


def fit_swap_label_text(original, edited, label_bundle, bins, fonts):
    """A swappable Gridfinity label's letters fitted into the label's room, as Layerling fits them."""
    plate = next((c for c in label_bundle.get("groupedShapes") or [] if c.get("kind") != "text"), None)
    if plate is None:
        return edited, None
    room_len = width_of(plate) - SWAP_LABEL_ROOM_TRIM
    room_h = _num(plate.get("height"), 0) - 2 * SWAP_LABEL_EDGE
    ink = ink_box(text_glyphs(edited, fonts))
    if not ink or room_len <= 0 or room_h <= 0:
        return edited, None
    ink_w, ink_h = max(1e-6, ink[1] - ink[0]), max(1e-6, ink[3] - ink[2])
    scale = min(room_len / ink_w, room_h / ink_h)
    capital = fonts.get(edited.get("font")).cap_height(LAYOUT_SIZE)
    letter_size = _num((bins.get(label_bundle.get("gridfinityLabelOf")) or {}).get("gridfinityLabelTextSize"), 0)
    if letter_size > 0:
        scale = min(scale, max(MIN_GRIDFINITY_LETTER, letter_size) / capital)
    edited["width"], edited["depth"] = ink_w * scale, ink_h * scale
    edited["size"] = max(edited["width"], edited["depth"])
    note = None
    if capital * scale < MIN_GRIDFINITY_LETTER - 1e-9:
        note = f"Label '{edited.get('text')}': capitals come out under 3 mm (Layerling would leave this text out)"
    return edited, note


def apply_text_edits(shapes, edits, fonts, keep_size=True):
    """A copy of the tree with the edited words, fonts and back texts put in. Returns (shapes, edited ids, notes)."""
    edited_ids, notes = set(), []
    bins = {s.get("id"): s for s in _all_shapes(shapes) if s.get("kind") == "gridfinity"}

    def visit(s, layered, label):
        s = dict(s)
        if s.get("groupedShapes"):
            lay = s.get("id") if s.get("layeredText") else layered
            lab = s if s.get("gridfinityLabelOf") else label
            s["groupedShapes"] = [visit(c, lay, lab) for c in s["groupedShapes"]]
            if any(c.get("_edited") or c.get("_containsEdit") for c in s["groupedShapes"]):
                s["_containsEdit"] = True
        if s.get("kind") != "text":
            return s
        edit = edits.get(s.get("id")) or (edits.get(layered) if layered else None)
        if not edit:
            return s
        new = dict(s)
        if edit.get("text") is not None:
            new["text"] = str(edit["text"]).replace("\r\n", "\n")
        if edit.get("font"):
            new["font"] = edit["font"]
        if edit.get("back") is not None and isinstance(s.get("textBack"), dict):
            new["textBack"] = dict(s["textBack"], text=str(edit["back"]).replace("\r\n", "\n")[:MAX_BACK_LENGTH])
        words_changed = new.get("text") != s.get("text") or new.get("font") != s.get("font")
        if words_changed and not new.get("textCurved"):
            if label is not None:
                new, note = fit_swap_label_text(s, new, label, bins, fonts)
                if note:
                    notes.append(note)
            elif keep_size:
                new = resize_text_keeping_letter_size(s, new, fonts)
        first_line = lambda t: (t or "").strip().split("\n")[0].strip()
        if words_changed and s.get("name") and first_line(s.get("name")) == first_line(s.get("text")):
            new["name"] = first_line(new.get("text")) or s.get("name")
        if words_changed or new.get("textBack") != s.get("textBack"):
            new["_edited"] = True
            edited_ids.add(s.get("id"))
        return new

    return [visit(s, None, None) for s in shapes], edited_ids, notes


class Builder:
    def __init__(self, fonts: FontRegistry):
        self.fonts = fonts
        self.notes: list[str] = []
        self.skipped: list[str] = []

    # One shape's solid (manifold) in its parent frame, for booleans.
    def solid(self, s, parent):
        m = parent @ placement(s)
        if s.get("groupedShapes"):
            return self.group_solid(s, parent)
        if s.get("kind") == "mesh" or s.get("_mesh") is not None:
            soup = mesh_local(s)
            mf = soup.to_manifold() if soup else None
            return _apply(mf, m) if mf else None
        local = primitive_local(s, self.fonts, self.notes)
        if local is None:
            if s.get("kind") not in SUPPORTED_KINDS and s.get("kind") != "gridfinity":
                self.skipped.append(f"{s.get('name')} ({s.get('kind')})")
            return None
        return _apply(local, m)

    def group_solid(self, g, parent):
        """A (non-bundle) group as one solid: baked mesh, or rebuilt from its parts when a text in it changed."""
        m = parent @ placement(g)
        rebuild = g.get("_containsEdit") or g.get("_mesh") is None
        op = g.get("groupOperation") or "group"
        if rebuild and op in ("group", "bundle"):
            content = m @ group_content_scale(g)
            solids, holes = [], []
            for c in g.get("groupedShapes") or []:
                if c.get("hidden"):
                    continue
                part = self.solid(c, content)
                if part is None:
                    continue
                (holes if c.get("hole") else solids).append(part)
            if solids:
                result = m3d.Manifold.batch_boolean(solids, m3d.OpType.Add)
                if holes:
                    result = result - m3d.Manifold.batch_boolean(holes, m3d.OpType.Add)
                return result
        if rebuild and op not in ("group", "bundle") and g.get("_containsEdit"):
            self.notes.append(f"'{g.get('name')}': a text inside this {op} cannot be changed - the saved body is used")
        soup = mesh_local(g)
        mf = soup.to_manifold() if soup else None
        return _apply(mf, m) if mf else None

    def bodies(self, shapes, overrides_color=None):
        """Every printable body: bundles opened, groups as one body, loose holes cut afterwards."""
        overrides_color = overrides_color or {}
        bodies: list[Body] = []
        holes: list[tuple] = []

        def emit(s, parent, scope):
            if s.get("hidden"):
                return
            children = s.get("groupedShapes")
            if children and s.get("groupOperation") == "bundle" and not s.get("hole"):
                content = parent @ placement(s) @ group_content_scale(s)
                for c in children:
                    emit(c, content, s.get("id"))
                return
            if s.get("hole"):
                mf = self.solid(s, parent)
                if mf is not None:
                    holes.append((mf, scope))
                return
            if children:
                mf = self.group_solid(s, parent)
                soup = Soup.from_manifold(mf) if mf is not None else None
                if soup is None and s.get("_mesh") is not None:
                    local = mesh_local(s)
                    soup = local.transformed(parent @ placement(s)) if local else None
            elif s.get("kind") == "mesh":
                local = mesh_local(s)
                soup = local.transformed(parent @ placement(s)) if local else None
                if soup is None:
                    src = s.get("_meshSource")
                    self.skipped.append(f"{s.get('name')} (its imported {src} file could not be read)" if src else f"{s.get('name')} (mesh without data)")
            else:
                mf = self.solid(s, parent)
                soup = Soup.from_manifold(mf) if mf is not None else None
            if soup is None or not len(soup.faces):
                return
            sid = s.get("id")
            color = normalize_color(overrides_color.get(sid) or s.get("color"))
            bodies.append(Body(id=sid, name=s.get("name") or s.get("kind") or "Body", color=color, soup=soup, scope=scope))

        for s in shapes:
            emit(s, np.eye(4), None)

        if holes:
            for body in bodies:
                lo, hi = body.soup.bounds()
                cutters = []
                for mf, scope in holes:
                    if body.scope is not None and scope == body.scope:
                        continue
                    b = mf.bounding_box()
                    if np.all(np.array(b[:3]) <= hi + 1e-4) and np.all(np.array(b[3:]) >= lo - 1e-4):
                        cutters.append(mf)
                if not cutters:
                    continue
                solid = body.soup.to_manifold()
                if solid is None:
                    self.notes.append(f"'{body.name}': a loose hole could not cut it")
                    continue
                cut = solid - m3d.Manifold.batch_boolean(cutters, m3d.OpType.Add)
                if cut.is_empty():
                    body.soup = Soup(np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64))
                else:
                    body.soup = Soup.from_manifold(cut)
            bodies = [b for b in bodies if len(b.soup.faces)]
        return bodies


def build(design_shapes, fonts, text_edits=None, color_edits=None, keep_size=True):
    shapes, edited, edit_notes = apply_text_edits(design_shapes, text_edits or {}, fonts, keep_size)
    builder = Builder(fonts)
    bodies = builder.bodies(shapes, color_edits or {})
    for s in _all_shapes(shapes):
        if s.get("kind") == "gridfinity" and not s.get("hidden"):
            builder.notes.append(
                f"Gridfinity '{s.get('name')}': the bin itself is not rebuilt here, and letters on its shelves are part of the bin. "
                "Export the bin from Layerling; for labels you can edit here, turn on swappable labels in Layerling.")
    notes = list(dict.fromkeys(edit_notes + builder.notes))
    skipped = list(dict.fromkeys(builder.skipped))
    return bodies, notes, skipped
