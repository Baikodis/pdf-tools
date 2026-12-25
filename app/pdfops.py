"""PDF operations without any UI: page rendering, image placement, DOCX export.

Coordinates here are always PDF points on the page as the user sees it - with
the file's own /Rotate and the user's quarter turns applied - so the caller
converts screen pixels before calling in. Turns are counted in quarters,
clockwise.
"""
from __future__ import annotations

import io
import math
from dataclasses import astuple, dataclass
from pathlib import Path
from typing import Mapping

import pymupdf
from PIL import Image, ImageOps

from . import geometry as geo
from .geometry import Box

# An image placed on a page never needs more pixels than this per PDF point.
# 200 dpi / 72 points-per-inch, so a full A4 page stays around 1.6k x 2.3k.
MAX_PIXELS_PER_POINT = 200 / 72
# A page mostly covered by a picture is a scan; a handful of letters on it (a
# stamp, a page number) must not decide which way up it is.
SCAN_COVER_SHARE = 0.5
SCAN_MAX_LETTERS = 200

_CLOCKWISE = {
    1: Image.Transpose.ROTATE_270,  # Pillow counts anticlockwise
    2: Image.Transpose.ROTATE_180,
    3: Image.Transpose.ROTATE_90,
}


@dataclass(frozen=True)
class Placement:
    """One image pinned to a rectangle of one page, in PDF points.

    The rectangle is the upright one; the picture is mirrored left to right if
    `flipped`, then tilted clockwise by `angle` around its middle.

    `image` carries an already prepared picture (transparency applied); when it
    is None the file at `image_path` is embedded as it sits on disk.
    """

    page: int
    image_path: str
    x0: float
    y0: float
    x1: float
    y1: float
    image: Image.Image | None = None
    angle: float = 0
    flipped: bool = False

    @property
    def box(self) -> Box:
        return Box(self.x0, self.y0, self.x1, self.y1)


def page_count(pdf_path: str | Path) -> int:
    with pymupdf.open(pdf_path) as doc:
        return doc.page_count


def turned(image: Image.Image, turns: int) -> Image.Image:
    """The picture turned clockwise by whole quarters, without resampling."""
    turns %= 4
    return image.transpose(_CLOCKWISE[turns]) if turns else image


def _turn_page(page: pymupdf.Page, turns: int) -> None:
    if turns % 4:
        page.set_rotation((page.rotation + 90 * turns) % 360)


def page_image(
    pdf_path: str | Path, page: int, zoom: float, turns: int = 0,
    clip: Box | None = None,
) -> Image.Image:
    """Render one page, or the part of it inside `clip`, at `zoom` pixels per point."""
    with pymupdf.open(pdf_path) as doc:
        _turn_page(doc[page], turns)
        pix = doc[page].get_pixmap(
            matrix=pymupdf.Matrix(zoom, zoom), alpha=False,
            clip=pymupdf.Rect(*astuple(clip)) if clip else None,
        )
        return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def render_page(
    pdf_path: str | Path, page: int, zoom: float, turns: int = 0,
    clip: Box | None = None,
) -> tuple[bytes, int, int]:
    """The same as PNG bytes with the width and the height."""
    image = page_image(pdf_path, page, zoom, turns, clip)
    png = io.BytesIO()
    image.save(png, format="PNG")
    return png.getvalue(), *image.size


def page_size(pdf_path: str | Path, page: int, turns: int = 0) -> tuple[float, float]:
    """Page width and height in points, as displayed (rotation applied)."""
    with pymupdf.open(pdf_path) as doc:
        _turn_page(doc[page], turns)
        rect = doc[page].rect
        return rect.width, rect.height


def _print_side(points: float) -> int:
    return max(1, round(points * MAX_PIXELS_PER_POINT))


def for_print(image: Image.Image, width: float, height: float,
              mask: Image.Image | None = None,
              crop: tuple[float, float, float, float] | None = None) -> Image.Image:
    """The picture, or the `crop` of it, with no more pixels than its place on
    the page needs, `width` by `height` points."""
    if crop is None:
        crop = (0, 0, *image.size)
    part, crop = _part(image, crop, mask)
    size = (min(round(crop[2] - crop[0]) or 1, _print_side(width)),
            min(round(crop[3] - crop[1]) or 1, _print_side(height)))
    if (0, 0, *part.size) == crop and size == part.size:
        return part
    return part.resize(size, Image.Resampling.LANCZOS, box=crop, reducing_gap=2.0)


def _part(image: Image.Image, box: tuple[float, float, float, float],
          mask: Image.Image | None) -> tuple[Image.Image, tuple]:
    """Whole pixels covering `box`, with the mask applied, and the box in them."""
    left, top = max(math.floor(box[0]), 0), max(math.floor(box[1]), 0)
    outer = (left, top, max(min(math.ceil(box[2]), image.width), left + 1),
             max(min(math.ceil(box[3]), image.height), top + 1))
    if mask is None and outer == (0, 0, *image.size):
        part = image
    else:
        part = image.crop(outer)
    if mask is not None:
        part = part.convert("RGBA")
        part.putalpha(mask.crop(outer))
    inner = (max(box[0] - left, 0), max(box[1] - top, 0),
             min(box[2] - left, part.width), min(box[3] - top, part.height))
    return part, inner


