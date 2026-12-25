"""Canvas editor: a PDF page with images laid on top of it.

Everything about a picture is kept in PDF points of the page as displayed; the
canvas only shows that at the current zoom. `on_press`, `on_motion` and
`on_release` take canvas pixels, so a test can drive them without a mouse.
"""
from __future__ import annotations

import math
import shutil
import time
import tkinter as tk
import weakref
from dataclasses import astuple, dataclass, replace
from functools import wraps
from pathlib import Path
from tkinter import ttk
from typing import Callable

from PIL import Image, ImageDraw, ImageTk

from . import geometry as geo
from . import jobs
from . import overlay
from .cropping import SAME_GESTURE, Cropping, box_of
from .geometry import Box
from .pdfops import (
    MAX_PIXELS_PER_POINT, Placement, draw_picture, for_print, page_count, page_image,
    page_size,
)
from .picture import Picture
from .theme import ACCENT, DESK, theme_for
from .worker import SCREEN, Worker

PAGE_EDGE = "#c9d0d8"
HANDLE_COLOUR = "#ffffff"
GUIDE_COLOUR = "#e0457b"
WAITING_COLOUR = "#e9edf2"  # in place of a picture that is still being read

PAGE_MARGIN = 20  # pixels of desk around a page that fits
KNOB_DISTANCE = 28  # from the picture's edge to the knob that tilts it
SNAP = 5  # pixels within which a dragged picture catches the middle of the page
TILT_STEP = 15
REACHABLE = 24  # pixels of a picture that always stay on the page
OUTSIDE_VEIL = 0.65  # over what hangs outside the page and will not be printed
ZOOM_STEP = 1.2
MIN_ZOOM, MAX_ZOOM = 0.1, 6.0  # 1.0 is life size
MAX_WHOLE_PAGE = 12_000_000  # pixels; a bigger page is rendered piece by piece
MAX_PAGE_AT_ONCE = 4_000_000  # a bigger one is rendered whole only when it is scrolled
MAX_WHOLE_PICTURE = 2_000_000  # the same for a picture
MAX_AT_ONCE = 400_000  # pixels; a bigger one is drawn roughly first
SMOOTH_AFTER = 80  # milliseconds without changes, and then properly
HISTORY = 50
HISTORY_WEIGHT = 800_000_000  # bytes of pictures that only the history still needs
PASTE_SHIFT = 14  # points, so that a copy does not hide its original
COPY_SIDE = 2000  # pixels of a picture handed to other programs
FOLLOW_EVERY = 50  # milliseconds between looks at the process that writes a PDF
PT_PER_PIXEL = 0.75  # a screenshot goes in at its size on screen


@dataclass(eq=False)
class Item:
    """One image the user has put on a page.

    `box` is upright; the picture is mirrored if `flipped`, then tilted by
    `angle` degrees clockwise around the middle of the box.
    """

    page: int
    picture: Picture  # shared with every copy of the item
    box: Box  # of what is visible, that is after cropping
    drop: bool | None = None  # clear the background; None: unless it came transparent
    crop: tuple[int, int, int, int] | None = None  # in pixels of the picture
    angle: float = 0.0
    flipped: bool = False

    @property
    def image_path(self) -> str:
        return self.picture.name

    @property
    def background_dropped(self) -> bool:
        """As far as is known: a picture still being read may turn out to have
        no background to clear."""
        wanted = not self.picture.transparent if self.drop is None else self.drop
        return wanted and self.picture.has_background

    @property
    def visible(self) -> tuple[int, int, int, int]:
        return self.crop or (0, 0, *self.picture.size)

    def pixels(self, scale: float) -> tuple[Image.Image, Image.Image | None, tuple]:
        """An image good for `scale` pixels a point, its mask and the crop in it."""
        frame = self.visible
        image, mask, times = self.picture.at_scale(
            self.background_dropped, scale * self.box.width / (frame[2] - frame[0])
        )
        return image, mask, tuple(side / times for side in frame)

    def as_placement(self) -> Placement:
        """Slow: waits for the background and shrinks the picture for printing."""
        self.picture.clear()
        image, mask, crop = self.pixels(MAX_PIXELS_PER_POINT * 2)
        return Placement(
            self.page, self.image_path, *astuple(self.box),
            image=for_print(image, self.box.width, self.box.height, mask, crop),
            angle=self.angle, flipped=self.flipped,
        )

    def look(self) -> Image.Image:
        """The picture alone, as other programs get it. Slow as well."""
        self.picture.clear()
        window = geo.bounds(self.box, self.angle)
        frame = self.visible
        scale = min((frame[2] - frame[0]) / self.box.width,
                    COPY_SIDE / max(window.width, window.height))
        image, mask, crop = self.pixels(scale)
        return draw_picture(image, self.box, self.angle, self.flipped, scale, window,
                            mask, crop)

    def state(self) -> tuple:
        return (self.page, self.box, self.angle, self.flipped, self.crop,
                id(self.picture), self.background_dropped)


def _store(items: list[Item], folder: str) -> Path | None:
    """Leave the pictures for another process. A file that cannot be read is
    passed over: the window is about to take it off the page and say so."""
    placements = []
    for item in items:
        try:
            item.picture.load()
        except Exception:
            continue
        placements.append(item.as_placement())
    return overlay.store(placements, folder) if placements else None


def _call(method: Callable, known: weakref.ref) -> None:
    """Work on a picture unless nobody needs it any more."""
    picture = known()
    if picture is not None:
        method(picture)


@dataclass
class _Snapshot:
    """The document at one moment of its history."""

    items: list[Item]
    turns: dict[int, int]
    page: int
    selected: int | None

    def state(self) -> tuple:
        turned = tuple(sorted((p, t) for p, t in self.turns.items() if t % 4))
        return tuple(item.state() for item in self.items), turned

    def forget(self, picture: Picture) -> None:
        selected = None if self.selected is None else self.items[self.selected]
        self.items = [item for item in self.items if item.picture is not picture]
        self.selected = self.items.index(selected) if selected in self.items else None


@dataclass
class _Drag:
    kind: str  # a corner name, "body", "tilt", "pan" or "crop"
    start: tuple[float, float]  # page points, for "pan" canvas pixels
    box: Box | None = None
    angle: float = 0.0
    origin: tuple[float, float] = (0, 0)
    moved: bool = False


def _crop_first(method: Callable) -> Callable:
    """Anything else done to the document applies the crop in progress."""
    @wraps(method)
    def after_crop(self, *args, **kwargs):
        self.finish_crop()
        return method(self, *args, **kwargs)
    return after_crop


