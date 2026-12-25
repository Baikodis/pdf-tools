"""Choosing by hand what part of a picture to keep: the frame, how the mouse and
the arrows move it, and how it looks.

While that goes on the document stays as it was; the editor shows `whole`, all of
the picture, in place of the cropped one. The frame is kept in whole pixels of the
picture as it is seen before the tilt, that is mirrored if the picture is.
"""
from __future__ import annotations

import math
import time
import tkinter as tk
from dataclasses import replace
from typing import TYPE_CHECKING, Callable, Sequence

from PIL import Image, ImageDraw

from . import geometry as geo
from .geometry import Box

if TYPE_CHECKING:
    from .editor import Item

Point = tuple[float, float]
Frame = tuple[int, int, int, int]

SAME_GESTURE = 0.8  # seconds between small steps that count as one change
SMALLEST = 24  # pixels of the screen, a side of the frame
LINE, ARM, THICK = 2, 16, 3  # of the frame; length and thickness of its handles
REACH_IN, REACH_OUT, REACH = 8, 10, 16  # where a handle can be taken, the least in all
FRAME_COLOUR, EDGE_COLOUR = "#ffffff", "#1f2933"
HALF = 128  # of 255: the veil over what goes and the lines of the thirds


def box_of(item: Item, crop: Frame) -> Box:
    """The place of another part of the picture, so that no pixel of it moves."""
    old, box = item.visible, item.box
    per_x, per_y = box.width / (old[2] - old[0]), box.height / (old[3] - old[1])
    dx = (crop[0] + crop[2] - old[0] - old[2]) / 2 * per_x
    dy = (crop[1] + crop[3] - old[1] - old[3]) / 2 * per_y
    middle = x, y = geo.centre(box)
    place = geo.turned_point(x + (-dx if item.flipped else dx), y + dy, middle, item.angle)
    return geo.around(*place, (crop[2] - crop[0]) * per_x, (crop[3] - crop[1]) * per_y)