def _encode(image: Image.Image, rect: pymupdf.Rect) -> bytes:
    """Encode a picture for embedding, shrinking it if it dwarfs its box.

    Anything with an alpha channel goes out as PNG - JPEG would flatten the
    transparency and paint a solid rectangle over the page.
    """
    # One pixel of tolerance: a picture reduced beforehand is not to be blurred
    # once more over a rounding.
    if (image.width > _print_side(rect.width) + 1
            or image.height > _print_side(rect.height) + 1):
        image = for_print(image, rect.width, rect.height)

    buf = io.BytesIO()
    if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
        image.convert("RGBA").save(buf, format="PNG", optimize=True)
    else:
        image.convert("RGB").save(buf, format="JPEG", quality=88, optimize=True)
    return buf.getvalue()


def draw_picture(image: Image.Image, box: Box, angle: float, flipped: bool,
                 scale: float, window: Box, mask: Image.Image | None = None,
                 crop: tuple[float, float, float, float] | None = None,
                 rough: bool = False) -> Image.Image:
    """The part of a placed picture seen through `window`, `scale` pixels a point.

    Used for the screen and for Word, so that both match the PDF. The result has
    an alpha channel: a tilted picture does not fill its window. Only what the
    window shows is worked on. `crop` is the part of `image` that fills the box.
    `rough` is several times faster and not as smooth.
    """
    crop = crop or (0, 0, *image.size)
    per_x = (crop[2] - crop[0]) / box.width  # pixels of the image a point
    per_y = (crop[3] - crop[1]) / box.height
    size = max(round(window.width * scale), 1), max(round(window.height * scale), 1)

    # What the window shows, in points from the corner of the upright picture.
    middle = geo.centre(box)
    corners = [geo.turned_point(*window.corner(name), middle, -angle) for name in geo.CORNERS]
    rim = 0 if angle % 360 == 0 else 4 * max(1 / scale, 1 / per_x, 1 / per_y)
    left = max(min(x for x, _ in corners) - box.x0 - rim, 0)
    top = max(min(y for _, y in corners) - box.y0 - rim, 0)
    right = min(max(x for x, _ in corners) - box.x0 + rim, box.width)
    bottom = min(max(y for _, y in corners) - box.y0 + rim, box.height)
    if left >= right or top >= bottom:
        return Image.new("RGBA", size)

    def pixels(left: float, right: float) -> tuple[float, float]:
        if flipped:
            left, right = box.width - right, box.width - left
        return crop[0] + left * per_x, crop[0] + right * per_x

    smaller = scale < per_x and scale < per_y and not rough
    filling = (abs((right - left) * scale - size[0]) < 0.51
               and abs((bottom - top) * scale - size[1]) < 0.51 and not rough)
    if angle % 360 == 0 and filling:
        wanted = size
    elif smaller:
        # Whole steps of the grid, so that the pieces of a picture seen one after
        # another on scrolling are the same picture.
        columns, rows = max(round(box.width * scale), 1), max(round(box.height * scale), 1)
        step_x, step_y = box.width / columns, box.height / rows
        left, right = math.floor(left / step_x) * step_x, math.ceil(right / step_x) * step_x
        top, bottom = math.floor(top / step_y) * step_y, math.ceil(bottom / step_y) * step_y
        wanted = max(round((right - left) / step_x), 1), max(round((bottom - top) / step_y), 1)
    else:
        # Enlarged: whole pixels of the picture, the turning does the rest.
        x0, x1 = pixels(left, right)
        x0, x1 = max(math.floor(x0), crop[0]), min(math.ceil(x1), crop[2])
        y0 = max(math.floor(crop[1] + top * per_y), crop[1])
        y1 = min(math.ceil(crop[1] + bottom * per_y), crop[3])
        left, right = (x0 - crop[0]) / per_x, (x1 - crop[0]) / per_x
        if flipped:
            left, right = box.width - right, box.width - left
        top, bottom = (y0 - crop[1]) / per_y, (y1 - crop[1]) / per_y
        wanted = None

    x0, x1 = pixels(left, right)
    part, inner = _part(
        image, (x0, crop[1] + top * per_y, x1, crop[1] + bottom * per_y), mask
    )
    part = part.convert("RGBA")
    if wanted is not None and (wanted != part.size or inner != (0, 0, *part.size)):
        part = part.resize(wanted, Image.Resampling.LANCZOS, box=inner)
    if flipped:
        part = ImageOps.mirror(part)
    if angle % 360 == 0 and filling:
        return part

    per_x, per_y = part.width / (right - left), part.height / (bottom - top)
    pad = 0
    if angle % 90:
        pad = 1  # a transparent rim smooths the slanted edges
        part = ImageOps.expand(part, pad, (0, 0, 0, 0))

    # Pillow asks where each pixel of the result comes from.
    def source(x: float, y: float) -> tuple[float, float]:
        x, y = geo.turned_point(x, y, middle, -angle)
        return (x - box.x0 - left) * per_x + pad, (y - box.y0 - top) * per_y + pad
    start = source(window.x0, window.y0)
    right = source(window.x0 + 1 / scale, window.y0)
    down = source(window.x0, window.y0 + 1 / scale)
    return part.transform(size, Image.Transform.AFFINE, (
        right[0] - start[0], down[0] - start[0], start[0],
        right[1] - start[1], down[1] - start[1], start[1],
    ), Image.Resampling.BILINEAR if rough else Image.Resampling.BICUBIC)


