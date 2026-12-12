# SPDX-License-Identifier: AGPL-3.0-only
# Parts of this file are ported from Layerling (https://github.com/henmedia/layerling),
# Copyright Layerling contributors, licensed AGPL-3.0-only. See LICENSES/AGPL-3.0.txt.
"""
three.js typeface fonts, laid out the way Layerling lays out its text.

Layerling draws text with three.js typeface JSON fonts (FontLoader / Font.generateShapes).
This module reads the same files and reproduces the layout: glyph outlines sampled with
8 divisions per curve, advances from `ha`, letter spacing, Layerling's optical kerning
(textKerning.ts), multi-line text and vertical (stacked) text.
"""
from __future__ import annotations

import json
import math
import os
import re
from functools import lru_cache

import numpy as np

FONT_DIR = os.path.join(os.path.dirname(__file__), "fonts")

# Layerling's font names -> the typeface files it loads (textFonts.ts).
BUILTIN_FONTS = {
    "Multilanguage": "helvetiker_bold.typeface.json",
    "Sans": "droid_sans_bold.typeface.json",
    "Serif": "droid_serif_bold.typeface.json",
    "Script": "gentilis_bold.typeface.json",
    "Monospace": "droid_sans_mono_regular.typeface.json",
    "Rounded": "optimer_bold.typeface.json",
    "Stencil": "helvetiker_bold.typeface.json",
}
FONT_NAMES = list(BUILTIN_FONTS)

Ring = list  # list[tuple[float, float]]

# ---------------------------------------------------------------------------
# Glyph outlines
# ---------------------------------------------------------------------------


def _sample_quadratic(p0, p1, p2, divisions):
    out = []
    for i in range(1, divisions + 1):
        t = i / divisions
        u = 1 - t
        out.append((u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0], u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]))
    return out


def _sample_cubic(p0, p1, p2, p3, divisions):
    out = []
    for i in range(1, divisions + 1):
        t = i / divisions
        u = 1 - t
        a, b, c, d = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
        out.append((a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0], a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))
    return out


def _parse_outline(outline: str):
    """The glyph's 'o' string as a list of sub-paths of drawing commands (font units)."""
    tokens = outline.split(" ")
    paths, current = [], None
    i = 0
    while i < len(tokens):
        action = tokens[i]
        i += 1
        if action == "m":
            current = [("m", float(tokens[i]), float(tokens[i + 1]))]
            paths.append(current)
            i += 2
        elif action == "l":
            current.append(("l", float(tokens[i]), float(tokens[i + 1])))
            i += 2
        elif action == "q":
            # x y cpx cpy
            current.append(("q", float(tokens[i]), float(tokens[i + 1]), float(tokens[i + 2]), float(tokens[i + 3])))
            i += 4
        elif action == "b":
            # x y cp1x cp1y cp2x cp2y
            current.append(("b",) + tuple(float(tokens[i + k]) for k in range(6)))
            i += 6
        # empty tokens / unknown are skipped
    return paths


def _rings_from_paths(paths, scale, ox, oy, divisions):
    rings = []
    for path in paths:
        pts = []
        last = None
        for cmd in path:
            kind = cmd[0]
            if kind == "m":
                last = (cmd[1] * scale + ox, cmd[2] * scale + oy)
                pts.append(last)
            elif kind == "l":
                p = (cmd[1] * scale + ox, cmd[2] * scale + oy)
                if p != last:
                    pts.append(p)
                last = p
            elif kind == "q":
                end = (cmd[1] * scale + ox, cmd[2] * scale + oy)
                cp = (cmd[3] * scale + ox, cmd[4] * scale + oy)
                for p in _sample_quadratic(last, cp, end, divisions):
                    if p != pts[-1]:
                        pts.append(p)
                last = end
            elif kind == "b":
                end = (cmd[1] * scale + ox, cmd[2] * scale + oy)
                c1 = (cmd[3] * scale + ox, cmd[4] * scale + oy)
                c2 = (cmd[5] * scale + ox, cmd[6] * scale + oy)
                for p in _sample_cubic(last, c1, c2, end, divisions):
                    if p != pts[-1]:
                        pts.append(p)
                last = end
        if len(pts) > 1 and pts[0] == pts[-1]:
            pts.pop()
        if len(pts) >= 3:
            rings.append(pts)
    return rings


# ---------------------------------------------------------------------------
# Fonts
# ---------------------------------------------------------------------------

UNKERNED = re.compile("[ᄀ-ᇿ　-鿿가-힯豈-﫿＀-￯]")
SCAN_LINES = 64
STRENGTH = 0.8
TOLERANCE = 0.06
LINE_CAP = 0.5
FLOOR = 0.07
MAX_KERN = 0.3
KERNING_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