class Cropping:
    def __init__(self, item: Item, px: Callable[[float], int]) -> None:
        """`px` turns sizes at 100 % into pixels of this screen."""
        self.item = item
        self.size = item.picture.size
        self.whole = replace(item, crop=None, box=box_of(item, (0, 0, *self.size)))
        self.frame = self._mirrored(item.visible)
        self._px = px
        self._past: list[Frame] = []
        self._grip: tuple[str, Point, Frame] | None = None
        self._rest = (0.0, 0.0)  # what the arrows have not made a whole pixel of yet
        self._nudged = -math.inf
        self._sheets: tuple[object, Image.Image, Image.Image] | None = None

    @property
    def crop(self) -> Frame:
        """The frame in the picture's own pixels."""
        return self._mirrored(self.frame)

    @property
    def points(self) -> tuple[float, float]:
        """The size of what is left on the page."""
        across, down = self._steps
        left, top, right, bottom = self.frame
        return (right - left) * across, (bottom - top) * down

    def _mirrored(self, frame: Frame) -> Frame:
        left, top, right, bottom = frame
        if self.whole.flipped:
            left, right = self.size[0] - right, self.size[0] - left
        return left, top, right, bottom

    @property
    def _steps(self) -> tuple[float, float]:
        """Points of the page that a pixel of the picture takes."""
        return self.whole.box.width / self.size[0], self.whole.box.height / self.size[1]

    def _pixel(self, point: Point) -> Point:
        box = self.whole.box
        x, y = geo.turned_point(*point, geo.centre(box), -self.whole.angle)
        return (x - box.x0) / self._steps[0], (y - box.y0) / self._steps[1]

    def _point(self, x: float, y: float) -> Point:
        """Of the page, by a place of the upright picture in points."""
        box = self.whole.box
        return geo.turned_point(box.x0 + x, box.y0 + y, geo.centre(box), self.whole.angle)

    def _corners(self, frame: Frame) -> list[Point]:
        across, down = self._steps
        left, top, right, bottom = frame
        return [self._point(x * across, y * down) for x, y in (
            (left, top), (right, top), (right, bottom), (left, bottom))]

    # ---- moving the frame --------------------------------------------

    def _on_screen(self, zoom: float) -> tuple[float, float, float, float]:
        """The frame in pixels of the screen from the upright picture's corner."""
        across, down = (step * zoom for step in self._steps)
        left, top, right, bottom = self.frame
        return left * across, top * down, right * across, bottom * down

    def _arm(self, side: float) -> float:
        """A handle of a corner takes no more than a third of a short side."""
        return min(self._px(ARM), side / 3)

    def part(self, point: Point, zoom: float) -> str | None:
        """What a press at a point of the page takes: a corner or a side by name,
        "body", "" on the part that goes and None beside the picture."""
        x, y = self._pixel(point)
        inside = 0 <= x <= self.size[0] and 0 <= y <= self.size[1]
        across, down = (step * zoom for step in self._steps)
        left, top, right, bottom = self._on_screen(zoom)
        x, y = x * across, y * down

        def end(at: float, low: float, high: float, corner: bool) -> int | None:
            """-1 or 1 at an end of a side, 0 between them, None beyond."""
            near = min(self._px(REACH_IN), (high - low) / 4)
            far = max(self._px(REACH_OUT), self._px(REACH) - near)
            if corner:
                near = max(near, self._arm(high - low))
            if not low - far <= at <= high + far:
                return None
            return -1 if at <= low + near else 1 if at >= high - near else 0

        level, upright = end(x, left, right, False), end(y, top, bottom, False)
        if level is None or upright is None:
            return "" if inside else None
        if not level and not upright:
            return "body"
        # The arms of a corner are longer than the sides are thick.
        if upright:
            level = end(x, left, right, True)
        if level:
            upright = end(y, top, bottom, True)
        return {-1: "n", 0: "", 1: "s"}[upright] + {-1: "w", 0: "", 1: "e"}[level]

    def grab(self, part: str, point: Point) -> None:
        self._remember()
        self._grip = part, self._pixel(point), self.frame

    def drag(self, point: Point, zoom: float) -> None:
        part, start, began = self._grip
        x, y = self._pixel(point)
        by = x - start[0], y - start[1]
        if part == "body":
            self._shift(began, *(round(side) for side in by))
            return
        frame = list(began)
        for axis, (low, high) in enumerate(("we", "ns")):
            first, last = began[axis], began[axis + 2]
            least = math.ceil(self._px(SMALLEST) / (self._steps[axis] * zoom) - 1e-6)
            least = min(least, last - first)
            if low in part:
                frame[axis] = min(max(round(first + by[axis]), 0), last - least)
            elif high in part:
                frame[axis + 2] = max(min(round(last + by[axis]), self.size[axis]),
                                      first + least)
        self.frame = tuple(frame)

    def nudge(self, dx: float, dy: float) -> None:
        """Carry the frame by points of the page. A quick row of steps is one change."""
        now = time.monotonic()
        if now - self._nudged >= SAME_GESTURE:
            rest = self._rest  # slow presses add up too
            self._remember()
            self._rest = rest
        self._nudged = now
        dx, dy = geo.turned_point(dx, dy, (0, 0), -self.whole.angle)
        wanted = [rest + by / step for rest, by, step in zip(self._rest, (dx, dy), self._steps)]
        whole = [round(by) for by in wanted]
        self._shift(self.frame, *whole)
        self._rest = wanted[0] - whole[0], wanted[1] - whole[1]

    def _shift(self, frame: Frame, dx: int, dy: int) -> None:
        dx = min(max(dx, -frame[0]), self.size[0] - frame[2])
        dy = min(max(dy, -frame[1]), self.size[1] - frame[3])
        self.frame = frame[0] + dx, frame[1] + dy, frame[2] + dx, frame[3] + dy

    def reset(self) -> None:
        self._remember()
        self.frame = 0, 0, *self.size

    def undo(self) -> bool:
        """Back to before the last movement; False if there was none."""
        self._nudged = -math.inf
        while self._past:
            frame = self._past.pop()
            if frame != self.frame:
                self.frame = frame
                return True
        return False

    def _remember(self) -> None:
        self._past.append(self.frame)
        self._nudged, self._rest = -math.inf, (0.0, 0.0)

    # ---- drawing -----------------------------------------------------

    def window(self, zoom: float) -> Box:
        """The part of the page to draw all of the picture in. It begins a whole
        number of pixels before what was left of it, or that would stir as the rest
        appears. One pixel more than needed: a picture that fills its window is
        stretched to the edges of it."""
        inner = geo.bounds(self.item.box, self.item.angle)
        outer = geo.bounds(self.whole.box, self.whole.angle)
        if self.item.crop is None:
            return outer
        x0, y0 = (
            kept - (math.ceil((kept - edge) * zoom) + 1) / zoom
            for kept, edge in ((inner.x0, outer.x0), (inner.y0, outer.y0))
        )
        return Box(x0, y0, outer.x1, outer.y1)

    def shade(self, key: object, sheet: Callable[[], Image.Image],
              spot: Callable[[Point], Point], thirds: bool) -> Image.Image:
        """What `sheet` draws, with the part that goes darkened. `spot` turns a point
        of the page into one of the sheet. While `key` is the same only the frame has
        moved, and the sheet is neither drawn nor darkened again.

        Done here and not by Tk, which knows nothing half transparent.
        """
        if self._sheets is None or self._sheets[0] != key:
            light = sheet()
            dark = light.copy()
            _fill(dark, "black", [spot(at) for at in self._corners((0, 0, *self.size))], HALF)
            self._sheets = key, light, dark
        _key, light, dark = self._sheets
        done = dark.copy()
        frame = nw, ne, se, sw = [spot(point) for point in self._corners(self.frame)]
        lines = [
            (_between(a, b, share), _between(c, d, share))
            for share in (1 / 3, 2 / 3) for (a, b), (c, d) in (((nw, ne), (sw, se)),
                                                               ((nw, sw), (ne, se)))
        ] if thirds else []
        _fill(done, light, frame, 255)
        _fill(done, "white", frame, 0, lines, self._px(1))
        return done

    def draw(self, canvas: tk.Canvas, spot: Callable[[Point], Point], zoom: float) -> None:
        """The frame with its handles, by Tk. A thin dark edge around all of it
        keeps it visible on white paper."""
        def places(points: list[Point]) -> list[float]:
            return [c for x, y in points for c in spot(self._point(x / zoom, y / zoom))]

        left, top, right, bottom = self._on_screen(zoom)
        frame = places([(left, top), (right, top), (right, bottom), (left, bottom)])
        shapes = [places(shape) for shape in self._handles(left, top, right, bottom)]
        line, edge = self._px(LINE), self._px(1)
        for colour, more in ((EDGE_COLOUR, edge), (FRAME_COLOUR, 0)):
            canvas.create_polygon(
                *frame, fill="", outline=colour, width=line + 2 * more, joinstyle="miter"
            )
            for shape in shapes:
                canvas.create_polygon(
                    *shape, fill=colour, outline=colour if more else "", width=2 * more,
                    joinstyle="miter",
                )

    def _handles(self, left: float, top: float, right: float, bottom: float) -> list:
        """Outlines of the handles. They stand out of the frame, or they would
        hardly be seen, and begin under its line: tilted edges that only met would
        let dark specks through."""
        outer = self._px(LINE) / 2 + self._px(THICK)
        shapes = []
        for x, across in ((left, 1), (right, -1)):
            for y, down in ((top, 1), (bottom, -1)):
                wide = max(self._arm(right - left) - outer, 0)
                tall = max(self._arm(bottom - top) - outer, 0)
                shapes.append([(x + a * across, y + b * down) for a, b in (
                    (-outer, -outer), (wide, -outer), (wide, 0),
                    (0, 0), (0, tall), (-outer, tall))])
        for low, high, turn in ((left, right, False), (top, bottom, True)):
            gap = high - low - 2 * self._arm(high - low) - 2 * self._px(4)
            half = min(self._px(ARM), gap) / 2
            if half < self._px(2):
                continue  # no room for it, the side can be taken all the same
            middle = (low + high) / 2
            for near, far in ((left if turn else top, -1),
                              (right if turn else bottom, 1)):
                far = near + far * outer
                strip = [(middle - half, near), (middle + half, near),
                         (middle + half, far), (middle - half, far)]
                shapes.append([(b, a) for a, b in strip] if turn else strip)
        return shapes


