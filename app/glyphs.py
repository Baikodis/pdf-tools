"""Line icons of the menus and dialogs, drawn on a 16 × 16 grid."""
from __future__ import annotations

import math

from PIL import Image, ImageDraw

_SMOOTH = 8  # drawn this many times larger, then scaled down


class _Pen:
    """Paints a mask; the coordinates are those of the grid."""

    def __init__(self, side: int, stroke: float) -> None:
        self.mask = Image.new("L", (side * _SMOOTH, side * _SMOOTH), 0)
        self.d = ImageDraw.Draw(self.mask)
        self.k = side * _SMOOTH / 16
        self.half = stroke * _SMOOTH / 2

    def line(self, *points, closed: bool = False, ink: int = 255) -> None:
        """Round ends and joints; ImageDraw leaves notches in a thick corner."""
        half = self.half
        spots = [(x * self.k, y * self.k) for x, y in points]
        for x, y in spots:
            self.d.ellipse((x - half, y - half, x + half, y + half), fill=ink)
        for (x0, y0), (x1, y1) in zip(spots, spots[1:] + spots[:1] if closed else spots[1:]):
            length = math.hypot(x1 - x0, y1 - y0) or 1
            dx, dy = (y1 - y0) / length * half, (x0 - x1) / length * half
            self.d.polygon([(x0 + dx, y0 + dy), (x1 + dx, y1 + dy),
                            (x1 - dx, y1 - dy), (x0 - dx, y0 - dy)], fill=ink)

    def shape(self, *points, ink: int = 255) -> None:
        self.d.polygon([(x * self.k, y * self.k) for x, y in points], fill=ink)
        self.line(*points, closed=True, ink=ink)

    def box(self, x0, y0, x1, y1, radius=1.5, ink=None) -> None:
        """An outline whose middle runs along the given edges."""
        k, half = self.k, self.half
        self.d.rounded_rectangle(
            (x0 * k - half, y0 * k - half, x1 * k + half, y1 * k + half),
            radius=radius * k + half, fill=ink, outline=255, width=round(2 * half))

    def arc(self, x, y, radius, start, end) -> None:
        """Degrees grow clockwise from three o'clock."""
        steps = max(int(abs(end - start) / 4), 2)
        self.line(*(
            (x + radius * math.cos(math.radians(start + (end - start) * i / steps)),
             y + radius * math.sin(math.radians(start + (end - start) * i / steps)))
            for i in range(steps + 1)))

    def turn(self, how) -> None:
        self.mask = self.mask.transpose(how)


def _rotate_right(p: _Pen) -> None:
    """The same arrow as on the button that turns the sheet."""
    p.arc(8, 8.75, 5.25, 0, 285)
    p.d.polygon([(x * p.k, y * p.k) for x, y in ((8.6, 0.4), (13.9, 3.5), (8.6, 6.6))],
                fill=255)


def _rotate_left(p: _Pen) -> None:
    _rotate_right(p)
    p.turn(Image.FLIP_LEFT_RIGHT)


def _mirror(p: _Pen) -> None:
    """Left and right swap places: a solid half, its outline, the axis between."""
    p.shape((5.4, 3.6), (5.4, 12.4), (1.4, 12.4))
    p.line((10.6, 3.6), (10.6, 12.4), (14.6, 12.4), closed=True)
    for y in (1.2, 5.2, 9.2, 13.2):
        p.line((8, y), (8, y + 1.6))


def _mirror_down(p: _Pen) -> None:
    _mirror(p)
    p.turn(Image.ROTATE_270)


def _crop(p: _Pen) -> None:
    p.line((4.5, 1.5), (4.5, 11.5), (14.5, 11.5))
    p.line((1.5, 4.5), (11.5, 4.5), (11.5, 14.5))


def _angle(p: _Pen) -> None:
    p.line((10.6, 2.6), (2, 13), (14, 13))
    p.arc(2, 13, 7.2, 0, -50)


def _no_background(p: _Pen) -> None:
    """The chessboard that stands for transparency."""
    p.box(2, 2, 14, 14, radius=1.5)
    k = p.k
    for column, row in ((0, 0), (2, 0), (1, 1), (0, 2), (2, 2)):
        x, y = 3.5 + 3 * column, 3.5 + 3 * row
        p.d.rectangle((x * k, y * k, (x + 3) * k - 1, (y + 3) * k - 1), fill=255)


def _centre(p: _Pen) -> None:
    p.box(2.5, 1.5, 13.5, 14.5)
    p.d.rounded_rectangle([v * p.k for v in (5.5, 5.75, 10.5, 10.25)], radius=p.k, fill=255)