class Typeface:
    def __init__(self, data: dict, name: str = ""):
        self.name = name
        self.data = data
        self.resolution = data.get("resolution") or 1000
        self.glyphs = data.get("glyphs") or {}
        bb = data.get("boundingBox") or {}
        self.y_min = bb.get("yMin", -0.3 * self.resolution)
        self.y_max = bb.get("yMax", self.resolution)
        self.underline = data.get("underlineThickness") or 0
        self._paths = {}
        self._kern = None

    # -- glyphs -------------------------------------------------------------
    def glyph(self, char):
        return self.glyphs.get(char) or self.glyphs.get("?")

    def has(self, char):
        return char in self.glyphs

    def paths(self, char):
        if char not in self._paths:
            g = self.glyph(char)
            self._paths[char] = _parse_outline(g["o"]) if g and g.get("o") else []
        return self._paths[char]

    def glyph_rings(self, char, size, ox=0.0, oy=0.0, divisions=8):
        scale = size / self.resolution
        return _rings_from_paths(self.paths(char), scale, ox, oy, divisions)

    def advance(self, char, size):
        g = self.glyph(char)
        return (g.get("ha", 0) * size / self.resolution) if g else 0.0

    # -- kerning (textKerning.ts) --------------------------------------------
    def _kern_state(self):
        if self._kern is None:
            res = self.resolution
            low, high = self.y_min, self.y_max
            lines = low + (np.arange(SCAN_LINES) + 0.5) * (high - low) / SCAN_LINES
            state = {"lines": lines, "cap": 0.7 * res, "profiles": {}, "pairs": {}, "ref": None}
            self._kern = state
            if self._profile("H") is not None:
                top = 0.0
                for ring in self.glyph_rings("H", res):
                    for _, y in ring:
                        top = max(top, y)
                if top > 0:
                    state["cap"] = top
        return self._kern

    def _profile(self, char):
        state = self._kern
        if char in state["profiles"]:
            return state["profiles"][char]
        profile = None
        g = self.glyphs.get(char)
        if g and g.get("o") and char.strip():
            lines = state["lines"]
            left = np.full(SCAN_LINES, np.nan)
            right = np.full(SCAN_LINES, np.nan)
            for ring in self.glyph_rings(char, self.resolution):
                pts = np.asarray(ring)
                a = pts
                b = np.roll(pts, -1, axis=0)
                for (ax, ay), (bx, by) in zip(a, b):
                    if ay == by:
                        continue
                    lo, hi = min(ay, by), max(ay, by)
                    mask = (lines >= lo) & (lines < hi)
                    if not mask.any():
                        continue
                    xs = ax + (lines[mask] - ay) / (by - ay) * (bx - ax)
                    idx = np.nonzero(mask)[0]
                    cur_l = left[idx]
                    cur_r = right[idx]
                    left[idx] = np.where(np.isnan(cur_l) | (xs < cur_l), xs, cur_l)
                    right[idx] = np.where(np.isnan(cur_r) | (xs > cur_r), xs, cur_r)
            if not np.all(np.isnan(left)):
                profile = (left, right)
        state["profiles"][char] = profile
        return profile

    def _pair_measure(self, first, second):
        state = self._kern
        a = self._profile(first)
        b = self._profile(second)
        if a is None or b is None:
            return None
        advance = (self.glyphs.get(first) or {}).get("ha", 0)
        gap = advance - a[1] + b[0]
        valid = ~np.isnan(gap)
        if not valid.any():
            return None
        g = gap[valid]
        cap = LINE_CAP * state["cap"]
        return float(np.minimum(g, cap).mean()), float(g.min())

    def _reference(self):
        state = self._kern
        if state["ref"] is None:
            letters = [c for c in KERNING_LETTERS if self._profile(c) is not None]
            values = []
            for f in letters:
                for s in letters:
                    m = self._pair_measure(f, s)
                    if m:
                        values.append(m[0])
            values.sort()
            state["ref"] = values[len(values) // 2] if values else 0.0
        return state["ref"]

    def kerning(self, first, second):
        """How far `second` moves towards `first`, in font units (0 or negative)."""
        if not first.strip() or not second.strip():
            return 0.0
        state = self._kern_state()
        key = first + "\0" + second
        if key in state["pairs"]:
            return state["pairs"][key]
        kern = 0.0
        m = self._pair_measure(first, second)
        if m:
            extra = m[0] - self._reference() - TOLERANCE * state["cap"]
            if extra > 0:
                room = max(0.0, m[1] - FLOOR * state["cap"])
                kern = -min(STRENGTH * extra, room, MAX_KERN * state["cap"])
        state["pairs"][key] = kern
        return kern

    def cap_height(self, size):
        top = 0.0
        for ring in self.glyph_rings("H", size):
            for _, y in ring:
                top = max(top, y)
        return top if top > 0 else size * 0.7


def _with_fallback(data: dict, fallback: dict) -> dict:
    """Characters the face lacks borrowed from Sans, scaled to its units (withFallbackGlyphs)."""
    own = data.get("glyphs", {})
    borrowed = fallback.get("glyphs", {})
    missing = [c for c in borrowed if c not in own]
    if not missing:
        return data
    scale = (data.get("resolution") or 1000) / (fallback.get("resolution") or 1000)
    glyphs = dict(own)
    for c in missing:
        g = borrowed[c]
        if scale == 1:
            glyphs[c] = g
            continue
        o = g.get("o")
        if o:
            o = " ".join(tok if (tok == "" or not _is_number(tok)) else repr(float(tok) * scale) for tok in o.split(" "))
        glyphs[c] = {"x_min": (g.get("x_min") or 0) * scale, "x_max": (g.get("x_max") or 0) * scale, "ha": g.get("ha", 0) * scale, "o": o}
    out = dict(data)
    out["glyphs"] = glyphs
    return out


def _is_number(tok):
    try:
        float(tok)
        return True
    except ValueError:
        return False


@lru_cache(maxsize=None)
def _builtin_data(filename):
    with open(os.path.join(FONT_DIR, filename), encoding="utf-8") as fh:
        return json.load(fh)


_builtin_cache: dict = {}


def builtin_font(name: str) -> Typeface:
    name = name if name in BUILTIN_FONTS else "Multilanguage"
    if name not in _builtin_cache:
        data = _builtin_data(BUILTIN_FONTS[name])
        if name != "Sans":
            data = _with_fallback(data, _builtin_data(BUILTIN_FONTS["Sans"]))
        _builtin_cache[name] = Typeface(data, name)
    return _builtin_cache[name]


class FontRegistry:
    """Built-in faces plus the custom fonts a .lyl carries (`fonts` in project.json)."""

    def __init__(self, custom: list | None = None):
        self.custom = {}
        self.custom_names = {}
        for entry in custom or []:
            try:
                fid = entry.get("id")
                data = entry.get("typeface")
                if isinstance(data, dict) and isinstance(data.get("glyphs"), dict) and fid:
                    self.custom[fid] = Typeface(_with_fallback(data, _builtin_data(BUILTIN_FONTS["Sans"])), entry.get("name") or fid)
                    self.custom_names[fid] = entry.get("name") or fid
            except Exception:  # a broken custom font falls back to Multilanguage
                continue

    def get(self, name: str | None) -> Typeface:
        if name and name in self.custom:
            return self.custom[name]
        return builtin_font(name or "Multilanguage")

    def choices(self):
        return [{"id": n, "name": n} for n in FONT_NAMES] + [{"id": k, "name": v} for k, v in self.custom_names.items()]


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------


def layout_text(font: Typeface, text: str, size: float, spacing: float = 0.0, kerning: bool = False,
                vertical: bool = False, divisions: int = 8):
    """
    The glyphs of a text as lists of rings (font y up), positioned the way Layerling's
    straightTextShapes positions them. Returns a list of glyphs, each a list of rings.
    """
    if vertical:
        return _layout_vertical(font, text, size, spacing, divisions)
    res = font.resolution
    extra = res * spacing / 100.0  # spacedFont: every advance grows by this many units
    scale = size / res
    line_height = (font.y_max - font.y_min + font.underline) * scale
    glyphs = []
    x = 0.0
    y = 0.0
    previous = ""
    for char in text:
        if char == "\n":
            x = 0.0
            y -= line_height
            previous = ""
            continue
        g = font.glyph(char)
        if not g:
            continue
        if kerning and previous and not UNKERNED.search(previous) and not UNKERNED.search(char):
            x += font.kerning(previous, char) * size / res
        rings = font.glyph_rings(char, size, x, y, divisions)
        if rings:
            glyphs.append(rings)
        x += (g.get("ha", 0) + extra) * scale
        previous = char
    return glyphs


VERTICAL_GAP = 0.35


def _layout_vertical(font, text, size, spacing, divisions):
    cap = font.cap_height(size)
    gap = max(0.0, cap * VERTICAL_GAP + size * spacing / 100.0)
    glyphs = []
    top = 0.0
    for char in text:
        rings = font.glyph_rings(char, size, 0, 0, divisions) if char.strip() else []
        if not rings:
            top -= cap + gap
            continue
        pts = np.array([p for r in rings for p in r])
        min_x, max_x = pts[:, 0].min(), pts[:, 0].max()
        min_y, max_y = pts[:, 1].min(), pts[:, 1].max()
        dx, dy = -(min_x + max_x) / 2, top - max_y
        glyphs.append([[(px + dx, py + dy) for px, py in r] for r in rings])
        top -= max_y - min_y + gap
    return glyphs
