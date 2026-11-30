"""Pixel fonts and the layer rasterizer shared by the panel and every preview."""

from __future__ import annotations

import math
from functools import lru_cache

WIDTH = 64
HEIGHT = 32
BLACK = (0, 0, 0)
Pixel = tuple[int, int, int]

# 5x7 letters and digits (rows, "1" = lit), shared with the original flightboard font.
FONT = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01111", "10000", "10000", "10000", "10000", "10000", "01111"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01111", "10000", "10000", "10111", "10001", "10001", "01111"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("11111", "00100", "00100", "00100", "00100", "00100", "11111"),
    "J": ("00111", "00010", "00010", "00010", "10010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "10101", "01010"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00010", "00100", "01000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "10000", "11110", "00001", "00001", "11110"),
    "6": ("01110", "10000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00001", "01110"),
    ":": ("00000", "01100", "01100", "00000", "01100", "01100", "00000"),
    ".": ("00000", "00000", "00000", "00000", "00000", "01100", "01100"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    "/": ("00001", "00001", "00010", "00100", "01000", "10000", "10000"),
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
}

# 5x7 punctuation from the design: column masks, bit 0 = top row.
FONT_EXTRA = {
    "°": (0x06, 0x09, 0x06), "%": (0x23, 0x13, 0x08, 0x64, 0x62), "+": (0x08, 0x1C, 0x08),
    ">": (0x41, 0x22, 0x14, 0x08), "<": (0x08, 0x14, 0x22, 0x41), "!": (0x5F,), "'": (0x03,),
    "?": (0x02, 0x01, 0x51, 0x09, 0x06), ",": (0x40, 0x30),
}

# 3x5 glyphs from the design: row masks, bit 2 = left column.
FONT3 = {
    "0": (7, 5, 5, 5, 7), "1": (2, 6, 2, 2, 7), "2": (7, 1, 7, 4, 7), "3": (7, 1, 3, 1, 7),
    "4": (5, 5, 7, 1, 1), "5": (7, 4, 7, 1, 7), "6": (7, 4, 7, 5, 7), "7": (7, 1, 1, 2, 2),
    "8": (7, 5, 7, 5, 7), "9": (7, 5, 7, 1, 7),
    "A": (2, 5, 7, 5, 5), "B": (6, 5, 6, 5, 6), "C": (3, 4, 4, 4, 3), "D": (6, 5, 5, 5, 6),
    "E": (7, 4, 6, 4, 7), "F": (7, 4, 6, 4, 4), "G": (3, 4, 5, 5, 3), "H": (5, 5, 7, 5, 5),
    "I": (7, 2, 2, 2, 7), "J": (1, 1, 1, 5, 2), "K": (5, 5, 6, 5, 5), "L": (4, 4, 4, 4, 7),
    "M": (5, 7, 7, 5, 5), "N": (6, 5, 5, 5, 5), "O": (2, 5, 5, 5, 2), "P": (6, 5, 6, 4, 4),
    "Q": (2, 5, 5, 6, 3), "R": (6, 5, 6, 5, 5), "S": (3, 4, 2, 1, 6), "T": (7, 2, 2, 2, 2),
    "U": (5, 5, 5, 5, 7), "V": (5, 5, 5, 5, 2), "W": (5, 5, 7, 7, 5), "X": (5, 5, 2, 5, 5),
    "Y": (5, 5, 2, 2, 2), "Z": (7, 1, 2, 4, 7),
    ":": (0, 2, 0, 2, 0), ".": (0, 0, 0, 0, 2), "-": (0, 0, 7, 0, 0), "/": (1, 1, 2, 4, 4),
    "°": (2, 5, 2, 0, 0), "%": (5, 1, 2, 4, 5), "+": (0, 2, 7, 2, 0), "!": (2, 2, 2, 0, 2),
    "'": (2, 2, 0, 0, 0), ">": (4, 2, 1, 2, 4), "<": (1, 2, 4, 2, 1), "?": (6, 1, 2, 0, 2),
    ",": (0, 0, 0, 2, 4),
}

ICONS = {
    "plane": ("...#...", "...##..", "#..##..", "#######", "#..##..", "...##..", "...#..."),
    "sun": ("#..#..#", ".#...#.", "..###..", "#.###.#", "..###..", ".#...#.", "#..#..#"),
    "cloud": (".......", "...##..", ".######", "#######", "#######", ".#####.", "......."),
    "rain": ("..###..", ".#####.", "#######", ".......", ".#.#.#.", "#.#.#..", "......."),
    "snow": ("#..#..#", ".#.#.#.", "..###..", "#######", "..###..", ".#.#.#.", "#..#..#"),
    "storm": ("..###..", ".#####.", "#######", "...##..", "..##...", "...##..", "..#...."),
    "fog": (".......", "######.", ".......", ".######", ".......", "######.", "......."),
    "moon": ("..###..", ".##....", "##.....", "##.....", "##.....", ".##....", "..###.."),
    "heart": (".##.##.", "#######", "#######", ".#####.", "..###..", "...#...", "......."),
    "bus": (".#####.", "#.#.#.#", "#######", "#######", "#.###.#", ".#...#."),
    "iss": ("##.#.##", "##.#.##", "#######", "##.#.##", "##.#.##"),
    "note": ("..#####", "..#...#", "..#...#", ".##..##", "###.###", ".#...#."),
    "wind": ("...#...", "....#..", ".....#.", "#######", ".....#.", "....#..", "...#..."),
    "bolt": ("...##..", "..##...", ".##....", "#####..", "..##...", ".##....", "##....."),
    "timer": ("#######", ".#...#.", "..#.#..", "...#...", "..#.#..", ".#.#.#.", "#######"),
    "cup": (".#..#..", "..#..#.", ".......", "######.", "#####.#", "#####.#", ".####.."),
    "star": ("...#...", "...#...", "#######", ".#####.", "..###..", ".##.##.", "##...##"),
    "thermo": ("..#....", ".#.#...", ".#.#.##", ".#.#...", ".###.##", "#####..", ".###..."),
    "nowifi": ("#......", ".#####.", "#.#...#", "..###..", ".#..##.", "...#.#.", "...#..#"),
    "sdcard": ("..####.", ".#.#.##", "#.....#", "#.....#", "#.....#", "#.....#", "#######"),
    "check": (".......", "......#", ".....##", "#...##.", "##.##..", ".###...", "..#...."),
    "maple": ("..#.#..", ".#####.", "#######", ".#####.", "..###..", "..#.#..", "...#..."),
    "westjet": ("#.....#", "#.....#", "#.#.#.#", "#.#.#.#", "#.#.#.#", "##...##", "#.....#"),
    "delta": ("...#...", "..###..", "..###..", ".##.##.", ".##.##.", "#######", "#######"),
}

# Stroke outlines are rasterized at the target pixel size, rather than enlarging
# a tiny bitmap. Coordinates span 0..10 horizontally and 0..18 vertically.
# These original glyphs keep diagonals fine and counters open on the LED panel.
STROKES = {
    "0": (((2, 0), (8, 0), (10, 3), (10, 15), (8, 18), (2, 18), (0, 15), (0, 3), (2, 0)),),
    "1": (((2, 3), (5, 0), (5, 18)), ((1, 18), (9, 18))),
    "2": (((0, 3), (2, 0), (8, 0), (10, 3), (10, 6), (0, 16), (0, 18), (10, 18)),),
    "3": (((0, 0), (8, 0), (10, 3), (10, 6), (7, 9), (10, 12), (10, 15), (8, 18), (0, 18)),
          ((3, 9), (7, 9))),
    "4": (((8, 18), (8, 0), (0, 12), (10, 12)),),
    "5": (((10, 0), (0, 0), (0, 8), (8, 8), (10, 11), (10, 15), (8, 18), (0, 18)),),
    "6": (((10, 0), (3, 0), (0, 4), (0, 15), (2, 18), (8, 18), (10, 15), (10, 11), (8, 8), (0, 8)),),
    "7": (((0, 0), (10, 0), (2, 18)),),
    "8": (((2, 0), (8, 0), (10, 3), (10, 6), (8, 9), (2, 9), (0, 6), (0, 3), (2, 0)),
          ((2, 9), (0, 12), (0, 15), (2, 18), (8, 18), (10, 15), (10, 12), (8, 9))),
    "9": (((10, 10), (2, 10), (0, 7), (0, 3), (2, 0), (8, 0), (10, 3), (10, 14), (7, 18), (0, 18)),),
    "A": (((0, 18), (0, 6), (5, 0), (10, 6), (10, 18)), ((0, 10), (10, 10))),
    "B": (((0, 18), (0, 0), (7, 0), (10, 3), (10, 6), (7, 9), (0, 9)),
          ((7, 9), (10, 12), (10, 15), (7, 18), (0, 18))),
    "C": (((10, 2), (8, 0), (2, 0), (0, 3), (0, 15), (2, 18), (8, 18), (10, 16)),),
    "D": (((0, 18), (0, 0), (6, 0), (10, 4), (10, 14), (6, 18), (0, 18)),),
    "E": (((10, 0), (0, 0), (0, 18), (10, 18)), ((0, 9), (8, 9))),
    "F": (((10, 0), (0, 0), (0, 18)), ((0, 9), (8, 9))),
    "G": (((10, 3), (8, 0), (2, 0), (0, 3), (0, 15), (2, 18), (10, 18), (10, 10), (6, 10)),),
    "H": (((0, 0), (0, 18)), ((10, 0), (10, 18)), ((0, 9), (10, 9))),
    "I": (((2, 0), (8, 0)), ((5, 0), (5, 18)), ((2, 18), (8, 18))),
    "J": (((0, 14), (0, 16), (2, 18), (7, 18), (10, 15), (10, 0)),),
    "K": (((0, 0), (0, 18)), ((10, 0), (0, 10), (10, 18))),
    "L": (((0, 0), (0, 18), (10, 18)),),
    "M": (((0, 18), (0, 0), (5, 9), (10, 0), (10, 18)),),
    "N": (((0, 18), (0, 0), (10, 18), (10, 0)),),
    "O": (((2, 0), (8, 0), (10, 3), (10, 15), (8, 18), (2, 18), (0, 15), (0, 3), (2, 0)),),
    "P": (((0, 18), (0, 0), (8, 0), (10, 3), (10, 7), (8, 10), (0, 10)),),
    "Q": (((2, 0), (8, 0), (10, 3), (10, 14), (7, 18), (2, 18), (0, 15), (0, 3), (2, 0)),
          ((6, 13), (10, 18))),
    "R": (((0, 18), (0, 0), (8, 0), (10, 3), (10, 6), (8, 9), (0, 9)), ((5, 9), (10, 18))),
    "S": (((10, 2), (8, 0), (2, 0), (0, 3), (0, 6), (2, 9), (8, 9), (10, 12), (10, 15), (8, 18), (2, 18), (0, 16)),),
    "T": (((0, 0), (10, 0)), ((5, 0), (5, 18))),
    "U": (((0, 0), (0, 15), (2, 18), (8, 18), (10, 15), (10, 0)),),
    "V": (((0, 0), (5, 18), (10, 0)),),
    "W": (((0, 0), (0, 18), (5, 10), (10, 18), (10, 0)),),
    "X": (((0, 0), (10, 18)), ((10, 0), (0, 18))),
    "Y": (((0, 0), (5, 9), (10, 0)), ((5, 9), (5, 18))),
    "Z": (((0, 0), (10, 0), (0, 18), (10, 18)),),
    "-": (((2, 9), (8, 9)),), "+": (((1, 9), (9, 9)), ((5, 4), (5, 14))),
    "/": (((10, 0), (0, 18)),), ">": (((2, 3), (8, 9), (2, 15)),),
    "<": (((8, 3), (2, 9), (8, 15)),),
    "?": (((0, 3), (2, 0), (8, 0), (10, 3), (10, 6), (5, 10), (5, 12)), ((5, 18), (5, 18))),
    "!": (((5, 0), (5, 12)), ((5, 18), (5, 18))),
    "'": (((5, 0), (4, 3)),), ".": (((5, 18), (5, 18)),),
    ",": (((5, 16), (4, 18)),),
}

SPACE = {"5x7": 2, "3x5": 1, "native20": 2, "native14": 2, "native10": 2, "native30": 3}
FONTS = {"display": ("native20", 1, 20), "large": ("native14", 1, 14),
         "max": ("native30", 1, 30),
         "big": ("native10", 1, 10), "5x7": ("5x7", 1, 7), "3x5": ("3x5", 1, 5),
         "block": ("3x5", 4, 20), "block-large": ("5x7", 2, 14), "block-big": ("3x5", 2, 10)}
AUTO_ORDER = ("display", "large", "big", "5x7", "3x5")
BLOCK_ORDER = ("block", "block-large", "block-big", "5x7", "3x5")
FONT_FAMILIES = {"standard": "Standard", "block": "Block", "outline": "Outline", "digital": "Digital"}
FONT_SIZES = {"auto": ("Auto", 20), "max": ("Max", 30), "xl": ("Extra large", 20),
              "large": ("Large", 14), "medium": ("Medium", 10), "small": ("Small", 7), "tiny": ("Tiny", 5)}
LEGACY_FONT_SETTINGS = {"auto": ("standard", "auto"), "max": ("standard", "max"),
                        "display": ("standard", "xl"), "large": ("standard", "large"),
                        "big": ("standard", "medium"), "5x7": ("standard", "small"),
                        "3x5": ("standard", "tiny"), "block": ("block", "auto")}
SCROLL_HOLD = 2.0
SCROLL_SPEED = 8.0


def _trim(cols: tuple[int, ...], char: str) -> tuple[int, ...]:
    if char.isdigit():
        return cols
    start, end = 0, len(cols)
    while start < end and not cols[start]:
        start += 1
    while end > start and not cols[end - 1]:
        end -= 1
    return cols[start:end]


def _build_glyphs() -> dict[str, dict[str, tuple[int, ...]]]:
    five = {}
    for char, rows in FONT.items():
        if char == " ":
            continue
        cols = tuple(sum(1 << r for r, row in enumerate(rows) if row[c] == "1") for c in range(5))
        five[char] = _trim(cols, char)
    for char, cols in FONT_EXTRA.items():
        five[char] = _trim(cols, char)
    three = {}
    for char, rows in FONT3.items():
        cols = tuple(sum(1 << r for r in range(5) if (rows[r] >> (2 - c)) & 1) for c in range(3))
        three[char] = _trim(cols, char)
    return {"5x7": five, "3x5": three,
            "native20": _standard_glyphs(11, 20, 2),
            "native14": _standard_glyphs(8, 14, 2),
            "native10": _standard_glyphs(6, 10, 1),
            "native30": _standard_glyphs(13, 30, 3)}


@lru_cache(maxsize=128)
def _stroke_glyphs(width: int, height: int, stroke: int) -> dict[str, tuple[int, ...]]:
    glyphs = {}
    for char, paths in STROKES.items():
        cols = [0] * width
        for path in paths:
            points = [(int(x * (width - stroke) / 10 + .5),
                       int(y * (height - stroke) / 18 + .5)) for x, y in path]
            for (x0, y0), (x1, y1) in zip(points, points[1:]):
                steps = max(abs(x1 - x0), abs(y1 - y0), 1)
                for i in range(steps + 1):
                    x = int(x0 + (x1 - x0) * i / steps + .5)
                    y = int(y0 + (y1 - y0) * i / steps + .5)
                    for dx in range(stroke):
                        for dy in range(stroke):
                            cols[x + dx] |= 1 << (y + dy)
        glyphs[char] = _trim(tuple(cols), char)
    # Clock separators keep the same advance when replaced with a blank.
    dot = (1 << stroke) - 1
    glyphs[":"] = tuple((dot << (height // 3)) | (dot << (2 * height // 3))
                        for _ in range(max(2, stroke)))
    ring = {20: ("011110", "110011", "110011", "110011", "110011", "011110"),
            14: ("0110", "1001", "1001", "0110"),
            10: ("111", "101", "111")}.get(height)
    if ring is None:
        size = min(width, max(3, height // 4))
        radius = (size - 1) / 2
        inner = max(0, radius - max(1, stroke / 2))
        ring = tuple("".join("1" if inner <= math.hypot(x - radius, y - radius) <= radius + .5
                             else "0" for x in range(size)) for y in range(size))
    glyphs["°"] = tuple(sum((row[x] == "1") << y for y, row in enumerate(ring))
                        for x in range(len(ring[0])))
    cols = [0] * width
    for y in range(height):
        x = int((width - 1) * (height - 1 - y) / (height - 1) + .5)
        cols[x] |= 1 << y
    for ox, oy in ((0, 0), (width - 3, height - 3)):
        for y, row in enumerate(("111", "101", "111")):
            for x, bit in enumerate(row):
                if bit == "1":
                    cols[ox + x] |= 1 << (oy + y)
    glyphs["%"] = tuple(cols)
    return glyphs


def _soft_corner_profile(cut: int):
    """Deliberate pixel runs: no flat pause followed by a late outward step."""
    if cut <= 0:
        return [0]
    return {1: [1, 0], 2: [2, 1, 0], 3: [3, 1, 0],
            4: [4, 2, 1, 0]}.get(cut, [cut, cut - 2, 1, 0])


def _soft_classic_digits(width: int, height: int, stroke: int):
    """Approved Soft classic bowls and full-width 2 diagonal."""
    cut = {6: 1, 8: 2, 11: 3, 13: 4}.get(width)
    if cut is None:
        cut = max(1, min((width - 1) // 2, round(width * .25)))
    outer_profile = _soft_corner_profile(cut)
    inner_cut = max(0, cut - stroke)
    waist = (height - stroke) // 2
    waist_end = waist + stroke

    def inset(profile, offset):
        return profile[offset] if 0 <= offset < len(profile) else 0

    def box(left, top, right, bottom, corner):
        """Explicit row spans, mirrored for the top and bottom corners."""
        corner = max(0, min(corner, (right - left - 1) // 2, (bottom - top - 1) // 2))
        p = _soft_corner_profile(corner)
        points = set()
        for y in range(top, bottom):
            amount = max(inset(p, y - top), inset(p, bottom - 1 - y))
            points.update((x, y) for x in range(left + amount, right - amount))
        return points

    outer_zero = box(0, 0, width, height, cut)
    inner_zero = box(stroke, stroke, width - stroke, height - stroke, inner_cut)
    zero = outer_zero - inner_zero

    # A single hourglass silhouette and two explicit counters. No overlapped
    # circles, no accidental thick seams at the waist.
    waist_cut = max(1, math.ceil(cut / 2))
    waist_profile = _soft_corner_profile(waist_cut)
    outer_eight = set()
    for y in range(height):
        cap = max(inset(outer_profile, y), inset(outer_profile, height - 1 - y))
        if y < waist:
            join = inset(waist_profile, waist - y)
        elif y < waist_end:
            join = waist_cut
        else:
            join = inset(waist_profile, y - waist_end + 1)
        amount = max(cap, join)
        outer_eight.update((x, y) for x in range(amount, width - amount))
    upper_counter = box(stroke, stroke, width - stroke, waist, inner_cut)
    lower_counter = box(stroke, waist_end, width - stroke, height - stroke, inner_cut)
    eight = outer_eight - upper_counter - lower_counter

    # Nine closes its bowl to a straight right side. The outer bowl's right
    # corner does not turn in and then sprout a separate stem/ear.
    nine_outer = set()
    for y in range(waist_end):
        left = max(inset(outer_profile, y), inset(outer_profile, waist_end - 1 - y))
        right = inset(outer_profile, y)
        nine_outer.update((x, y) for x in range(left, width - right))
    nine = nine_outer - upper_counter
    nine |= {(x, y) for x, y in zero if y >= waist and
             (x >= width // 2 or y >= height - stroke)}
    nine |= {(x, y) for x in range(stroke, math.ceil(width / 2))
             for y in range(height - stroke, height)}
    nine -= upper_counter
    six = {(width - 1 - x, height - 1 - y) for x, y in nine}

    # Two's slash crosses the entire ink width through the middle section,
    # rather than traversing half a cell in the bottom half of the figure.
    diagonal_start = max(len(outer_profile), round((height - 1) * .38))
    diagonal_end = min(height - stroke - 1, round((height - 1) * .82))
    two = {(x, y) for x, y in zero if y <= diagonal_start and
           (x >= width // 2 or y < len(outer_profile) + stroke)}

    def segment(ax, ay, bx, by):
        points = set()
        dx, dy = bx - ax, by - ay
        denom = dx * dx + dy * dy
        r = stroke / 2
        for x in range(width):
            for y in range(height):
                t = max(0, min(1, ((x + .5 - ax) * dx + (y + .5 - ay) * dy) / denom)) if denom else 0
                if (x + .5 - ax - t * dx) ** 2 + (y + .5 - ay - t * dy) ** 2 <= r * r + 1e-9:
                    points.add((x, y))
        return points
    two |= segment(width - stroke / 2, diagonal_start + .5,
                   stroke / 2, diagonal_end + .5)
    two |= {(x, y) for x in range(stroke) for y in range(diagonal_end, height)}
    two |= {(x, y) for x in range(width) for y in range(height - stroke, height)}

    return {"0": zero, "2": two, "6": six, "8": eight, "9": nine}


@lru_cache(maxsize=128)
def _standard_glyphs(width: int, height: int, stroke: int):
    """Hint Standard digits to the actual grid; retain existing letter shapes."""
    table = dict(_stroke_glyphs(width, height, stroke))
    if width < 5 or height < 9:
        return table

    def hint(value, limit):
        return max(stroke / 2, min(limit - stroke / 2,
                   math.floor(value - stroke / 2 + .5) + stroke / 2))

    x0, x1 = stroke / 2, width - stroke / 2
    y0, y1 = stroke / 2, height - stroke / 2
    cx, middle = hint(width / 2, width), hint(height / 2, height)
    radius = min((width - stroke) / 2, (height - stroke) / 4)

    def curve(start, control, end):
        steps = max(width, height) * 2
        return [((1 - t) ** 2 * start[0] + 2 * (1 - t) * t * control[0] + t * t * end[0],
                 (1 - t) ** 2 * start[1] + 2 * (1 - t) * t * control[1] + t * t * end[1])
                for t in (i / steps for i in range(steps + 1))]

    def line_path(points):
        ink = set()
        r = stroke / 2
        for (ax, ay), (bx, by) in zip(points, points[1:]):
            dx, dy = bx - ax, by - ay
            length = dx * dx + dy * dy
            for x in range(max(0, math.floor(min(ax, bx) - r)), min(width, math.ceil(max(ax, bx) + r))):
                for y in range(max(0, math.floor(min(ay, by) - r)), min(height, math.ceil(max(ay, by) + r))):
                    t = max(0, min(1, ((x + .5 - ax) * dx + (y + .5 - ay) * dy) / length)) if length else 0
                    if (x + .5 - ax - t * dx) ** 2 + (y + .5 - ay - t * dy) ** 2 < r * r + 1e-9:
                        ink.add((x, y))
        return ink

    digits = _soft_classic_digits(width, height, stroke)
    digits["1"] = line_path([(hint(width * .22, width), y0 + radius), (cx, y0), (cx, y1)])
    digits["1"] |= line_path([(x0, y1), (x1, y1)])
    digits["3"] = line_path([(x0, y0), (cx, y0)]
                            + curve((cx, y0), (x1, y0), (x1, y0 + radius))
                            + curve((x1, y0 + radius), (x1, middle), (cx, middle))
                            + curve((cx, middle), (x1, middle), (x1, y1 - radius))
                            + curve((x1, y1 - radius), (x1, y1), (cx, y1)) + [(x0, y1)])
    digits["3"] |= line_path([(hint(width * .3, width), middle), (cx, middle)])
    upright = hint(width * .75, width)
    cross = hint(height * .65, height)
    digits["4"] = line_path([(upright, y1), (upright, y0), (x0, cross), (x1, cross)])
    digits["5"] = line_path([(x1, y0), (x0, y0), (x0, middle), (cx, middle)]
                            + curve((cx, middle), (x1, middle), (x1, y1 - radius))
                            + curve((x1, y1 - radius), (x1, y1), (cx, y1)) + [(x0, y1)])
    digits["7"] = line_path([(x0, y0), (x1, y0), (hint(width * .25, width), y1)])
    for char, ink in digits.items():
        table[char] = tuple(sum(1 << y for y in range(height) if (x, y) in ink) for x in range(width))
    return table


GLYPHS = _build_glyphs()


@lru_cache(maxsize=2048)
def _shape(text: str, font: str) -> tuple[tuple[tuple[tuple[int, ...] | None, int], ...], int, int, int]:
    base, scale, height = FONTS.get(font, FONTS["5x7"])
    return _shape_run(text, GLYPHS[base], scale, height, SPACE[base])


def _shape_run(text, table, scale, height, space):
    glyphs = []
    for char in str(text).upper():
        if char == " ":
            glyphs.append((None, space * scale))
        elif char in table:
            glyphs.append((table[char], len(table[char]) * scale))
    width = sum(w for _, w in glyphs) + max(0, len(glyphs) - 1)
    return tuple(glyphs), width, height, scale


@lru_cache(maxsize=512)
def _max_shape(text: str, width: int, height: int):
    """Fit native strokes to the slot, with a one-pixel full-panel inset.

    Height takes priority; digit width adapts within readable proportions.
    Blank clock separators have the same advance as a colon, so blinking
    never shifts the time. Cached shapes keep this work off steady frames.
    """
    width, height = min(WIDTH, width), min(HEIGHT, height)
    target_width = width - 2 if width >= 16 else width
    target_height = height - 2 if height >= 28 else height
    for h in range(target_height, 4, -1):
        stroke = max(1, min(3, (h + 5) // 10))
        minimum = max(3, stroke + 1, math.ceil(h * .35))
        maximum = min(target_width, math.ceil(h * .65))
        for w in range(maximum, minimum - 1, -1):
            shape = _shape_run(text, _standard_glyphs(w, h, stroke), 1, h, max(2, stroke))
            if shape[1] <= target_width:
                return shape
    return None


def font_settings(options: dict) -> tuple[str, str]:
    """Resolve partial new choices against the screen's original font."""
    family, size = LEGACY_FONT_SETTINGS.get(options.get("font"), ("standard", "auto"))
    return (options.get("font_family", family), options.get("font_size", size))


@lru_cache(maxsize=128)
def _family_glyphs(family: str, width: int, height: int, stroke: int, outline_max: bool = False):
    if family == "standard":
        if height == 5 and width == 3:
            return GLYPHS["3x5"]
        if height == 7 and width == 5:
            return GLYPHS["5x7"]
        return _standard_glyphs(width, height, stroke)
    if family in ("block", "outline"):
        # Scale the original pixel cells independently in each axis. A four-
        # digit Max clock can therefore use the full height without cropping.
        base = GLYPHS["3x5"] if height >= 10 or height <= 5 else GLYPHS["5x7"]
        rows = 5 if base is GLYPHS["3x5"] else 7
        cell_width = 3 if rows == 5 else 5
        table = {}
        for char, source in base.items():
            if family == "outline" and outline_max and char == "7":
                # A continuous top bar and right stem, instead of the tiny
                # bitmap's stepped diagonal that splits after outlining.
                source = (1,) * (cell_width - 1) + ((1 << rows) - 1,)
            gw = max(1, jround(width * len(source) / cell_width))
            cols = tuple(sum(1 << y for y in range(height)
                             if source[min(len(source) - 1, x * len(source) // gw)]
                             & (1 << min(rows - 1, y * rows // height))) for x in range(gw))
            if family == "outline" and height >= 10:
                edge = 1
                solid = {(x, y) for x, mask in enumerate(cols) for y in range(height) if mask & (1 << y)}
                cols = tuple(sum(1 << y for y in range(height) if (x, y) in solid and
                                 any((x + dx, y + dy) not in solid
                                     for dx, dy in ((edge, 0), (-edge, 0), (0, edge), (0, -edge))))
                             for x in range(gw))
            table[char] = cols
    else:  # Seven-segment digits, with stroke letters for words and units.
        table = dict(_stroke_glyphs(width, height, stroke))
        if height >= 10:
            segments = {"0": "abcedf", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc",
                        "5": "afgcd", "6": "afgecd", "7": "abc", "8": "abcdefg", "9": "abfgcd"}
            middle = (height - stroke) // 2
            upper_height = (height - 1) // 2
            lower_start = upper_height + 1
            for char, active in segments.items():
                cols = [0] * width
                rects = {"a": (stroke, 0, width - 2 * stroke, stroke),
                         "g": (stroke, middle, width - 2 * stroke, stroke),
                         "d": (stroke, height - stroke, width - 2 * stroke, stroke),
                         "f": (0, 0, stroke, upper_height),
                         "b": (width - stroke, 0, stroke, upper_height),
                         "e": (0, lower_start, stroke, height - lower_start),
                         "c": (width - stroke, lower_start, stroke, height - lower_start)}
                for segment in active:
                    x0, y0, w, h = rects[segment]
                    for x in range(x0, x0 + w):
                        for y in range(y0, min(height, y0 + h)):
                            cols[x] |= 1 << y
                # These digits lack cap/baseline bars. Keep their stems at
                # the same full height as 0/8, rather than floating inside.
                if char == "1":
                    left = (width - stroke) // 2
                    cols = [((1 << height) - 1) if left <= x < left + stroke else 0
                            for x in range(width)]
                elif char == "4":
                    for x in range(width - stroke, width):
                        cols[x] = (1 << height) - 1
                table[char] = tuple(cols)
    # Match the blank advance used for a blinking colon in every family.
    dot_width = max(2, stroke)
    dots = []
    for x in range(dot_width):
        dot = sum(1 << y for y in range(stroke)
                  if not outline_max or x in (0, dot_width - 1) or y in (0, stroke - 1))
        dots.append((dot << (height // 3)) | (dot << (2 * height // 3)))
    table[":"] = tuple(dots)
    return table


@lru_cache(maxsize=1024)
def _styled_shape(text: str, width: int, height: int, family: str, size: str):
    family = family if family in FONT_FAMILIES else "standard"
    size = size if size in FONT_SIZES else "auto"
    width, height = min(WIDTH, width), min(HEIGHT, height)
    if size == "max" and family == "standard":
        return _max_shape(text, width, height)
    inset = 2 if size == "max" and width >= 16 else 0
    target = min(height - (2 if size == "max" and height >= 28 else 0), FONT_SIZES[size][1])
    heights = range(target, 4, -1) if size == "max" else [h for h in (20, 14, 10, 7, 5) if h <= target]
    for h in heights:
        stroke = max(1, min(3, (h + 5) // 10))
        widths = (range(min(width - inset, math.ceil(h * .65)),
                        max(3, stroke + 1, math.ceil(h * .35)) - 1, -1)
                  if size == "max" else [{20: 11, 14: 8, 10: 6, 7: 5, 5: 3}[h]])
        for w in widths:
            space = 1 if family == "standard" and h == 5 else max(2, stroke)
            shape = _shape_run(text, _family_glyphs(family, w, h, stroke,
                                                  outline_max=family == "outline" and size == "max"),
                               1, h, space)
            if shape[1] <= width - inset:
                return shape
    return None


def measure(text: str, font: str) -> tuple[int, int]:
    """Return the (width, height) in pixels of text drawn in a font."""
    _, width, height, _ = _shape(text, font)
    return width, height


def fit_text(strings, width: int, height: int = HEIGHT, *, fonts=AUTO_ORDER) -> tuple[str, str, bool]:
    """Pick (font, string, scroll) the way `auto` text does."""
    candidates = [strings] if isinstance(strings, str) else [str(s) for s in strings] or [""]
    for text in candidates:
        for font in fonts:
            if FONTS[font][2] > height:
                continue
            if measure(text, font)[0] <= width:
                return font, text, False
    return "3x5", candidates[-1], True


def jround(value: float) -> int:
    """Round half up, like JavaScript's Math.round."""
    return math.floor(value + 0.5)


@lru_cache(maxsize=1024)
def parse_color(value) -> Pixel | None:
    if isinstance(value, tuple):
        return value
    if not isinstance(value, str) or len(value) != 7 or value[0] != "#":
        return None
    try:
        return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)
    except ValueError:
        return None


def mix(a, b, t: float) -> Pixel:
    """Blend two colors; t is clamped to 0..1."""
    ca, cb = parse_color(a) or BLACK, parse_color(b) or BLACK
    t = max(0.0, min(1.0, t))
    return tuple(jround(x + (y - x) * t) for x, y in zip(ca, cb))


def hex_color(color: Pixel) -> str:
    return "#%02X%02X%02X" % color


def scroll_offset(overflow: int, elapsed: float) -> int:
    """Pixels to shift text that is `overflow` px too wide, holding at each end."""
    if overflow <= 0:
        return 0
    period = 2 * SCROLL_HOLD + overflow / SCROLL_SPEED
    t = elapsed % period
    return min(overflow, max(0, int((t - SCROLL_HOLD) * SCROLL_SPEED)))


class _Canvas:
    def __init__(self):
        self.buf: list[Pixel] = [BLACK] * (WIDTH * HEIGHT)
        self.clip = None

    def set(self, x: float, y: float, color, clip: tuple[int, int] | None = None) -> None:
        color = parse_color(color)
        if color is None:
            return
        x, y = jround(x), jround(y)
        if self.clip:
            rx, ry, rw, rh = self.clip
            if not (rx <= x < rx + rw and ry <= y < ry + rh):
                return
        if clip and not clip[0] <= x < clip[1]:
            return
        if 0 <= x < WIDTH and 0 <= y < HEIGHT:
            self.buf[y * WIDTH + x] = color

    def rect(self, x, y, w, h, color) -> None:
        for i in range(int(w)):
            for j in range(int(h)):
                self.set(x + i, y + j, color)

    def line(self, x0, y0, x1, y1, color) -> None:
        x0, y0, x1, y1 = jround(x0), jround(y0), jround(x1), jround(y1)
        dx, sx = abs(x1 - x0), 1 if x0 < x1 else -1
        dy, sy = -abs(y1 - y0), 1 if y0 < y1 else -1
        err = dx + dy
        for _ in range(256):
            self.set(x0, y0, color)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def circle(self, cx, cy, r, color, top: bool = False, dotted: bool = False) -> None:
        for k in range(0, 360, 2):
            a = k * math.pi / 180
            x, y = jround(cx + r * math.cos(a)), jround(cy + r * math.sin(a))
            if (top and y > cy) or (dotted and (x + y) % 2):
                continue
            self.set(x, y, color)


def _text(canvas: _Canvas, layer: dict, elapsed: float) -> None:
    font, text = layer.get("f") or "5x7", layer.get("s", "")
    rx, ry = layer.get("x") or 0, layer.get("y") or 0
    rw = layer["w"] if layer.get("w") is not None else WIDTH - rx
    scroll, clip = bool(layer.get("scroll")), bool(layer.get("clip"))
    shape = None
    if layer.get("face") in FONT_FAMILIES:
        candidates = [text] if isinstance(text, str) else list(text) or [""]
        for candidate in candidates:
            shape = _styled_shape(str(candidate), rw, layer.get("h") or HEIGHT,
                                  layer["face"], layer.get("size", "auto"))
            if shape is not None:
                break
        if shape is None:
            # Keep long text readable and scrolling in the selected family.
            text = str(candidates[-1])
            shape = _shape_run(text, _family_glyphs(layer["face"], 3, 5, 1), 1, 5,
                               1 if layer["face"] == "standard" else 2)
            scroll = True
    elif font == "max":
        candidates = [text] if isinstance(text, str) else list(text) or [""]
        for candidate in candidates:
            shape = _max_shape(str(candidate), rw, layer.get("h") or HEIGHT)
            if shape is not None:
                break
        if shape is None:
            font, text, forced = fit_text(text, rw, layer.get("h") or HEIGHT)
            scroll = scroll or forced
    if font in ("auto", "block"):
        order = BLOCK_ORDER if font == "block" else AUTO_ORDER
        font, text, forced = fit_text(text, rw, layer.get("h") or HEIGHT, fonts=order)
        scroll = scroll or forced
    elif not isinstance(text, str):
        text = text[0] if text else ""
    glyphs, width, height, scale = shape if shape is not None else _shape(text, font)
    align = layer.get("a") or "c"
    if scroll and width > rw:
        x0, clip = rx - scroll_offset(width - rw, elapsed), True
    elif align == "l":
        x0 = rx
    elif align == "r":
        x0 = rx + rw - width
    else:
        x0 = rx + (rw - width) // 2
    y0 = ry + ((layer["h"] - height) // 2 if layer.get("h") else 0)
    grad, color = layer.get("grad"), layer.get("c")
    bounds = (rx, rx + rw) if clip else None
    cx = x0
    for index, (cols, gw) in enumerate(glyphs):
        if index:
            cx += 1
        for ci, mask in enumerate(cols or ()):
            for r in range(height // scale):
                if not (mask >> r) & 1:
                    continue
                for dx in range(scale):
                    px = cx + ci * scale + dx
                    c = mix(grad[0], grad[1], (px - x0) / max(1, width - 1)) if grad else color
                    for dy in range(scale):
                        canvas.set(px, y0 + r * scale + dy, c, bounds)
        cx += gw


def _icon(canvas: _Canvas, layer: dict) -> None:
    rows = layer.get("rows") or ICONS.get(layer.get("n"), ())
    iw = len(rows[0]) if rows else 0
    scale = max(1, min(layer.get("w", iw) // max(1, iw),
                       layer.get("h", len(rows)) // max(1, len(rows))))
    x = (layer.get("x") or 0) + ((layer["w"] - iw * scale) // 2 if layer.get("w") else 0)
    y = (layer.get("y") or 0) + ((layer["h"] - len(rows) * scale) // 2 if layer.get("h") else 0)
    for j, row in enumerate(rows):
        for i, char in enumerate(row):
            if char == "#":
                canvas.rect(x + i * scale, y + j * scale, scale, scale, layer.get("c"))


def _analog(canvas: _Canvas, L: dict) -> None:
    cx, cy, r = L["cx"], L["cy"], L["r"]
    canvas.circle(cx, cy, r, L.get("c"))
    for vx, vy in ((0, -1), (1, 0), (0, 1), (-1, 0)):
        canvas.set(cx + vx * (r - 1), cy + vy * (r - 1), L.get("c"))
    hr, mn = L.get("hr", 0), L.get("mn", 0)
    ha = ((hr % 12) + mn / 60) / 12 * 2 * math.pi
    ma = mn / 60 * 2 * math.pi
    canvas.line(cx, cy, cx + math.sin(ha) * (r - 3.2), cy - math.cos(ha) * (r - 3.2), L.get("hc"))
    canvas.line(cx, cy, cx + math.sin(ma) * (r - 1.6), cy - math.cos(ma) * (r - 1.6), L.get("mc"))


def _spark(canvas: _Canvas, L: dict) -> None:
    data = [float(v) for v in L.get("d") or () if isinstance(v, (int, float))]
    if not data:
        return
    x, y, w, h = L["x"], L["y"], L["w"], L["h"]
    n, low = len(data), min(data)
    span = (max(data) - low) or 1
    if L.get("line"):
        pts = [(x + jround(i * (w - 1) / max(1, n - 1)), y + h - 1 - jround((v - low) / span * (h - 1)))
               for i, v in enumerate(data)]
        if L.get("fill"):
            for px, py in pts:
                for yy in range(py + 1, y + h):
                    canvas.set(px, yy, L["fill"])
        for i in range(1, n):
            canvas.line(*pts[i - 1], *pts[i], L.get("c"))
        if n == 1:
            canvas.set(*pts[0], L.get("c"))
        return
    bw = max(1, w // n)
    for i, v in enumerate(data):
        hh = 1 + jround((v - low) / span * (h - 1))
        for k in range(hh):
            c = mix(L["c"], L["c2"], k / max(1, h - 1)) if L.get("c2") else L.get("c")
            for j in range(max(1, bw - 1)):
                canvas.set(x + i * bw + j, y + h - 1 - k, c)


def _draw(canvas: _Canvas, L: dict, elapsed: float) -> None:
    kind = L.get("t")
    if kind == "text":
        _text(canvas, L, L.get("_elapsed", elapsed))
    elif kind == "icon":
        _icon(canvas, L)
    elif kind == "px":
        pal = L.get("pal") or {}
        for j, row in enumerate(L.get("rows") or ()):
            for i, char in enumerate(row):
                if pal.get(char):
                    canvas.set(L["x"] + i, L["y"] + j, pal[char])
    elif kind == "pts":
        for p in L.get("p") or ():
            canvas.set(p[0], p[1], p[2])
    elif kind == "rect":
        canvas.rect(L["x"], L["y"], L["w"], L["h"], L.get("c"))
    elif kind == "line":
        canvas.line(L["x1"], L["y1"], L["x2"], L["y2"], L.get("c"))
    elif kind in ("circle", "arc"):
        canvas.circle(L["cx"], L["cy"], L["r"], L.get("c"), kind == "arc", bool(L.get("dotted")))
    elif kind == "bar":
        if L.get("bg"):
            canvas.rect(L["x"], L["y"], L["w"], L["h"], L["bg"])
        value = max(0.0, min(1.0, float(L.get("v") or 0)))
        canvas.rect(L["x"], L["y"], jround(L["w"] * value), L["h"], L.get("c"))
    elif kind == "dots":
        on = L.get("on")
        size, gap = L.get("size", 1), L.get("gap", 1)
        for i in range(L.get("n", 0)):
            lit = on[i] if on and i < len(on) else (0 if on else 1)
            canvas.rect(L["x"] + i * (size + gap), L["y"], size, size, L.get("c") if lit else L.get("off"))
    elif kind == "analog":
        _analog(canvas, L)
    elif kind == "spark":
        _spark(canvas, L)


def rasterize(layers, elapsed: float = 0.0) -> list[Pixel]:
    """Paint layers onto a native 64x32 frame (row-major RGB tuples)."""
    canvas = _Canvas()
    for layer in layers or ():
        if isinstance(layer, dict):
            canvas.clip = layer.get("_clip")
            _draw(canvas, layer, elapsed)
    return canvas.buf


def to_hex(pixels) -> str:
    """Encode row-major RGB pixels as six lowercase hex characters each."""
    return "".join("%02x%02x%02x" % tuple(p) for p in pixels)


def from_hex(value: str) -> list[Pixel]:
    return [(int(value[i:i + 2], 16), int(value[i + 2:i + 4], 16), int(value[i + 4:i + 6], 16))
            for i in range(0, len(value) - 5, 6)]


def tint(pixels, color) -> list[Pixel]:
    """Recolor a frame to one hue, keeping each pixel's brightness (night mode)."""
    target = parse_color(color) or (255, 255, 255)
    return [tuple(jround(c * max(p) / 255) for c in target) if any(p) else BLACK for p in pixels]
