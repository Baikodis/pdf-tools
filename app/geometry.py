"""Box geometry for the on-page editor: hit testing, dragging, resizing.

Pure numbers, no Tk, so the mouse behaviour can be tested without a window.
Boxes have y growing downwards, matching both Tk canvases and PDF page space as
PyMuPDF reports it. A tilted picture is its upright box plus an angle: degrees,
clockwise, around the middle of the box.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

HANDLE_SIZE = 10  # side of the square grab handles, in pixels
MIN_SIDE = 12  # a box may never be shrunk into nothing

CORNERS = ("nw", "ne", "sw", "se")


@dataclass(frozen=True)
class Box:
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    def normalised(self) -> "Box":
        return Box(
            min(self.x0, self.x1), min(self.y0, self.y1),
            max(self.x0, self.x1), max(self.y0, self.y1),
        )

    def corner(self, name: str) -> tuple[float, float]:
        x = self.x0 if name[1] == "w" else self.x1
        y = self.y0 if name[0] == "n" else self.y1
        return x, y

    def moved(self, dx: float, dy: float) -> "Box":
        return Box(self.x0 + dx, self.y0 + dy, self.x1 + dx, self.y1 + dy)


def centre(box: Box) -> tuple[float, float]:
    return (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2


def around(x: float, y: float, width: float, height: float) -> Box:
    """A box of the given size with its middle at (x, y)."""
    return Box(x - width / 2, y - height / 2, x + width / 2, y + height / 2)


def turned_point(
    x: float, y: float, about: tuple[float, float], angle: float
) -> tuple[float, float]:
    # Right angles are common and must stay exact, cos(90 deg) is not quite zero.
    cos, sin = {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}.get(
        angle % 360,
        (math.cos(math.radians(angle)), math.sin(math.radians(angle))),
    )
    dx, dy = x - about[0], y - about[1]
    return about[0] + dx * cos - dy * sin, about[1] + dx * sin + dy * cos


def corners(box: Box, angle: float = 0) -> dict[str, tuple[float, float]]:
    middle = centre(box)
    return {name: turned_point(*box.corner(name), middle, angle) for name in CORNERS}


def bounds(box: Box, angle: float = 0) -> Box:
    """The upright rectangle a tilted box takes up."""
    points = list(corners(box, angle).values())
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return Box(min(xs), min(ys), max(xs), max(ys))


def hit_test(box: Box, x: float, y: float, angle: float = 0,
             reach: float = HANDLE_SIZE) -> str | None:
    """Return the grabbed corner name, "body", or None for a miss."""
    x, y = turned_point(x, y, centre(box), -angle)
    for name in CORNERS:
        cx, cy = box.corner(name)
        if abs(x - cx) <= reach and abs(y - cy) <= reach:
            return name
    if box.x0 <= x <= box.x1 and box.y0 <= y <= box.y1:
        return "body"
    return None


def resize(box: Box, handle: str, x: float, y: float, angle: float = 0) -> Box:
    """Drag `handle` to (x, y), keeping the proportions.

    The opposite corner stays pinned - on the page, not in the picture's own
    tilted frame, where the arithmetic is done.
    """
    middle = centre(box)
    x, y = turned_point(x, y, middle, -angle)
    anchor_x, anchor_y = box.corner(_opposite(handle))
    sign_x = -1 if handle[1] == "w" else 1
    sign_y = -1 if handle[0] == "n" else 1
    # Grow to whichever axis the pointer pushed further, so the image follows
    # the cursor instead of lagging behind on the diagonal.
    factor = max((x - anchor_x) * sign_x / box.width, (y - anchor_y) * sign_y / box.height,
                 MIN_SIDE / min(box.width, box.height))
    width, height = box.width * factor, box.height * factor
    new = Box(
        anchor_x, anchor_y, anchor_x + sign_x * width, anchor_y + sign_y * height
    ).normalised()
    return around(*turned_point(*centre(new), middle, angle), width, height)


def grown(box: Box, factor: float) -> Box:
    """Resize around the middle."""
    factor = max(factor, MIN_SIDE / min(box.width, box.height))
    return around(*centre(box), box.width * factor, box.height * factor)


def keep_reachable(box: Box, angle: float, width: float, height: float,
                   margin: float) -> Box:
    """Let a picture hang over the edge of the page, but never leave it entirely.

    A picture wider than the page has to move both ways, so its edges are not
    tied to the page's: only a strip of `margin` must remain on it.
    """
    outer = bounds(box, angle)
    strip_x, strip_y = min(margin, outer.width), min(margin, outer.height)
    dx = max(strip_x - outer.x1, 0) + min(width - strip_x - outer.x0, 0)
    dy = max(strip_y - outer.y1, 0) + min(height - strip_y - outer.y0, 0)
    return box.moved(dx, dy)


def neat_angle(angle: float) -> float:
    """The same angle within -180..180, the way a person would write it."""
    angle = round((angle + 180) % 360 - 180, 2)
    return 180.0 if angle == -180 else angle + 0.0


def mirrored(angle: float, vertically: bool = False) -> float:
    """The angle a tilted picture gets when it is mirrored as seen on the page.

    The other half of the job is flipping its pixels left to right.
    """
    return neat_angle(180 - angle if vertically else -angle)


def quarter_turned(box: Box, page_w: float, page_h: float, turns: int) -> Box:
    """Where a box ends up when its page is turned clockwise by whole quarters.

    `page_w` and `page_h` are the page's size before the turn. The size of the
    box stays: the caller adds the turn to the picture's angle.
    """
    x, y = centre(box)
    for _ in range(turns % 4):
        x, y = page_h - y, x
        page_w, page_h = page_h, page_w
    return around(x, y, box.width, box.height)


def scaled(box: Box, factor: float) -> Box:
    return Box(box.x0 * factor, box.y0 * factor, box.x1 * factor, box.y1 * factor)


def fitted(image_w: int, image_h: int, page_w: float, page_h: float) -> Box:
    """Starting box for a freshly added image: centred, at most half the page."""
    scale = min(page_w / 2 / image_w, page_h / 2 / image_h, 1.0)
    w, h = image_w * scale, image_h * scale
    return Box((page_w - w) / 2, (page_h - h) / 2, (page_w + w) / 2, (page_h + h) / 2)


def _opposite(handle: str) -> str:
    return {"nw": "se", "ne": "sw", "sw": "ne", "se": "nw"}[handle]