def _insert(page: pymupdf.Page, placement: Placement) -> None:
    """Draw one picture so that it looks as placed on the page as displayed.

    `insert_image` works in the page's unrotated space: on a page carrying
    /Rotate it would put the picture sideways and in the wrong place. So the
    placement is turned back first.
    """
    rotation = page.rotation
    middle = pymupdf.Point(geo.centre(placement.box)) * page.derotation_matrix
    box = geo.around(middle.x, middle.y, placement.box.width, placement.box.height)
    angle = (placement.angle - rotation) % 360
    if placement.image is None:
        with Image.open(placement.image_path) as original:
            original.load()
            image = original
    else:
        image = placement.image
    if placement.flipped:
        image = ImageOps.mirror(image)

    page.set_rotation(0)
    if not page.is_wrapped:  # leftovers of the page's own transformations
        page.wrap_contents()
    rect = pymupdf.Rect(*astuple(geo.bounds(box, angle)))
    if angle % 90 == 0:
        page.insert_image(
            rect, stream=_encode(turned(image, round(angle / 90)), rect),
            keep_proportion=False, overlay=True,
        )
    else:
        # insert_image only knows right angles, a page can be shown at any.
        with pymupdf.open() as sheet:
            whole = sheet.new_page(width=box.width, height=box.height).rect
            sheet[0].insert_image(whole, stream=_encode(image, whole),
                                  keep_proportion=False)
            page.show_pdf_page(rect, sheet, 0, rotate=-angle, overlay=True)
    page.set_rotation(rotation)


def apply_placements(
    pdf_path: str | Path,
    out_path: str | Path,
    placements: list[Placement],
    turns: Mapping[int, int] | None = None,
) -> None:
    """Write a copy of the PDF with the pages turned and every picture drawn on top.

    `turns` maps a page index to clockwise quarter turns. Placements are given
    on the page as it looks after turning.
    """
    with pymupdf.open(pdf_path) as doc:
        for index, count in (turns or {}).items():
            _turn_page(doc[index], count)
        for placement in placements:
            _insert(doc[placement.page], placement)
        doc.save(out_path, garbage=3, deflate=True)


def quarter_of(dx: float, dy: float) -> int:
    """Clockwise quarter turns of a direction, y growing down: (0, 1) -> 1."""
    if abs(dx) >= abs(dy):
        return 0 if dx >= 0 else 2
    return 1 if dy > 0 else 3


def _upright_rotation(page: pymupdf.Page) -> int:
    """The /Rotate value at which this page reads normally.

    The text decides: Word has no sideways body text, so a page of text goes in
    readable even if the user left it on its side. A scan has nothing but the
    way the user turned it.
    """
    data = page.get_text("dict")  # always in unrotated coordinates
    votes = [0, 0, 0, 0]
    for block in data["blocks"]:
        for line in block.get("lines", []):
            letters = sum(len(s["text"].strip()) for s in line["spans"])
            votes[quarter_of(*line["dir"])] += letters
    letters = sum(votes)
    pictures = sum(
        abs(pymupdf.Rect(b["bbox"]).get_area())
        for b in data["blocks"] if b.get("type") == 1
    )
    is_scan = pictures > abs(page.rect.get_area()) * SCAN_COVER_SHARE
    if not letters or (is_scan and letters < SCAN_MAX_LETTERS):
        return page.rotation
    return -votes.index(max(votes)) % 4 * 90


def make_upright(pdf_path: str | Path, out_path: str | Path) -> dict[int, int]:
    """Write a copy with every page readable and free of /Rotate.

    PyMuPDF reports text in unrotated coordinates, so a page that merely *looks*
    upright thanks to /Rotate arrives at the converter as vertical text.

    Returns the rewritten pages and by how many quarters clockwise each now
    differs from what was on display. Empty, with nothing written, when the
    document needs no such help.
    """
    with pymupdf.open(pdf_path) as doc:
        changed: dict[int, int] = {}
        for page in doc:
            wanted = _upright_rotation(page)
            if not wanted and not page.rotation:
                continue
            changed[page.number] = (wanted - page.rotation) // 90 % 4
            page.set_rotation(wanted)
            if wanted:
                # remove_rotation() forgets the crop box, and what was cropped
                # away would surface in Word. PyMuPDF gives the crop box with y
                # growing down and takes the media box as the file stores it.
                crop, top = pymupdf.Rect(page.cropbox), page.mediabox.y1
                page.set_mediabox(
                    pymupdf.Rect(crop.x0, top - crop.y1, crop.x1, top - crop.y0)
                )
                page.remove_rotation()
        if changed:
            doc.save(out_path)
        return changed
