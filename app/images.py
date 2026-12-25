"""Preparing a picture before it goes onto a page: transparency and flat backgrounds.

A signature cut out in a graphics editor usually arrives one of two ways: with a
real alpha channel, or as a solid rectangle of one colour around the strokes.
Both have to end up transparent, otherwise the picture covers the document text.
"""
from __future__ import annotations

import math
import re
from functools import reduce
from statistics import median

from PIL import Image, ImageChops, ImageOps

# How far a pixel may sit from the background colour and still count as background.
DEFAULT_TOLERANCE = 32
# Share of the border that must be one colour before we call it a flat background.
FLAT_BORDER_SHARE = 0.85
# An island of background colour fully enclosed by the drawing - the loop of a
# signature, the hole in a letter - is cleared too, as long as it is small. A
# large enclosed area is more likely to be part of the picture, so it stays.
MAX_ENCLOSED_SHARE = 0.10
# Islands are looked for on a map no larger than this. Its cell counts as
# background when nearly all of it is: grain of a photo does not cut the paper
# into pieces, a line one pixel in four still does.
MAP_SIDE = 1000
BACKGROUND_CELL = round(255 * 0.8)


def load_normalised(source: str | Image.Image) -> Image.Image:
    """Take a file or a ready picture, keeping transparency whatever form it
    arrived in, and stand phone photos upright."""
    image = source if isinstance(source, Image.Image) else Image.open(source)
    image.load()
    image = ImageOps.exif_transpose(image)
    if image.mode == "RGBA":
        return image
    # "P" and "LA" carry transparency that a naive convert("RGB") would destroy,
    # and palette images announce it through info["transparency"].
    if image.mode in ("P", "LA", "PA") or "transparency" in image.info:
        return image.convert("RGBA")
    return image.convert("RGB")


def shown_size(source: str) -> tuple[int, int]:
    """Size of a picture file after standing upright, without decoding it."""
    with Image.open(source) as image:
        width, height = image.size
        if image.format == "TIFF":  # Pillow counts these upright by itself
            return width, height
        # The base class: a PNG's own getexif() decodes the whole picture.
        sideways = Image.Image.getexif(image).get(0x0112, 1) in (5, 6, 7, 8)
    return (height, width) if sideways else (width, height)


def has_transparency(image: Image.Image) -> bool:
    return image.mode == "RGBA" and image.getchannel("A").getextrema()[0] < 255


def border_colour(image: Image.Image) -> tuple[int, int, int] | None:
    """The colour filling the picture's border, or None if the border is busy."""
    width, height = image.size
    if width < 4 or height < 4:
        return None
    border = []
    for side in ((0, 0, width, 1), (0, height - 1, width, height),
                 (0, 0, 1, height), (width - 1, 0, width, height)):
        data = image.crop(side).convert("RGB").tobytes()
        border += zip(data[::3], data[1::3], data[2::3])
    candidate = [median(channel) for channel in zip(*border)]
    close = [pixel for pixel in border
             if all(abs(v - c) <= DEFAULT_TOLERANCE for v, c in zip(pixel, candidate))]
    if len(close) < len(border) * FLAT_BORDER_SHARE:
        return None
    return tuple(round(median(channel)) for channel in zip(*close))


def background_mask(
    image: Image.Image, colour: tuple[int, int, int], tolerance: int = DEFAULT_TOLERANCE
) -> Image.Image:
    """White where the picture stays, black where its background is cleared.

    Everything of the background's colour goes, except large areas closed in by
    the drawing: those are looked for on a small map of the picture.
    """
    near = [
        channel.point([255 * (abs(value - wanted) <= tolerance) for value in range(256)])
        for channel, wanted in zip(image.convert("RGB").split(), colour)
    ]
    background = reduce(ImageChops.darker, near)

    cell = math.ceil(max(image.size) / MAP_SIDE)
    small = background.reduce(cell) if cell > 1 else background
    islands = _large_islands(small.point(lambda share: 255 * (share >= BACKGROUND_CELL)))
    if islands:
        if cell > 1:
            islands = islands.resize(
                (small.width * cell, small.height * cell), Image.Resampling.NEAREST
            ).crop((0, 0, *image.size))
        background = ImageChops.subtract(background, islands)
    return ImageChops.invert(background)


def _large_islands(area: Image.Image) -> Image.Image | None:
    """The white areas that do not touch the edge and are too big to clear.

    Works on whole runs of a row, joined to the overlapping runs of the row
    above; every island is counted in the same single pass.
    """
    width, height = area.size
    limit = width * height * MAX_ENCLOSED_SHARE
    data = area.tobytes()
    parent: list[int] = []
    size: list[float] = []  # infinite when connected to the edge

    def root(run: int) -> int:
        while parent[run] != run:
            parent[run] = parent[parent[run]]
            run = parent[run]
        return run

    rows, above = [], []
    for y in range(height):
        row, first = [], 0
        for match in re.finditer(b"\xff+", data[y * width:(y + 1) * width]):
            start, end = match.span()
            run = len(parent)
            parent.append(run)
            on_edge = y in (0, height - 1) or start == 0 or end == width
            size.append(math.inf if on_edge else end - start)
            while first < len(above) and above[first][1] <= start:
                first += 1
            for other_start, _end, other in above[first:]:
                if other_start >= end:
                    break
                one, two = root(run), root(other)
                if one != two:
                    parent[one] = two
                    size[two] += size[one]
            row.append((start, end, run))
        rows.append(row)
        above = row

    large = {run for run in range(len(parent))
             if parent[run] == run and limit < size[run] < math.inf}
    if not large:
        return None
    kept = bytearray(width * height)
    for y, row in enumerate(rows):
        for start, end, run in row:
            if root(run) in large:
                kept[y * width + start:y * width + end] = b"\xff" * (end - start)
    return Image.frombytes("L", area.size, bytes(kept))


def drop_flat_background(image: Image.Image, colour: tuple[int, int, int]) -> Image.Image:
    """The picture with its background transparent."""
    mask = background_mask(image, colour)
    if image.mode == "RGBA":
        mask = ImageChops.darker(mask, image.getchannel("A"))
    cleared = image.convert("RGBA")
    cleared.putalpha(mask)
    return cleared
