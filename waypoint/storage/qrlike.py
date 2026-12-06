from __future__ import annotations

import io
import itertools
import math
from collections.abc import Iterator, Sequence
from typing import NamedTuple

from PIL import Image

MAX_SIDE = 1000
WORK_SIDE = 300
DARK_SHARE = (0.15, 0.75)
MIN_MODULE = 2.0
SLACK = 0.5
MAX_CLUSTERS = 12
TALL_ENOUGH = 1.5
CORNER_SIDES_WITHIN = 0.2
SAME_MODULE_WITHIN = 1.6
FINDER_RUNS = 5
FINDER_MODULES = 7
DARK = 0
READ_ERRORS = (OSError, ValueError, SyntaxError, EOFError, Image.DecompressionBombError)


class Run(NamedTuple):
    value: int
    start: int
    length: int


class Hit(NamedTuple):
    x: float
    y: float
    module: float


class Spot:
    def __init__(self, hit: Hit) -> None:
        self.x = hit.x
        self.y = hit.y
        self.module = hit.module
        self.rows = 1

    def near(self, hit: Hit) -> bool:
        return math.hypot(self.x - hit.x, self.y - hit.y) <= 3 * max(self.module, hit.module)

    def add(self, hit: Hit) -> None:
        total = self.rows + 1
        self.x = (self.x * self.rows + hit.x) / total
        self.y = (self.y * self.rows + hit.y) / total
        self.module = (self.module * self.rows + hit.module) / total
        self.rows = total


def _flatten(data: bytes) -> Image.Image | None:
    try:
        with Image.open(io.BytesIO(data), formats=("PNG", "JPEG")) as opened:
            if opened.width > MAX_SIDE or opened.height > MAX_SIDE:
                return None
            opened.load()
            frame = opened.convert("RGBA")
        page = Image.new("RGBA", frame.size, (255, 255, 255, 255))
        gray = Image.alpha_composite(page, frame).convert("L")
    except READ_ERRORS:
        return None
    longest = max(gray.size)
    if longest > WORK_SIDE:
        gray = gray.resize((max(1, gray.width * WORK_SIDE // longest), max(1, gray.height * WORK_SIDE // longest)), Image.Resampling.BOX)
    return gray


def _otsu(histogram: Sequence[int]) -> int | None:
    total = sum(histogram)
    weighted = sum(level * count for level, count in enumerate(histogram))
    below = 0
    below_weighted = 0
    best, cut = -1.0, None
    for level, count in enumerate(histogram):
        below += count
        below_weighted += level * count
        if below == 0 or below == total:
            continue
        mean_below = below_weighted / below
        mean_above = (weighted - below_weighted) / (total - below)
        spread = below * (total - below) * (mean_below - mean_above) ** 2
        if spread > best:
            best, cut = spread, level
    return cut


def _rows(gray: Image.Image) -> list[bytes] | None:
    cut = _otsu(gray.histogram())
    if cut is None:
        return None
    flat = gray.point([DARK if level <= cut else 1 for level in range(256)]).tobytes()
    share = flat.count(DARK) / len(flat)
    if not DARK_SHARE[0] <= share <= DARK_SHARE[1]:
        return None
    width = gray.width
    return [flat[y * width:(y + 1) * width] for y in range(gray.height)]


def _runs(line: bytes) -> list[Run]:
    found: list[Run] = []
    at = 0
    for value, group in itertools.groupby(line):
        length = sum(1 for _ in group)
        found.append(Run(value, at, length))
        at += length
    return found


def _finder(window: Sequence[Run]) -> float | None:
    if len(window) != FINDER_RUNS:
        return None
    lengths = [r.length for r in window]
    module = sum(lengths) / FINDER_MODULES
    if module < MIN_MODULE:
        return None
    outer = (lengths[0], lengths[1], lengths[3], lengths[4])
    if any(abs(n - module) > module * SLACK for n in outer) or abs(lengths[2] - 3 * module) > 3 * module * SLACK:
        return None
    return module


def _squares(runs: Sequence[Run]) -> Iterator[tuple[Run, float]]:
    for i in range(len(runs) - FINDER_RUNS + 1):
        window = runs[i:i + FINDER_RUNS]
        if window[0].value != DARK:
            continue
        module = _finder(window)
        if module is not None:
            yield window[2], module


def _spots(rows: Sequence[bytes]) -> list[Spot]:
    columns: dict[int, list[Run]] = {}
    spots: list[Spot] = []
    for y, line in enumerate(rows):
        for middle, module in _squares(_runs(line)):
            x = middle.start + middle.length // 2
            if x not in columns:
                columns[x] = _runs(bytes(row[x] for row in rows))
            down = next((r for r in columns[x] if r.start <= y < r.start + r.length), None)
            if down is None or down.value != DARK:
                continue
            at = columns[x].index(down)
            if at < 2:
                continue
            tall = _finder(columns[x][at - 2:at + 3])
            if tall is None or abs(tall - module) > module * SLACK:
                continue
            hit = Hit(middle.start + middle.length / 2, down.start + down.length / 2, (module + tall) / 2)
            held = next((s for s in spots if s.near(hit)), None)
            if held is None:
                spots.append(Spot(hit))
            else:
                held.add(hit)
    return spots


def _corner(corner: Spot, a: Spot, b: Spot) -> bool:
    short, other = math.hypot(corner.x - a.x, corner.y - a.y), math.hypot(corner.x - b.x, corner.y - b.y)
    long = math.hypot(a.x - b.x, a.y - b.y)
    if not short or not other or abs(short - other) > CORNER_SIDES_WITHIN * max(short, other):
        return False
    return abs(long - math.sqrt(2) * (short + other) / 2) <= CORNER_SIDES_WITHIN * long


def _three_corners(spots: Sequence[Spot]) -> bool:
    firm = sorted((s for s in spots if s.rows >= TALL_ENOUGH * s.module), key=lambda s: -s.rows)[:MAX_CLUSTERS]
    for trio in itertools.combinations(firm, 3):
        sizes = [s.module for s in trio]
        if max(sizes) > SAME_MODULE_WITHIN * min(sizes):
            continue
        if any(_corner(trio[i], trio[(i + 1) % 3], trio[(i + 2) % 3]) for i in range(3)):
            return True
    return False


def looks_like_a_qr_code(data: bytes) -> bool:
    gray = _flatten(data)
    rows = None if gray is None else _rows(gray)
    return rows is not None and _three_corners(_spots(rows))
