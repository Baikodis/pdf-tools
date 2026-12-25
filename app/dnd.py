"""Dragging files in from Explorer.

Plain Tk cannot accept a file dropped from the desktop; tkdnd (via tkinterdnd2)
adds it. The module degrades quietly: if the extension is missing the program
still runs, just without drag and drop.

The payload needs care. Windows sends native paths, and Tcl treats a backslash
as an escape character, so `C:\\tmp\\a.pdf` comes back through `splitlist` as
`C:\\tmp\\x07.pdf` - the `\\a` became a BEL. Several readings are tried and the
one that names files that actually exist wins.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

BRACED = re.compile(r"\{([^{}]*)\}")


def make_root():
    """A Tk root that accepts dropped files when tkdnd is available."""
    try:
        from tkinterdnd2 import TkinterDnD

        return TkinterDnD.Tk(), True
    except Exception:
        import tkinter as tk

        return tk.Tk(), False


def _split_raw(data: str) -> list[str]:
    """Split the payload without letting Tcl touch the backslashes."""
    rest = BRACED.sub(" ", data)
    return [*BRACED.findall(data), *rest.split()]


def _split_tcl(widget, data: str) -> list[str]:
    try:
        return [str(part) for part in widget.tk.splitlist(data)]
    except Exception:
        return []


def choose_reading(readings: list[list[str]], exists: Callable[[Path], bool]) -> list[Path]:
    """Pick the reading that names real files; fall back to the first one.

    `exists` is a parameter so the Windows behaviour can be tested from Linux,
    where a backslash path is just a filename.
    """
    candidates = [[Path(p) for p in reading if p.strip()] for reading in readings]
    for paths in candidates:
        if paths and all(exists(p) for p in paths):
            return paths
    for paths in candidates:
        found = [p for p in paths if exists(p)]
        if found:
            return found
    return candidates[0] if candidates else []


def parse_drop(widget, data: str, exists: Callable[[Path], bool] | None = None) -> list[Path]:
    """Turn the platform's drop payload into paths.

    Readings are tried in order and the first one that points at existing files
    is used; when nothing exists (a path from another machine, a mangled name)
    the most plausible reading is returned so the caller can report it.
    """
    if not data or not data.strip():
        return []

    readings = [
        _split_raw(data),
        _split_tcl(widget, data),
        [data.strip().strip("{}")],  # one path with spaces and no braces
    ]
    return choose_reading(readings, exists or Path.exists)


def looks_like_pdf(path: Path) -> bool:
    if path.suffix.lower() == ".pdf":
        return True
    try:
        with path.open("rb") as handle:
            return handle.read(5) == b"%PDF-"
    except OSError:
        return False


def looks_like_image(path: Path) -> bool:
    """Ask Pillow instead of trusting the extension - .jfif, .heic and friends."""
    try:
        from PIL import Image

        with Image.open(path) as probe:
            probe.verify()
        return True
    except Exception:
        return False


def sort_dropped(paths: list[Path]) -> tuple[Path | None, list[Path]]:
    """Split a drop into the first PDF and the images that came with it."""
    pdf: Path | None = None
    images: list[Path] = []
    for path in paths:
        if not path.is_file():
            continue
        if pdf is None and looks_like_pdf(path):
            pdf = path
        elif looks_like_image(path):
            images.append(path)
    return pdf, images


def accept_files(widget, handler: Callable[..., None]) -> bool:
    """Let `widget` receive dropped files. Returns False when tkdnd is absent."""
    try:
        from tkinterdnd2 import DND_FILES

        widget.drop_target_register(DND_FILES)
        widget.dnd_bind(
            "<<Drop>>", lambda event: handler(parse_drop(widget, event.data), event)
        )
        return True
    except Exception:
        return False