class PageEditor(ttk.Frame):
    """Shows one page at a time and lets the user place images on it."""

    def __init__(self, master: tk.Misc, on_change=None, on_unreadable=None,
                 on_no_background=None, on_drawn=None) -> None:
        """`on_unreadable(picture, error)`: a picture vanishes, its file is broken.
        `on_no_background()`: there is no even background to clear after all.
        `on_drawn()`: a page of the document is on the screen."""
        super().__init__(master)
        self.pdf_path: Path | None = None
        self.items: list[Item] = []
        self.turns: dict[int, int] = {}  # page -> clockwise quarters added by the user
        self.page = 0
        self.pages = 0
        self.page_pt = (0.0, 0.0)
        self.selected: Item | None = None
        self.copied: Item | None = None

        # Canvas pixels per point at life size, on a screen of any density.
        self.life_size = theme_for(self).scale * 96 / 72
        self.zoom = 1.0  # canvas pixels per point
        self.fitting = True  # the whole page, whatever the size of the window
        self.origin = (0, 0)  # canvas position of the page's top left corner
        self._centre: tuple[float, float] | None = None  # page point to keep in the middle

        self._drag: _Drag | None = None
        self._crop: Cropping | None = None  # while a picture is being cropped
        self._spent = False  # the last press ended the cropping and does no more
        self._guides: tuple[bool, bool] = (False, False)
        self._readout = ""
        self._pointer = (0.0, 0.0)  # what the readout follows
        self._undo: list[_Snapshot] = []
        self._redo: list[_Snapshot] = []
        self._saved = _Snapshot([], {}, 0, None)
        self._writing: jobs.SaveJob | None = None
        self._last_change: tuple[str, float] = ("", 0.0)

        self._page_photo: ImageTk.PhotoImage | None = None
        self._page_key: tuple | None = None
        self._page_image: Image.Image | None = None
        self._image_key: tuple | None = None
        self._page_look: tuple | None = None  # the last one drawn, whole or not
        self._page_seen: Image.Image | None = None  # the part on screen
        self._page_view: tuple[Image.Image, tuple] | None = None  # and where it lies
        # Drawn pictures by id of the item: what decides the look, the look and
        # whether it is a rough one.
        self._looks: dict[int, tuple[tuple, Image.Image, bool]] = {}
        self._smoothing: str | None = None
        self._layer: ImageTk.PhotoImage | None = None
        self._layer_key: tuple | None = None
        self.knob = theme_for(self).images["knob"]
        self._on_change = on_change or (lambda: None)
        self._on_unreadable = on_unreadable or (lambda _picture, _error: None)
        self._on_no_background = on_no_background or (lambda: None)
        self._on_drawn = on_drawn or (lambda: None)
        self._painting: str | None = None
        self.worker = Worker(self)

        self.canvas = tk.Canvas(self, background=DESK, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _e: self.redraw())

    # ---- document ----------------------------------------------------

    def open_pdf(self, path: str | Path) -> None:
        # Read it before letting go of the current document: a broken file must
        # not leave the window half switched over.
        pages = page_count(path)
        if not pages:
            raise ValueError("В этом PDF нет страниц")
        page_size(path, 0)

        self._leave_crop()
        self.pdf_path = Path(path)
        self.pages = pages
        self.items.clear()
        self.turns.clear()
        self._undo.clear()
        self._redo.clear()
        self._looks.clear()
        self._page_key = self._image_key = self._page_look = self._layer_key = None
        self._saved = self._snapshot()
        self.fitting = True
        self.show_page(0)

    @property
    def edited(self) -> bool:
        """Whether the document differs from the file it was opened from."""
        return self.state() != ((), ())

    @property
    def unsaved(self) -> bool:
        return self.edited and self.state() != self._saved.state()

    def state(self) -> tuple:
        """Differs whenever the document does."""
        return self._snapshot().state()

    def _size_of(self, page: int) -> tuple[float, float]:
        return page_size(self.pdf_path, page, self.turns.get(page, 0))

    def show_page(self, index: int) -> None:
        if not self.pdf_path or not self.pages:
            return
        index = max(0, min(index, self.pages - 1))
        if self.cropping:
            if index == self.page:
                return
            self.finish_crop()
        self.page = index
        self.page_pt = self._size_of(self.page)
        self.selected = None
        self._drag = None
        if not self.fitting:
            self._centre = (self.page_pt[0] / 2, 0)  # the next page is read from its top
        self.redraw()

    def step_page(self, delta: int) -> None:
        if 0 <= self.page + delta < self.pages or abs(delta) > 1:
            self.show_page(self.page + delta)

    @_crop_first
    def rotate(self, quarters: int, every_page: bool = False) -> None:
        """Turn the current page (or all of them) clockwise; negative is back.

        Pictures already on a page turn together with it, as if glued on.
        """
        if not self.pdf_path:
            return
        self._remember()
        pages = range(self.pages) if every_page else (self.page,)
        for item in self.items:
            if item.page in pages:
                item.box = geo.quarter_turned(
                    item.box, *self._size_of(item.page), quarters
                )
                item.angle = geo.neat_angle(item.angle + 90 * quarters)
        for page in pages:
            self.turns[page] = (self.turns.get(page, 0) + quarters) % 4
        self._show_keeping(self.selected)

    def _show_keeping(self, item: Item | None) -> None:
        self.show_page(self.page)
        if item is not None:
            self.selected = item
            self.redraw()

    # ---- history -----------------------------------------------------

    def _snapshot(self) -> _Snapshot:
        selected = self.items.index(self.selected) if self.selected in self.items else None
        return _Snapshot(
            [replace(item) for item in self.items], dict(self.turns), self.page, selected
        )

    def _remember(self, gesture: str = "") -> None:
        """Call before a change. Repeats of one `gesture` are undone together."""
        now = time.monotonic()
        previous, at = self._last_change
        self._last_change = (gesture, now)
        if gesture and gesture == previous and now - at < SAME_GESTURE:
            return
        self._undo.append(self._snapshot())
        del self._undo[:-HISTORY]
        self._redo.clear()
        self._lighten_history()

    def _lighten_history(self) -> None:
        """Forget the oldest steps when they hold too many deleted photos."""
        here = {id(item.picture) for item in self.items}
        held: dict[int, int] = {}
        for index in range(len(self._undo) - 1, -1, -1):
            held |= {id(item.picture): item.picture.weight
                     for item in self._undo[index].items if id(item.picture) not in here}
            if sum(held.values()) > HISTORY_WEIGHT and index < len(self._undo) - 1:
                del self._undo[:index + 1]
                return

    def _drop_repeats(self) -> None:
        """Steps that turned out to change nothing are no steps."""
        for steps in (self._undo, self._redo):
            following = None if self._drag else self.state()
            kept = []
            for moment in reversed(steps):
                state = moment.state()
                if state != following:
                    kept.append(moment)
                following = state
            steps[:] = reversed(kept)
        self._last_change = ("", 0.0)

    @_crop_first
    def undo(self) -> None:
        self._step_history(self._undo, self._redo)

    @_crop_first
    def redo(self) -> None:
        self._step_history(self._redo, self._undo)

    def _step_history(self, source: list[_Snapshot], other: list[_Snapshot]) -> None:
        if not source or self._drag:
            return
        moment = source.pop()
        now = self._snapshot()
        if now.page != moment.page:  # the way back leads to the same change
            now.page, now.selected = moment.page, None
        other.append(now)
        self.items = moment.items
        self.turns = moment.turns
        self.page = moment.page
        self._last_change = ("", 0.0)
        self._show_keeping(
            None if moment.selected is None else self.items[moment.selected]
        )

    # ---- view --------------------------------------------------------

    def _fit_zoom(self) -> float:
        width_pt, height_pt = self.page_pt
        if not width_pt or not height_pt:
            return 1.0
        avail_w = max(self.canvas.winfo_width() - 2 * PAGE_MARGIN, 120)
        avail_h = max(self.canvas.winfo_height() - 2 * PAGE_MARGIN, 120)
        return min(avail_w / width_pt, avail_h / height_pt)

    @property
    def percent(self) -> int:
        return round(self.zoom / self.life_size * 100)

    @property
    def whole_page_visible(self) -> bool:
        return (self.page_pt[0] * self.zoom <= self.canvas.winfo_width()
                and self.page_pt[1] * self.zoom <= self.canvas.winfo_height())

    def fit_page(self) -> None:
        self.fitting = True
        self.redraw()

    def zoom_to(self, zoom: float, at: tuple[float, float] | None = None) -> None:
        """Set the scale, keeping the page point under `at` (canvas pixels) still."""
        if not self.pdf_path:
            return
        at = at or (self.canvas.winfo_width() / 2, self.canvas.winfo_height() / 2)
        point = self._to_points(*at)
        self.fitting = False
        self.zoom = min(max(zoom, MIN_ZOOM * self.life_size), MAX_ZOOM * self.life_size)
        self.origin = (at[0] - point[0] * self.zoom, at[1] - point[1] * self.zoom)
        self.redraw()

    def zoom_by(self, steps: float, at: tuple[float, float] | None = None) -> None:
        self.zoom_to(self.zoom * ZOOM_STEP ** steps, at)

    def scroll(self, dx: float, dy: float) -> None:
        """Move the page by canvas pixels."""
        self.origin = (self.origin[0] + dx, self.origin[1] + dy)
        self.redraw()

    def _settle_view(self) -> None:
        """Work out where the page lies: a side that fits is centred, a longer
        one never scrolls further than its edge."""
        if self.fitting:
            self.zoom = self._fit_zoom()
        origin = []
        for axis, canvas in enumerate((self.canvas.winfo_width(), self.canvas.winfo_height())):
            page = self.page_pt[axis] * self.zoom
            at = self.origin[axis]
            if self._centre:
                at = canvas / 2 - self._centre[axis] * self.zoom
            if page <= canvas - 2 * PAGE_MARGIN:
                at = (canvas - page) / 2
            else:
                at = min(max(at, canvas - PAGE_MARGIN - page), PAGE_MARGIN)
            origin.append(round(at))
        self.origin = tuple(origin)
        self._centre = None

    # ---- drawing -----------------------------------------------------

    def redraw(self) -> None:
        """Something changed. The drawing itself waits until every event already
        in the queue is handled, so a fast wheel or hand never runs ahead of it."""
        if self.pdf_path:
            self._settle_view()
        if self._painting is None:
            self._painting = self.after_idle(self._paint)
        self._on_change()

    @property
    def busy(self) -> bool:
        """Whether anything is still going to change by itself."""
        return self.worker.busy or self._smoothing is not None

    def destroy(self) -> None:
        for pending in (self._painting, self._smoothing):
            if pending is not None:
                self.after_cancel(pending)
        self.worker.stop()
        if self._writing is not None:
            self._writing.stop()
            self._writing = None
        super().destroy()

    def _paint(self) -> None:
        self._painting = None
        self.canvas.delete("all")
        if not self.pdf_path:
            return
        left, top = self.origin
        width, height = (round(side * self.zoom) for side in self.page_pt)
        self._draw_page(width, height)
        self._draw_pictures(width, height)
        self.canvas.create_rectangle(
            left - 1, top - 1, left + width, top + height, outline=PAGE_EDGE
        )
        self._draw_guides(width, height)
        if self._crop is not None:
            self._crop.draw(self.canvas, self._on_canvas, self.zoom)
        elif self.selected is not None:
            self._draw_frame(self.selected)
        if self._readout:
            self._draw_readout()
        if self._page_view is not None:
            self._on_drawn()

    def _visible(self) -> tuple[int, int, int, int]:
        """The canvas in pixels counted from the page's corner."""
        left, top = self.origin
        return (-left, -top, self.canvas.winfo_width() - left,
                self.canvas.winfo_height() - top)

    def _draw_page(self, width: int, height: int) -> None:
        x0, y0, x1, y1 = self._visible()
        view = max(x0, 0), max(y0, 0), min(x1, width), min(y1, height)
        self._page_view = None
        if view[0] >= view[2] or view[1] >= view[3]:
            return
        turns = self.turns.get(self.page, 0)
        look = (self.pdf_path, self.page, turns, self.zoom)
        if self._page_key != look + view:
            self._page_seen = self._page_part(look, view, width * height)
            # master= pins the image to this canvas's interpreter; without it Tk
            # attaches it to the default root and a second window loses it.
            self._page_photo = ImageTk.PhotoImage(self._page_seen, master=self.canvas)
            self._page_key = look + view
        self._page_view = self._page_seen, view
        self.canvas.create_image(
            self.origin[0] + view[0], self.origin[1] + view[1],
            image=self._page_photo, anchor="nw",
        )

    def _page_part(self, look: tuple, view: tuple, area: int) -> Image.Image:
        path, page, turns, zoom = look
        if self._image_key != look:
            first, self._page_look = self._page_look != look, look
            if area > (MAX_PAGE_AT_ONCE if first else MAX_WHOLE_PAGE):
                clip = Box(*(side / zoom for side in view))
                return page_image(path, page, zoom, turns, clip)
            self._page_image = page_image(path, page, zoom, turns)
            self._image_key = look
        return self._page_image.crop(view)

    def _shown(self) -> list[Item]:
        """The pictures of the page, the lowest first. The one being cropped is
        shown whole and above the others: all of it has to be seen."""
        shown = [item for item in self.items if item.page == self.page]
        if self._crop is not None:
            shown = [item for item in shown if item is not self._crop.item]
            shown.append(self._crop.whole)
        return shown

    def _draw_pictures(self, width: int, height: int) -> None:
        """All pictures of the page as one opaque image, the page under them and
        the veil over what hangs outside included.

        Tk could lay them one on another by itself, but it takes a transparent
        image apart into rectangles: the specks left of a photographed sheet of
        paper make it think for half a minute.
        """
        shown = self._shown()
        self._looks = {
            id(item): self._looks[id(item)] for item in shown if id(item) in self._looks
        }
        pieces = [piece for item in shown if (piece := self._piece(item)) is not None]
        if self._smoothing is not None:
            self.after_cancel(self._smoothing)
            self._smoothing = None
        if any(rough for _key, _look, rough in self._looks.values()):
            self._smoothing = self.after(SMOOTH_AFTER, self._smooth)
        if not pieces:
            self._layer = self._layer_key = None
            return
        spans = [span for _key, span, _look in pieces]
        region = (max(min(s[0] for s in spans), 0), max(min(s[1] for s in spans), 0),
                  min(max(s[2] for s in spans), self.canvas.winfo_width()),
                  min(max(s[3] for s in spans), self.canvas.winfo_height()))
        if region[0] >= region[2] or region[1] >= region[3]:
            return
        thirds = self._drag is not None and self._drag.kind == "crop" and self._drag.moved
        under = region, self.origin, self._page_key, [(key, span) for key, span, _ in pieces]
        key = under, self._crop and (self._crop.frame, thirds)
        if self._layer_key != key:
            def blended() -> Image.Image:
                return self._blended(pieces, region, width, height)

            def spot(point: tuple[float, float]) -> tuple[float, float]:
                x, y = self._on_canvas(point)
                return x - region[0], y - region[1]

            sheet = (blended() if self._crop is None
                     else self._crop.shade(under, blended, spot, thirds))
            self._layer = ImageTk.PhotoImage(sheet, master=self.canvas)
            self._layer_key = key
        self.canvas.create_image(*region[:2], image=self._layer, anchor="nw")

    def _piece(self, item: Item) -> tuple | None:
        """What decides how a picture looks, where on the canvas it goes, and its
        look: pixels, or the corners while there are none."""
        zoom = self.zoom
        if item.picture.image is None:
            corners = geo.corners(item.box, item.angle)
            spots = [self._on_canvas(corners[name]) for name in ("nw", "ne", "se", "sw")]
            return spots, self._span(geo.bounds(item.box, item.angle)), None
        # The picture itself is part of the key: its number alone would be given
        # to another one after it is gone.
        cleared = item.background_dropped and item.picture.mask is not None
        key = (item.picture, cleared, item.crop, item.box.width, item.box.height,
               item.angle, item.flipped, zoom)
        window = self._window(item)
        if window is None:
            return None
        if window != geo.bounds(item.box, item.angle):
            key += (window.x0 - item.box.x0, window.y0 - item.box.y0,
                    window.x1 - item.box.x0, window.y1 - item.box.y0)
        known = self._looks.get(id(item))
        if known is None or known[0] != key:
            rough = window.width * window.height * zoom ** 2 > MAX_AT_ONCE
            image, mask, crop = item.pixels(zoom / 2 if rough else zoom)
            known = key, draw_picture(image, item.box, item.angle, item.flipped, zoom,
                                      window, mask, crop, rough), rough
            self._looks[id(item)] = known
        _key, look, rough = known
        # Halves go one way: round() would send neighbouring ones apart.
        x, y = (math.floor(at + 0.5 + 1e-6)
                for at in self._on_canvas((window.x0, window.y0)))
        return (*key, rough), (x, y, x + look.width, y + look.height), look

    def _smooth(self) -> None:
        """Draw properly what was drawn in a hurry, away from the main loop."""
        self._smoothing = None
        for item in self._shown():
            key, _look, rough = self._looks.get(id(item), (None, None, False))
            if not rough:
                continue

            def ready(look: Image.Image, item=item, key=key) -> None:
                known = self._looks.get(id(item))
                if known is not None and known[0] == key:
                    self._looks[id(item)] = key, look, False
                    self.redraw()

            image, mask, crop = item.pixels(self.zoom)
            self.worker.run(draw_picture, image, item.box, item.angle, item.flipped,
                            self.zoom, self._window(item), mask, crop,
                            done=ready, lane=SCREEN)

    def _window(self, item: Item) -> Box | None:
        """The part of the page a picture is drawn in: all it takes, or what is on
        screen of it if that is too much."""
        window = geo.bounds(item.box, item.angle)
        if self._crop is not None and item is self._crop.whole:
            window = self._crop.window(self.zoom)
        if window.width * window.height * self.zoom ** 2 <= MAX_WHOLE_PICTURE:
            return window
        x0, y0, x1, y1 = (side / self.zoom for side in self._visible())
        window = Box(max(window.x0, x0), max(window.y0, y0),
                     min(window.x1, x1), min(window.y1, y1))
        return window if window.x0 < window.x1 and window.y0 < window.y1 else None

    def _span(self, window: Box) -> tuple[int, int, int, int]:
        (x0, y0), (x1, y1) = (self._on_canvas(at) for at in (
            (window.x0, window.y0), (window.x1, window.y1)))
        return math.floor(x0), math.floor(y0), math.ceil(x1), math.ceil(y1)

    def _blended(self, pieces: list, region: tuple, width: int, height: int) -> Image.Image:
        """The part of the canvas inside `region` with the pictures on it."""
        x0, y0, x1, y1 = region
        left, top = self.origin[0] - x0, self.origin[1] - y0
        size = wide, tall = x1 - x0, y1 - y0
        sheet = Image.new("RGB", size, DESK)
        if self._page_view is not None:
            page, view = self._page_view
            sheet.paste(page, (left + view[0], top + view[1]))
        for spots, span, look in pieces:
            if look is None:
                ImageDraw.Draw(sheet).polygon(
                    [(x - x0, y - y0) for x, y in spots], fill=WAITING_COLOUR
                )
            else:
                sheet.paste(look, (span[0] - x0, span[1] - y0), look)
        # Pale out what hangs over the edges of the page.
        right, bottom = left + width, top + height
        upper, lower = min(max(top, 0), tall), min(max(bottom, 0), tall)
        for strip in ((0, 0, wide, upper), (0, lower, wide, tall),
                      (0, upper, min(max(left, 0), wide), lower),
                      (min(max(right, 0), wide), upper, wide, lower)):
            if strip[0] < strip[2] and strip[1] < strip[3]:
                part = sheet.crop(strip)
                desk = Image.new("RGB", part.size, DESK)
                sheet.paste(Image.blend(part, desk, OUTSIDE_VEIL), strip[:2])
        return sheet

    def _on_canvas(self, point: tuple[float, float]) -> tuple[float, float]:
        return (self.origin[0] + point[0] * self.zoom, self.origin[1] + point[1] * self.zoom)

    def handles(self, item: Item) -> dict[str, tuple[float, float]]:
        """Canvas positions of the corners and of the knob that tilts."""
        spots = {name: self._on_canvas(point)
                 for name, point in geo.corners(item.box, item.angle).items()}
        reach = item.box.height / 2 + KNOB_DISTANCE / self.zoom
        middle = geo.centre(item.box)
        above = geo.turned_point(middle[0], middle[1] - reach, middle, item.angle)
        below = geo.turned_point(middle[0], middle[1] + reach, middle, item.angle)
        spots["tilt"] = self._on_canvas(above)
        x, y = spots["tilt"]
        dragging = self._drag is not None and self._drag.kind.startswith("tilt")
        if not (8 <= x <= self.canvas.winfo_width() - 8
                and 8 <= y <= self.canvas.winfo_height() - 8) and not dragging:
            spots["tilt"] = self._on_canvas(below)
        return spots

    def _draw_frame(self, item: Item) -> None:
        spots = self.handles(item)
        middle = self._on_canvas(geo.centre(item.box))
        outline = [spots[name] for name in ("nw", "ne", "se", "sw")]
        knob = spots["tilt"]
        # The line to the knob starts at the edge, not in the middle of the picture.
        reach = item.box.height / 2 * self.zoom
        share = reach / (reach + KNOB_DISTANCE)
        edge = tuple(m + (k - m) * share for m, k in zip(middle, knob))
        self.canvas.create_line(*edge, *knob, fill=ACCENT, width=2)
        self.canvas.create_polygon(
            *(c for spot in outline for c in spot), outline=ACCENT, fill="", width=2
        )
        half = geo.HANDLE_SIZE / 2
        for x, y in outline:
            self.canvas.create_rectangle(
                x - half, y - half, x + half, y + half,
                fill=HANDLE_COLOUR, outline=ACCENT, width=2,
            )
        self.canvas.create_image(*knob, image=self.knob)

    def _draw_readout(self) -> None:
        """A note beside the pointer, always within the window."""
        x, y = self._pointer
        text = self.canvas.create_text(
            x + 26, y + 26, text=self._readout, fill="#ffffff", font="TkDefaultFont",
            anchor="nw",
        )
        x0, y0, x1, y1 = self.canvas.bbox(text)
        self.canvas.move(text, min(self.canvas.winfo_width() - 12 - x1, 0),
                         min(self.canvas.winfo_height() - 8 - y1, 0))
        x0, y0, x1, y1 = self.canvas.bbox(text)
        self.canvas.create_rectangle(
            x0 - 8, y0 - 3, x1 + 8, y1 + 3, fill="#1f2933", outline=""
        )
        self.canvas.tag_raise(text)

    def _draw_guides(self, width: int, height: int) -> None:
        left, top = self.origin
        across, down = self._guides
        if across:
            x = left + width / 2
            self.canvas.create_line(x, top, x, top + height, fill=GUIDE_COLOUR)
        if down:
            y = top + height / 2
            self.canvas.create_line(left, y, left + width, y, fill=GUIDE_COLOUR)

    # ---- placing images ----------------------------------------------

    @_crop_first
    def add_image(
        self,
        source: str | Path | Image.Image | Picture,
        drop_background: bool = True,
        centre: tuple[float, float] | None = None,
    ) -> Item:
        """Put an image onto the current page, at most half its size.

        It lands in the middle of what is visible, or around `centre`. Its place
        is there at once, the pixels follow. A flat single-colour background is
        cleared by default, so a signature cut out in a graphics editor does not
        cover the text under it.
        """
        if not self.pdf_path:
            raise RuntimeError("Сначала откройте PDF")
        picture = source if isinstance(source, Picture) else Picture(source)
        width, height = picture.size
        box = geo.fitted(width * PT_PER_PIXEL, height * PT_PER_PIXEL, *self.page_pt)
        box = geo.around(*(centre or self._middle_of_view()), box.width, box.height)
        redo = list(self._redo)
        self._remember()
        item = self._take_in(Item(
            page=self.page, picture=picture, box=self._reachable(box, 0),
            drop=None if drop_background else False,
        ))
        self._fetch(picture, self._undo[-1], redo)
        return item

    def _fetch(self, picture: Picture, before: _Snapshot, redo: list[_Snapshot]) -> None:
        """Read a picture that is on the page already. `before` and `redo` are the
        history without it, in case there turns out to be nothing to read."""
        known, size = weakref.ref(picture), picture.size
        # The results hold on to nothing: if the picture is gone, so are they.
        def loaded(_result) -> None:
            if (picture := known()) is None:
                return
            if picture.size != size:
                self._reshape(picture, size)
            self.redraw()
            self.worker.run(_call, Picture.clear, known, done=cleared)

        def cleared(_result) -> None:
            if (picture := known()) is None:
                return
            if not picture.has_background:
                self._drop_repeats()
            self.redraw()
            if not picture.has_background and any(
                item.drop and item.picture is picture for item in self.items
            ):
                self._on_no_background()

        def failed(error: Exception) -> None:
            if (picture := known()) is not None and self._forget(picture, before, redo):
                self._on_unreadable(picture, error)

        self.worker.run(_call, Picture.load, known, done=loaded, failed=failed)

    def _reshape(self, picture: Picture, size: tuple[int, int]) -> None:
        """The header gave another shape than the pixels have: a file that says
        only at its very end which way up it is."""
        if self._crop is not None and self._crop.item.picture is picture:
            self._leave_crop()  # begun a moment ago, with the wrong shape
        across = picture.size[0] / size[0]
        down = picture.size[1] / size[1]
        moments = (*self._undo, *self._redo, self._saved)
        for item in {id(i): i for i in (
            *self.items, *(i for m in moments for i in m.items),
            *([self.copied] if self.copied else []),
        ) if i.picture is picture}.values():
            item.box = geo.around(*geo.centre(item.box), item.box.width * across,
                                  item.box.height * down)
            item.crop = None

    def _forget(self, picture: Picture, before: _Snapshot, redo: list[_Snapshot]) -> bool:
        """Take out a picture that cannot be read as if it had never been added.
        Says whether it was still in the document."""
        in_sight = any(item.picture is picture for item in self.items)
        moments = (*self._undo, *self._redo)
        if self.selected is not None and self.selected.picture is picture:
            self._leave_crop()
            self._drag = self.selected = None
            self._readout, self._guides = "", (False, False)
        nothing_since = bool(self._undo) and self._undo[-1] is before
        for moment in (*moments, self._saved):
            moment.forget(picture)
        self.items = [item for item in self.items if item.picture is not picture]
        if self.copied is not None and self.copied.picture is picture:
            self.copied = None
        self._drop_repeats()
        if nothing_since:
            self._redo = redo
        self.redraw()
        return in_sight

    def _take_in(self, item: Item) -> Item:
        self._drag = None  # it was of the picture selected before
        self._end_of_gesture()
        self.items.append(item)
        self.selected = item
        self.redraw()
        return item

    def _middle_of_view(self) -> tuple[float, float]:
        x0, y0, x1, y1 = self._visible()
        width, height = self.page_pt
        return ((max(x0 / self.zoom, 0) + min(x1 / self.zoom, width)) / 2,
                (max(y0 / self.zoom, 0) + min(y1 / self.zoom, height)) / 2)

    def _reachable(self, box: Box, angle: float) -> Box:
        return geo.keep_reachable(box, angle, *self.page_pt, REACHABLE / self.zoom)

    @_crop_first
    def set_background_dropped(self, item: Item, drop: bool) -> bool:
        """Turn background removal on or off for an image already on the page."""
        if drop == item.background_dropped:
            return drop
        if drop and not item.picture.has_background:
            return False
        self._remember()
        item.drop = drop
        self.redraw()
        return drop

    # ---- changing the selected image -----------------------------------

    def _change(self, gesture: str = "", **values) -> None:
        """Set attributes of the selected picture as one step of the history."""
        item = self.selected
        if item is None or all(getattr(item, k) == v for k, v in values.items()):
            return
        self._remember(gesture)
        for name, value in values.items():
            setattr(item, name, value)
        self.redraw()

    @_crop_first
    def turn_selected(self, quarters: int) -> None:
        if self.selected:
            self._change(angle=geo.neat_angle(self.selected.angle + 90 * quarters))

    @_crop_first
    def mirror_selected(self, vertically: bool = False) -> None:
        if self.selected:
            self._change(angle=geo.mirrored(self.selected.angle, vertically),
                         flipped=not self.selected.flipped)

    @_crop_first
    def tilt_selected(self, angle: float) -> None:
        self._change(angle=geo.neat_angle(angle))

    @_crop_first
    def preview_angle(self, angle: float) -> None:
        """Show an angle still being typed, without a trace in the history."""
        if self.selected:
            self.selected.angle = geo.neat_angle(angle)
            self.redraw()

    @_crop_first
    def resize_selected(self, factor: float) -> None:
        if self.selected:
            box = geo.grown(self.selected.box, factor)
            longest = max(self.page_pt) * 4  # beyond that it is a slip of the wheel
            if factor < 1 or max(box.width, box.height) <= longest:
                self._change("resize", box=self._reachable(box, self.selected.angle))

    @_crop_first
    def nudge_selected(self, dx: float, dy: float) -> None:
        if self.selected:
            box = self.selected.box.moved(dx, dy)
            self._change("nudge", box=self._reachable(box, self.selected.angle))

    @_crop_first
    def centre_selected(self) -> None:
        if self.selected:
            box = self.selected.box
            width, height = self.page_pt
            self._change(box=geo.around(width / 2, height / 2, box.width, box.height))

    @_crop_first
    def fit_selected(self) -> None:
        """As large as the page allows, in the middle of it."""
        if self.selected:
            outer = geo.bounds(self.selected.box, self.selected.angle)
            width, height = self.page_pt
            factor = min(width / outer.width, height / outer.height)
            box = self.selected.box
            self._change(box=geo.around(
                width / 2, height / 2, box.width * factor, box.height * factor
            ))

    @_crop_first
    def crop_selected(self, crop: tuple[int, int, int, int] | None) -> None:
        """Leave only a part of the picture, given in its own pixels; None brings
        all of it back. What remains does not move on the page, unless all of it
        is beyond the edge, where it could not be reached any more."""
        item = self.selected
        if item is None:
            return
        width, height = item.picture.size
        whole = 0, 0, width, height
        if crop is not None:
            left = min(max(round(crop[0]), 0), width - 1)
            top = min(max(round(crop[1]), 0), height - 1)
            crop = (left, top, min(max(round(crop[2]), left + 1), width),
                    min(max(round(crop[3]), top + 1), height))
        if crop == whole:
            crop = None
        if crop == item.crop:
            return
        self._change(crop=crop, box=self._reachable(box_of(item, crop or whole), item.angle))

    # ---- cropping by hand ----------------------------------------------

    @property
    def dragging(self) -> bool:
        return self._drag is not None

    @property
    def cropping(self) -> bool:
        return self._crop is not None

    @property
    def can_crop(self) -> bool:
        return (self._crop is None and self.selected is not None
                and self.selected.picture.image is not None)

    def start_crop(self) -> bool:
        """Show all of the selected picture with a frame around what is left of it.
        The document changes only at `finish_crop`."""
        if not self.can_crop:
            return False
        self._drag = None
        self._readout, self._guides = "", (False, False)
        self._crop = Cropping(self.selected, theme_for(self).px)
        self.redraw()
        return True

    def _leave_crop(self) -> None:
        self._crop = None
        self._drop_crop_drag()

    def _drop_crop_drag(self) -> None:
        if self._drag is not None and self._drag.kind == "crop":
            self._drag, self._readout = None, ""

    def finish_crop(self) -> None:
        """Keep what is in the frame, as one step of the history."""
        if self._crop is None:
            return
        crop = self._crop.crop
        self._leave_crop()
        self.crop_selected(crop)
        self.redraw()

    def cancel_crop(self) -> None:
        if self._crop is not None:
            self._leave_crop()
            self.redraw()

    def reset_crop(self) -> None:
        """The frame around all of the picture."""
        if self._crop is not None:
            self._drop_crop_drag()
            self._crop.reset()
            self.redraw()

    def undo_crop(self) -> None:
        """Take back the last movement of the frame, or leave if there was none."""
        if self._crop is None:
            return
        self._drop_crop_drag()
        if self._crop.undo():
            self.redraw()
        else:
            self.cancel_crop()

    def nudge_crop(self, dx: float, dy: float) -> None:
        """Carry the frame by points of the page."""
        if self._crop is not None and self._drag is None:
            self._crop.nudge(dx, dy)
            self.redraw()

    def _press_in_crop(self, x: float, y: float) -> None:
        point = self._to_points(x, y)
        part = self._crop.part(point, self.zoom)
        self._drag = None
        if part is None:
            self._spent = True
            self.finish_crop()
        elif part:
            self._crop.grab(part, point)
            self._drag = _Drag("crop", point)

    @_crop_first
    def delete_selected(self) -> None:
        if self.selected in self.items:
            self._remember()
            self.items.remove(self.selected)
            self.selected = None
            self.redraw()

    def select(self, item: Item | None) -> None:
        if item is not self.selected:
            self.finish_crop()
        self.selected = item
        self.redraw()

    # ---- copies ------------------------------------------------------

    @_crop_first
    def copy_selected(self) -> Item | None:
        """Remember the picture. Returns the copy, whose `look()` is what other
        programs get."""
        if self.selected is None:
            return None
        self.copied = replace(self.selected)
        return self.copied

    @_crop_first
    def paste_copy(self, centre: tuple[float, float] | None = None) -> Item | None:
        """Put the copied picture on the current page, with its size and angle.

        On another page it lands in the same place, or in the middle if that page
        is too small to have such a place; otherwise next to its original.
        """
        copied = self.copied
        if copied is None or not self.pdf_path:
            return None
        box = copied.box
        if centre is not None:
            box = geo.around(*centre, box.width, box.height)
        else:
            x, y = geo.centre(box)
            if not (0 <= x <= self.page_pt[0] and 0 <= y <= self.page_pt[1]):
                box = geo.around(*self._middle_of_view(), box.width, box.height)
            taken = {item.box for item in self.items if item.page == self.page}
            while box in taken:
                box = box.moved(PASTE_SHIFT, PASTE_SHIFT)
        self._remember()
        return self._take_in(replace(
            copied, page=self.page, box=self._reachable(box, copied.angle)
        ))

    @_crop_first
    def duplicate_selected(self) -> Item | None:
        if self.selected is None:
            return None
        kept, self.copied = self.copied, self.selected
        try:
            return self.paste_copy()
        finally:
            self.copied = kept

    # ---- mouse -------------------------------------------------------

    def _to_points(self, x: float, y: float) -> tuple[float, float]:
        return (x - self.origin[0]) / self.zoom, (y - self.origin[1]) / self.zoom

    def point_from_screen(self, x_root: float, y_root: float) -> tuple[float, float] | None:
        """Convert a screen position (as a drop reports it) into page points."""
        if not self.pdf_path:
            return None
        return self._to_points(
            x_root - self.canvas.winfo_rootx(), y_root - self.canvas.winfo_rooty()
        )

    def grabbed(self, x: float, y: float) -> tuple[Item | None, str]:
        """The picture under the pointer and the part of it: a corner, the knob
        or the body. The selected one goes first, its handles lie on top."""
        if self.selected is not None:
            for name, spot in self.handles(self.selected).items():
                if max(abs(x - spot[0]), abs(y - spot[1])) <= geo.HANDLE_SIZE:
                    return self.selected, name
        point = self._to_points(x, y)
        for item in reversed(self.items):
            if item.page == self.page and geo.hit_test(
                item.box, *point, item.angle, reach=0
            ):
                return item, "body"
        return None, ""

    def on_press(self, x: float, y: float) -> None:
        if not self.pdf_path:
            return
        self._spent = False
        if self._crop is not None:
            self._press_in_crop(x, y)
            return
        item, part = self.grabbed(x, y)
        self.selected = item
        if item is None:
            self._drag = _Drag("pan", (x, y), origin=self.origin)
        else:
            self._drag = _Drag(part, self._to_points(x, y), item.box, item.angle)
        self.redraw()

    def on_middle_press(self, x: float, y: float) -> None:
        """Drag the page itself, even where a picture covers all of it."""
        if self.pdf_path and self._drag is None:
            self._drag = _Drag("pan", (x, y), origin=self.origin)

    def on_motion(self, x: float, y: float, shift: bool = False, alt: bool = False) -> None:
        """Follow the pointer. Shift makes the angle go in steps, Alt lets a
        picture pass the middle of the page without catching on it."""
        drag = self._drag
        if drag is None:
            return
        if drag.kind == "pan":
            self.origin = (drag.origin[0] + x - drag.start[0],
                           drag.origin[1] + y - drag.start[1])
            if not self.fitting:
                self.redraw()
            return
        if self.selected is None:
            return
        self._pointer = (x, y)
        if not drag.moved:
            # A click trembles; it must not shift the picture or fill the history.
            began = self._on_canvas(drag.start)
            if math.hypot(x - began[0], y - began[1]) < 3:
                return
            if drag.kind != "crop":
                self._remember()
            drag.moved = True

        item, point = self.selected, self._to_points(x, y)
        if drag.kind == "crop":
            self._crop.drag(point, self.zoom)
            self._readout = _millimetres(*self._crop.points)
        elif drag.kind == "body":
            self._move(item, drag, point, snap=not alt)
        elif drag.kind == "tilt":
            self._tilt(item, drag, point, shift)
        else:
            item.box = self._reachable(
                geo.resize(drag.box, drag.kind, *point, drag.angle), drag.angle
            )
            self._readout = _millimetres(item.box.width, item.box.height)
        self.redraw()

    def _move(self, item: Item, drag: _Drag, point, snap: bool) -> None:
        box = drag.box.moved(point[0] - drag.start[0], point[1] - drag.start[1])
        caught = []
        for at, side in zip(geo.centre(box), self.page_pt):
            caught.append(snap and abs(at - side / 2) * self.zoom <= SNAP)
        middle = [side / 2 if stuck else at
                  for at, side, stuck in zip(geo.centre(box), self.page_pt, caught)]
        self._guides = tuple(caught)
        item.box = self._reachable(geo.around(*middle, box.width, box.height), item.angle)
        outer, (width, height) = geo.bounds(item.box, item.angle), self.page_pt
        inside = (outer.x0 >= -1 and outer.y0 >= -1
                  and outer.x1 <= width + 1 and outer.y1 <= height + 1)
        self._readout = "" if inside else "За краем листа не сохранится"

    def _tilt(self, item: Item, drag: _Drag, point, steps: bool) -> None:
        middle = geo.centre(drag.box)

        def bearing(at) -> float:
            return math.degrees(math.atan2(at[1] - middle[1], at[0] - middle[0]))

        angle = drag.angle + bearing(point) - bearing(drag.start)
        if steps:
            angle = round(angle / TILT_STEP) * TILT_STEP
        elif abs(geo.neat_angle(angle * 4)) < 6:
            angle = round(angle / 90) * 90  # nearly straight means straight
        item.angle = geo.neat_angle(round(angle, 1))
        self._readout = f"{item.angle:g}°".replace(".", ",").replace("-", "−")

    def on_release(self, _x: float = 0, _y: float = 0) -> None:
        self._drag = None
        self._end_of_gesture()

    def _end_of_gesture(self) -> None:
        if self._readout or any(self._guides):
            self._readout, self._guides = "", (False, False)
            self.redraw()

    def escape(self) -> None:
        """Take back the drag in progress, or let go of the picture."""
        if self._crop is not None:
            self.cancel_crop()
            return
        drag, self._drag = self._drag, None
        if drag is not None and drag.moved and self.selected is not None:
            self.selected.box, self.selected.angle = drag.box, drag.angle
            self._undo.pop()
        else:
            self.selected = None
        self._readout, self._guides = "", (False, False)
        self.redraw()

    def bind_mouse(self) -> None:
        def held(event: tk.Event) -> dict[str, bool]:
            return {"shift": bool(event.state & SHIFT), "alt": alt_held(event)}

        self.canvas.bind("<Button-1>", lambda e: self.on_press(e.x, e.y))
        self.canvas.bind("<B1-Motion>", lambda e: self.on_motion(e.x, e.y, **held(e)))
        self.canvas.bind("<ButtonRelease-1>", lambda e: self.on_release(e.x, e.y))
        self.canvas.bind("<Button-2>", lambda e: self.on_middle_press(e.x, e.y))
        self.canvas.bind("<B2-Motion>", lambda e: self.on_motion(e.x, e.y))
        self.canvas.bind("<ButtonRelease-2>", lambda e: self.on_release(e.x, e.y))
        self.canvas.bind("<Double-Button-1>", self._double_click)
        self.canvas.bind("<Motion>", self._update_cursor)

    def _double_click(self, event: tk.Event) -> None:
        if self._crop is not None:
            # A quick second press: Tk sends it instead of an ordinary one.
            self.on_press(event.x, event.y)
            return
        item, part = self.grabbed(event.x, event.y)
        if self._spent or item is None or item is not self.selected:
            return
        if part == "tilt":
            self.tilt_selected(0)
        elif part == "body":
            self.start_crop()

    def _update_cursor(self, event: tk.Event) -> None:
        if self._crop is not None:
            item = self._crop.whole
            part = self._crop.part(self._to_points(event.x, event.y), self.zoom) or ""
        else:
            item, part = self.grabbed(event.x, event.y)
        cursor = {"": "", "body": "fleur", "tilt": "exchange"}.get(part)
        if cursor is None:
            # The way a handle moves turns together with the picture.
            along = {"nw": 45, "se": 45, "ne": 135, "sw": 135, "n": 90, "s": 90}.get(part, 0)
            along += item.angle
            cursor = ("sb_h_double_arrow", "size_nw_se", "sb_v_double_arrow",
                      "size_ne_sw")[round(along / 45) % 4]
        self.canvas.configure(cursor=cursor)

    # ---- output ------------------------------------------------------

    @_crop_first
    def store_pictures(self, folder: str, done: Callable, failed: Callable) -> None:
        """Leave the pictures as they are now in `folder` for another process, then
        `done(listing)`; the listing is None if there are no pictures."""
        self.worker.run(_store, self._snapshot().items, folder, done=done, failed=failed)

    @_crop_first
    def save_as(self, out_path: str | Path, done: Callable[[], None] | None = None,
                failed: Callable[[Exception], None] | None = None) -> None:
        """Write the document as it is now, in a process of its own; `done` or
        `failed` is called when that is over. What is changed meanwhile is not
        in the file and stays unsaved."""
        if not self.pdf_path:
            raise RuntimeError("Сначала откройте PDF")
        source, moment = self.pdf_path, self._snapshot()
        folder = self.worker.new_folder()

        def write(pictures: Path | None) -> None:
            try:
                self._writing = jobs.SaveJob(folder, source, out_path, moment.turns, pictures)
            except Exception as error:
                stop(error)
                return
            self.after(FOLLOW_EVERY, follow)

        def follow() -> None:
            if self._writing is None:
                return
            update = self._writing.poll()
            if not update.finished:
                self.after(FOLLOW_EVERY, follow)
                return
            stop(None if update.ok else RuntimeError(update.error))

        def stop(error: Exception | None) -> None:
            self._writing = None
            shutil.rmtree(folder, ignore_errors=True)
            if error is None:
                if self.pdf_path is source:
                    moment.items = [i for i in moment.items if not i.picture.broken]
                    self._saved = moment
                (done or (lambda: None))()
            elif failed is not None:
                failed(error)

        self.store_pictures(folder, write, stop)


def _millimetres(width: float, height: float) -> str:
    return f"{width * 25.4 / 72:.0f} × {height * 25.4 / 72:.0f} мм"


# ---- keys held during a mouse event ----------------------------------------

SHIFT, CONTROL = 0x1, 0x4


def alt_held(event: tk.Event) -> bool:
    windows = event.widget.tk.call("tk", "windowingsystem") == "win32"
    return bool(event.state & (0x20000 if windows else 0x8))