def _fill(sheet: Image.Image, what: Image.Image | str, corners: list[Point],
          strength: int, lines: Sequence[tuple[Point, Point]] = (), width: int = 0) -> None:
    """Lay another sheet of the size or a colour over a polygon, `strength` of 255,
    and, half transparent, along lines in it."""
    xs, ys = zip(*corners)
    x0, y0 = max(math.floor(min(xs)), 0), max(math.floor(min(ys)), 0)
    x1, y1 = min(math.ceil(max(xs)), sheet.width), min(math.ceil(max(ys)), sheet.height)
    if x0 >= x1 or y0 >= y1 or not (strength or lines):
        return
    # Twice as large and then halved, for smooth edges.
    mask = Image.new("L", ((x1 - x0) * 2, (y1 - y0) * 2))
    draw = ImageDraw.Draw(mask)

    def place(points: Sequence[Point]) -> list[Point]:
        return [((x - x0) * 2, (y - y0) * 2) for x, y in points]

    if strength:
        draw.polygon(place(corners), fill=strength)
    for line in lines:
        draw.line(place(line), fill=HALF, width=2 * width)
    area = x0, y0, x1, y1
    # Pillow lays a picture through a mask three times as fast as a bare colour.
    over = (Image.new("RGB", (x1 - x0, y1 - y0), what) if isinstance(what, str)
            else what.crop(area))
    sheet.paste(over, area, mask.reduce(2))


def _between(a: Point, b: Point, share: float) -> Point:
    return a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share
