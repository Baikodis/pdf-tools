"""One picture in memory: its pixels, its background and smaller copies.

Shared by every copy of the picture on the pages and in the history. `load` and
`clear` are slow and meant for the worker thread; they only fill in attributes,
so the window can draw whatever is there already.
"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image

from . import images

SMALLEST_LEVEL = 256  # pixels; no point in halving further


class Picture:
    def __init__(self, source: str | Path | Image.Image) -> None:
        ready = isinstance(source, Image.Image)
        self._source = source if ready else str(source)
        self.name = "" if ready else self._source
        # Known at once, so that the picture takes its place before it is read.
        self.size = source.size if ready else images.shown_size(self._source)
        self.image: Image.Image | None = None
        self.transparent = False  # it came with transparency of its own
        # What stays without the background; None until looked for, or if there
        # is no even background to clear.
        self.mask: Image.Image | None = None
        self.searched = False
        self._error: Exception | None = None
        self._levels: dict[bool, list[Image.Image]] = {False: [], True: []}

    @property
    def has_background(self) -> bool:
        """Whether there is one to clear, as far as is known."""
        return self.mask is not None or not self.searched

    @property
    def broken(self) -> bool:
        return self._error is not None

    @property
    def weight(self) -> int:
        """Roughly, in bytes: Pillow spends four on a pixel, copies as much again."""
        return 0 if self.image is None else self.size[0] * self.size[1] * 8

    def load(self) -> None:
        """Read the pixels; a second call costs nothing."""
        if self._error is not None:
            raise self._error
        if self.image is not None:
            return
        try:
            image = images.load_normalised(self._source)
        except Exception as error:
            self._error = error.with_traceback(None)
            raise
        self.transparent = images.has_transparency(image)
        self._levels[False] = _halved(image)
        self.size = image.size
        self.image = image  # last: from here on the window draws it
        self._source = None

    def clear(self) -> None:
        """Find the background; a second call costs nothing."""
        self.load()
        if self.searched:
            return
        colour = images.border_colour(self.image)
        if colour is not None:
            cleared = images.drop_flat_background(self.image, colour)
            self._levels[True] = _halved(cleared)
            self.mask = cleared.getchannel("A")
        self.searched = True

    def at_scale(
        self, cleared: bool, scale: float
    ) -> tuple[Image.Image, Image.Image | None, int]:
        """Pixels enough for drawing at `scale`: an image, the mask that goes
        with it, if any, and how many times smaller than the original it is."""
        cleared = cleared and self.mask is not None
        levels = self._levels[cleared]
        level = min(int(math.log2(1 / scale)) if scale < 1 else 0, len(levels))
        if level:
            return levels[level - 1], None, 2 ** level
        return self.image, self.mask if cleared else None, 1


def _halved(image: Image.Image) -> list[Image.Image]:
    """Copies half, a quarter… the size. Working through all of a phone photo at
    every step of the mouse would be far too slow."""
    copies = []
    while max(image.size) > SMALLEST_LEVEL and min(image.size) > 1:
        image = image.reduce(2)
        copies.append(image)
    return copies