def _fit(p: _Pen) -> None:
    p.box(2.5, 1.5, 13.5, 14.5)
    p.line((5.6, 10.8), (10.4, 5.2))
    p.line((7.7, 5), (10.6, 5), (10.6, 7.9))
    p.line((5.4, 8.1), (5.4, 11), (8.3, 11))


def _page(p: _Pen) -> None:
    p.line((9, 1.5), (4.5, 1.5), (3, 3), (3, 13), (4.5, 14.5), (11.5, 14.5), (13, 13),
           (13, 5.5), (9, 1.5), (9, 5.5), (13, 5.5))


def _cut(p: _Pen) -> None:
    p.arc(4, 12, 2.2, 0, 360)
    p.arc(12, 12, 2.2, 0, 360)
    p.line((5.2, 10.2), (11.2, 1.5))
    p.line((10.8, 10.2), (4.8, 1.5))


def _copy(p: _Pen) -> None:
    p.line((10.5, 2), (3.5, 2), (2, 3.5), (2, 10.5))
    p.box(5, 5, 14, 14, radius=1.75)


def _paste(p: _Pen) -> None:
    p.box(2.75, 2.75, 13.25, 14.5)
    p.box(5.5, 1.25, 10.5, 4.25, radius=1, ink=0)


def _duplicate(p: _Pen) -> None:
    _copy(p)
    p.line((9.5, 7.25), (9.5, 11.75))
    p.line((7.25, 9.5), (11.75, 9.5))


def _delete(p: _Pen) -> None:
    p.line((2, 4), (14, 4))
    p.line((5.75, 4), (5.75, 1.75), (10.25, 1.75), (10.25, 4))
    p.line((3.5, 4), (4.25, 14.25), (11.75, 14.25), (12.5, 4))
    p.line((6.5, 7), (6.5, 11.25))
    p.line((9.5, 7), (9.5, 11.25))


def _picture(p: _Pen) -> None:
    """A landscape with a plus in the corner."""
    p.line((8.5, 2.5), (3, 2.5), (1.5, 4), (1.5, 12.5), (3, 14), (12, 14), (13.5, 12.5),
           (13.5, 8.5))
    p.line((2.2, 12.6), (5.7, 8.6), (11, 13.6))
    p.line((12.5, 1), (12.5, 6))
    p.line((10, 3.5), (15, 3.5))


def _check(p: _Pen) -> None:
    p.line((2.75, 8.5), (6.25, 12), (13.25, 4.5))


def _info(p: _Pen) -> None:
    p.d.ellipse((0, 0, 16 * p.k - 1, 16 * p.k - 1), fill=255)
    p.line((8, 7.6), (8, 11.6), ink=0)
    p.line((8, 4.5), (8, 4.6), ink=0)


def _error(p: _Pen) -> None:
    p.d.ellipse((0, 0, 16 * p.k - 1, 16 * p.k - 1), fill=255)
    p.line((8, 4.3), (8, 8.6), ink=0)
    p.line((8, 11.5), (8, 11.6), ink=0)


DRAW = {
    "rotate-left": _rotate_left, "rotate-right": _rotate_right,
    "mirror": _mirror, "mirror-down": _mirror_down,
    "crop": _crop, "angle": _angle, "no-background": _no_background,
    "centre": _centre, "fit": _fit, "page": _page,
    "cut": _cut, "copy": _copy, "paste": _paste, "duplicate": _duplicate,
    "delete": _delete, "picture": _picture, "check": _check,
    "info": _info, "error": _error,
}


def draw(name: str, side: int, stroke: float) -> Image.Image:
    """The mask of an icon, `side` pixels across, with lines `stroke` wide."""
    pen = _Pen(side, stroke)
    DRAW[name](pen)
    return pen.mask.resize((side, side), Image.LANCZOS)


def app_icon(side: int) -> Image.Image:
    """A sheet with lines of text on a blue tile."""
    size = side * _SMOOTH
    k = size / 32
    look = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(look)
    d.rounded_rectangle((k, k, 31 * k, 31 * k), radius=7 * k, fill="#2563eb")
    d.polygon([(x * k, y * k) for x, y in (
        (9, 6), (18.5, 6), (24, 11.5), (24, 26), (9, 26))], fill="white")
    d.polygon([(x * k, y * k) for x, y in ((18.5, 6), (24, 11.5), (18.5, 11.5))],
              fill="#9dbcf7")
    if side >= 24:  # smaller, the lines run together
        for y, end in ((15, 21), (18.5, 21), (22, 17)):
            d.rectangle((12 * k, y * k, end * k, (y + 1.6) * k), fill="#2563eb")
    return look.resize((side, side), Image.LANCZOS)
