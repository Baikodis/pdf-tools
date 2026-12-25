"""Pictures on the system clipboard: screenshots, browser images, copied files.

Tk only knows text there. Reading goes through Pillow; writing, which lets a
picture be pasted into Word or a chat as well, talks to Windows directly.
A large picture takes a while both ways, so `pictures`, `encoded` and `put` are
called from the worker thread.
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

from PIL import BmpImagePlugin, Image, ImageGrab

CF_DIB = 8
CF_HDROP = 15
GMEM_MOVEABLE = 2


def sequence() -> int | None:
    """Changes whenever any program puts something on the clipboard."""
    if sys.platform != "win32":
        return None
    import ctypes

    return ctypes.windll.user32.GetClipboardSequenceNumber()


def may_hold_picture() -> bool:
    """A cheap look at the formats, without fetching anything."""
    if sys.platform != "win32":
        return True
    import ctypes

    user32 = ctypes.windll.user32
    return any(user32.IsClipboardFormatAvailable(kind) for kind in _kinds(user32))


def _kinds(user32) -> tuple[int, ...]:
    return CF_DIB, CF_HDROP, user32.RegisterClipboardFormatW("PNG")


def _bitmap() -> bytes | None:
    """The bitmap on the clipboard, if that is what is offered first.

    Pillow could fetch it too, but with the interpreter locked: our window would
    stand still while the other program draws a large picture, as some do only
    when asked. ctypes lets go of it. Other formats are only called in here, so
    that Pillow gets them at once.
    """
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    user32.GetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalSize.restype = ctypes.c_size_t
    for function in (kernel32.GlobalLock, kernel32.GlobalUnlock, kernel32.GlobalSize):
        function.argtypes = [wintypes.HGLOBAL]
    if not user32.OpenClipboard(None):
        return None
    try:
        kind, kinds = user32.EnumClipboardFormats(0), _kinds(user32)
        while kind and kind not in kinds:
            kind = user32.EnumClipboardFormats(kind)
        handle = user32.GetClipboardData(kind) if kind else None
        if kind != CF_DIB or not handle:
            return None
        try:
            return ctypes.string_at(kernel32.GlobalLock(handle), kernel32.GlobalSize(handle))
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def pictures() -> list[Image.Image | Path]:
    """What can be pasted: one picture, or the files copied in Explorer."""
    try:
        bitmap = _bitmap()
        if bitmap is not None:
            return [BmpImagePlugin.DibImageFile(io.BytesIO(bitmap))]
        content = ImageGrab.grabclipboard()
    except Exception:  # held by another program, or a format Pillow cannot read
        return []
    if isinstance(content, Image.Image):
        return [content]
    return [Path(name) for name in content or []]


def encoded(image: Image.Image) -> tuple[bytes, bytes]:
    """The picture as other programs take it: PNG and a bitmap."""
    png, bitmap = io.BytesIO(), io.BytesIO()
    image.save(png, format="PNG", compress_level=1)
    flat = Image.new("RGB", image.size, "white")  # a bitmap knows no transparency
    flat.paste(image, mask=image.getchannel("A") if image.mode == "RGBA" else None)
    flat.save(bitmap, format="BMP")
    return png.getvalue(), bitmap.getvalue()[14:]  # without the file header


def put(data: tuple[bytes, bytes], since: int | None) -> int | None:
    """Offer a picture to other programs, unless one of them has put something
    there after `since`. Returns the new state of the clipboard, None if nothing
    was put: not being able to is no tragedy."""
    if sys.platform != "win32":
        return None
    try:
        return _put(data, since)
    except OSError:
        return None


_ours: int | None = None  # state of the clipboard after the last picture put there


def _put(data: tuple[bytes, bytes], since: int | None) -> int | None:
    global _ours
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    # Handles are pointers: the default int would cut them in half on 64 bits.
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]

    if not user32.OpenClipboard(None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if user32.GetClipboardSequenceNumber() not in (since, _ours):
            return None
        user32.EmptyClipboard()
        for kind, content in zip((user32.RegisterClipboardFormatW("PNG"), CF_DIB), data):
            handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(content))
            ctypes.memmove(kernel32.GlobalLock(handle), content, len(content))
            kernel32.GlobalUnlock(handle)
            user32.SetClipboardData(kind, handle)
    finally:
        user32.CloseClipboard()
    _ours = user32.GetClipboardSequenceNumber()
    return _ours
