"""The pop-up menu and the hints, in the style of the window.

`tk.Menu` is the system menu of old programs on Windows: no icons, no room, no
round corners. This one is a frameless window with a canvas. The focus stays
where it was, so the title bar does not fade; keys and clicks are taken by a
bind tag put in front of the others on every widget while the menu is open.
"""
from __future__ import annotations

import sys
import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from tkinter import ttk

from .theme import (ACCENT, BAR, EDGE, ERROR, GLYPH, HOVER, ROW_KEY, ROW_OFF, ROW_PRESSED,
                    ROW_TEXT, RULE, theme_for)

WINDOWS = sys.platform == "win32"
LINE = object()  # a thin line between the rows
HINT_DELAY = 500  # ms
READY_DELAY = 300  # ms, not to hold up the start of the program

_TAG = "PdfToolsMenu"
_AFTER_TAG = "PdfToolsMenuClosed"


@dataclass
class Row:
    label: str
    command: Callable[[], None]
    key: str = ""
    icon: str = ""
    enabled: bool | Callable[[], bool] = True
    checked: Callable[[], bool] | None = None  # a tick in the column of icons

    def usable(self) -> bool:
        return bool(self.enabled() if callable(self.enabled) else self.enabled)


@dataclass
class Tools:
    """A strip of icons; the labels become hints."""
    rows: list[Row]


# ---- the screen ------------------------------------------------------


def work_area(widget: tk.Misc, x: int, y: int) -> tuple[int, int, int, int]:
    """The monitor under the point without its taskbar: left, top, right, bottom."""
    if WINDOWS:
        try:
            return _monitor(x, y)
        except (OSError, AttributeError):
            pass
    return 0, 0, widget.winfo_screenwidth(), widget.winfo_screenheight()


def placed(x: int, y: int, width: int, height: int, area, above: bool = False
           ) -> tuple[int, int]:
    """Top left corner of a menu opened at the point, turned over at an edge."""
    left, top, right, bottom = area
    if x + width > right:
        x -= width
    spots = (y - height, y) if above else (y, y - height)
    y = next((spot for spot in spots if spot >= top and spot + height <= bottom), spots[0])
    return (max(min(x, right - width), left), max(min(y, bottom - height), top))


if WINDOWS:
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32")
    _dwmapi = ctypes.WinDLL("dwmapi", winmode=0x800)  # from System32 only
    _long_ptr = ctypes.c_ssize_t

    class _MonitorInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    _user32.MonitorFromPoint.argtypes = wintypes.POINT, wintypes.DWORD
    _user32.MonitorFromPoint.restype = wintypes.HMONITOR
    _user32.GetMonitorInfoW.argtypes = wintypes.HMONITOR, ctypes.POINTER(_MonitorInfo)
    _user32.GetWindowLongPtrW.argtypes = wintypes.HWND, ctypes.c_int
    _user32.GetWindowLongPtrW.restype = _long_ptr
    _user32.SetWindowLongPtrW.argtypes = wintypes.HWND, ctypes.c_int, _long_ptr
    _user32.SetWindowLongPtrW.restype = _long_ptr
    _user32.GetAsyncKeyState.argtypes = ctypes.c_int,
    _user32.GetAsyncKeyState.restype = ctypes.c_short
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _dwmapi.DwmSetWindowAttribute.argtypes = (
        wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)

    def _monitor(x: int, y: int) -> tuple[int, int, int, int]:
        nearest = 2
        info = _MonitorInfo(cbSize=ctypes.sizeof(_MonitorInfo))
        monitor = _user32.MonitorFromPoint(wintypes.POINT(x, y), nearest)
        if not _user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            raise OSError("GetMonitorInfo")
        area = info.rcWork
        return area.left, area.top, area.right, area.bottom

    def _dwm(hwnd: int, attribute: int, value: int) -> None:
        """Whatever this Windows does not know it refuses, and that is fine."""
        number = ctypes.c_int(value)
        _dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(number), 4)

    def _pressed_now() -> bool:
        """A mouse button is down or went down since the last call."""
        return any([_user32.GetAsyncKeyState(button) for button in (1, 2, 4)])


class Floating(tk.Toplevel):
    """A frameless window over the others that never takes the focus."""

    ROUND, ROUND_SMALL = 2, 3  # Windows 11, 8 and 4 px

    def __init__(self, master: tk.Misc, corners: int) -> None:
        super().__init__(master, background=BAR)
        self.withdraw()
        self.overrideredirect(True)
        self._corners = corners
        self._frame = 0  # the handle Windows knows the window by
        self._cloak_timer: str | None = None
        self.canvas = tk.Canvas(self, background=BAR, highlightthickness=0,
                                borderwidth=0, cursor="arrow")
        self.canvas.pack(fill="both", expand=True)
        if WINDOWS:
            self.attributes("-topmost", True)
            self._dress()

    def _dress(self) -> None:
        # The real window appears with the first showing, so that one is off screen.
        self.geometry("1x1+-32000+-32000")
        self.deiconify()
        self.update_idletasks()
        self._frame = int(self.wm_frame(), 16)
        style, no_activate = -20, 0x08000000
        _user32.SetWindowLongPtrW(
            self._frame, style, _user32.GetWindowLongPtrW(self._frame, style) | no_activate)
        red, green, blue = (int(EDGE[i:i + 2], 16) for i in (1, 3, 5))
        _dwm(self._frame, 3, 1)  # no animation
        _dwm(self._frame, 33, self._corners)  # brings the shadow as well
        _dwm(self._frame, 34, red | green << 8 | blue << 16)  # the outline
        self.withdraw()
        self.canvas.bind("<Expose>", lambda _e: self.after_idle(self._uncloak))

    def show(self, x: int, y: int, width: int, height: int) -> None:
        self.geometry(f"{width}x{height}+{x}+{y}")
        if WINDOWS:  # hidden until painted: an empty white window would flash
            self._cloak(True)
            self._cloak_timer = self.after(100, self._uncloak)
        self.deiconify()
        self.lift()
        self.update_idletasks()

    def hide(self) -> None:
        self._uncloak()
        self.withdraw()

    def active(self) -> bool:
        """A click has activated it after all, whatever the style asks for."""
        if WINDOWS and _user32.GetForegroundWindow() == self._frame:
            return True
        return self.focus_displayof() in (self, self.canvas)

    def _cloak(self, on: bool) -> None:
        _dwm(self._frame, 13, int(on))

    def _uncloak(self) -> None:
        if self._cloak_timer is not None:
            self.after_cancel(self._cloak_timer)
            self._cloak_timer = None
            self._cloak(False)

    def outline(self, width: int, height: int) -> None:
        """The frame for Windows 10; on 11 it lies under the system's own one."""
        line = max(int(theme_for(self).scale), 1)
        for i in range(line):
            self.canvas.create_rectangle(i, i, width - 1 - i, height - 1 - i, outline=EDGE)


# ---- hints -----------------------------------------------------------


class Hint:
    """A line of text by a control the mouse rests on."""

    def __init__(self, master: tk.Misc) -> None:
        self.master = master
        self.window: Floating | None = None
        self.shown = False
        self._timer: str | None = None

    def later(self, text: str, spot: Callable[[], tuple[int, int, int]],
              above: bool = False) -> None:
        """`spot` tells the middle, the top and the bottom of the control."""
        self.hide()
        self._timer = self.master.after(HINT_DELAY, self._show, text, spot, above)

    def _show(self, text: str, spot, above: bool) -> None:
        self._timer = None
        theme = theme_for(self.master)
        px, font = theme.px, theme.small_font
        if self.window is None:
            self.window = Floating(self.master.winfo_toplevel(), Floating.ROUND_SMALL)
        canvas = self.window.canvas
        width = font.measure(text) + 2 * px(8)
        height = font.metrics("linespace") + 2 * px(6)
        canvas.delete("all")
        self.window.outline(width, height)
        canvas.create_text(px(8), px(6), text=text, font=font, fill=ROW_TEXT, anchor="nw")
        middle, top, bottom = spot()
        area = work_area(self.master, middle, top)
        up, down = top - height - px(6), bottom + px(6)
        fits = up >= area[1] if above else down + height > area[3]
        x = max(min(middle - width // 2, area[2] - width), area[0])
        self.window.show(x, up if fits else down, width, height)
        self.shown = True

    def hide(self) -> None:
        if self._timer is not None:
            self.master.after_cancel(self._timer)
            self._timer = None
        if self.shown:
            self.shown = False
            self.window.hide()


def hint(widget: tk.Misc, text: str) -> Hint:
    """Explain a button that has no words on it."""
    tip = Hint(widget)

    def spot():
        top = widget.winfo_rooty()
        return (widget.winfo_rootx() + widget.winfo_width() // 2, top,
                top + widget.winfo_height())

    widget.bind("<Enter>", lambda _e: tip.later(text, spot), add="+")
    for gone in ("<Leave>", "<ButtonPress>", "<Unmap>"):
        widget.bind(gone, lambda _e: tip.hide(), add="+")
    return tip


# ---- the menu --------------------------------------------------------


@dataclass
class _Cell:
    """One thing to choose: where it lies and how it looks."""
    row: Row
    usable: bool
    x: int
    y: int
    width: int
    height: int
    line: int  # number of the row it stands in
    tool: bool = False
    icon: int = 0  # item of the canvas

    def holds(self, x: int, y: int) -> bool:
        return (self.x <= x < self.x + self.width) and (self.y <= y < self.y + self.height)


class PopupMenu:
    def __init__(self, master: tk.Misc, rows, width: int = 272) -> None:
        self.master = master
        self.rows = list(rows)
        self.width = width
        self.shown = False
        self.window: Floating | None = None
        self._cells: list[_Cell] = []
        self._current: _Cell | None = None
        self._pressed = False  # a mouse button went down inside the menu
        self._seen: tuple[int, int] | None = None  # the pointer, to tell a real move
        self._tagged: list[tk.Misc] = []
        self._point: tuple[int, int] = (0, 0)
        self._dismissed: tuple[int, int] | None = None
        self._watcher: str | None = None
        self._focused: tk.Misc = master
        # The root keeps the call, should the window of the menu close earlier.
        master.nametowidget(".").after(READY_DELAY, self._prepare)

    def _prepare(self) -> None:
        """The first drawing is slow, so it is not left to the first opening."""
        if self.window is not None or not self.master.winfo_exists():
            return
        self.window = self._make_window()
        theme = theme_for(self.master)
        theme.font.metrics(), theme.small_font.metrics()
        for row in self.rows:
            for one in row.rows if isinstance(row, Tools) else [row]:
                if one is not LINE and one.icon:
                    theme.glyph(one.icon, size=20 if isinstance(row, Tools) else 16)

    # ---- opening and closing -----------------------------------------

    def popup(self, x_root: int, y_root: int, above: bool = False) -> None:
        """Open at the point; `above` puts the lower edge there."""
        x_root, y_root = int(x_root), int(y_root)
        closed_at, self._dismissed = self._dismissed, None
        if closed_at == (x_root, y_root):
            return  # the button that opened it was pressed again
        theme = theme_for(self.master)
        if theme.menu is not None:
            theme.menu.close()
        if self.window is None:
            self.window = self._make_window()
        self._point = x_root, y_root
        width, height = self._draw()
        self._seen = self.master.winfo_pointerxy()
        area = work_area(self.master, x_root, y_root)
        x, y = placed(x_root, y_root, width, height, area, above)
        theme.menu, self.shown = self, True
        self._listen()
        self.window.show(x, y, width, height)

    def close(self) -> None:
        if not self.shown:
            return
        self.shown = False
        theme_for(self.master).menu = None
        try:
            if self._watcher is not None:
                self.master.after_cancel(self._watcher)
                self._watcher = None
            self._hint.hide()
            if self.window.active():
                self._focused.focus_force()
            self.window.hide()
        except tk.TclError:
            pass  # closed together with the window it belongs to
        for widget in self._tagged:
            try:
                widget.bindtags([tag for tag in widget.bindtags() if tag != _TAG])
            except tk.TclError:
                pass
        self._tagged = []

    def invoke(self, label: str) -> None:
        """Choose a row by its label, as a click would."""
        for row in self.rows:
            for one in row.rows if isinstance(row, Tools) else [row]:
                if one is not LINE and one.label == label:
                    if one.usable():
                        self._run(one)
                    return
        raise ValueError(f"no such row: {label}")

    def box(self, label: str) -> tuple[int, int, int, int]:
        """Where the row is on the screen: left, top, right, bottom."""
        cell = next(cell for cell in self._cells if cell.row.label == label)
        x, y = self.window.winfo_rootx() + cell.x, self.window.winfo_rooty() + cell.y
        return x, y, x + cell.width, y + cell.height

    @property
    def current(self) -> str | None:
        """Label of the highlighted row."""
        return self._current.row.label if self._current else None

    def _run(self, row: Row) -> None:
        self.close()
        row.command()

    def _make_window(self) -> Floating:
        window = Floating(self.master.winfo_toplevel(), Floating.ROUND)
        self._hint = Hint(window)
        canvas = window.canvas
        for sequence in ("<Enter>", "<Motion>"):
            canvas.bind(sequence, self._moved)
        canvas.bind("<Leave>", lambda _e: self._pressed or self._select(None))
        for button in (1, 3):
            canvas.bind(f"<ButtonPress-{button}>", self._down)
            canvas.bind(f"<ButtonRelease-{button}>", self._up)
        # Not every Windows keeps a clicked window from taking the focus.
        window.bind("<KeyPress>", self._key)
        window.bind("<FocusOut>", lambda _e: window.after_idle(self._check_focus))
        return window

    # ---- drawing -----------------------------------------------------

    def _draw(self) -> tuple[int, int]:
        """Paint the rows as they are now; returns the size of the window."""
        theme = theme_for(self.master)
        px, font, small = theme.px, theme.font, theme.small_font
        canvas = self.window.canvas
        canvas.delete("all")
        self._cells, self._current, self._pressed = [], None, False
        rows = [row for row in self.rows if isinstance(row, Row)]
        width = max([px(self.width)] + [
            px(40) + font.measure(row.label) + px(16)
            + (px(24) + small.measure(row.key) if row.key else 0) for row in rows])
        edge = px(4)
        self._glow = canvas.create_image(0, 0, anchor="nw", state="hidden")

        y = edge
        for number, row in enumerate(self.rows):
            if row is LINE:
                y += px(4)
                line = max(int(theme.scale), 1)
                canvas.create_rectangle(edge, y, width - edge, y + line, fill=RULE, width=0)
                y += line + px(4)
            elif isinstance(row, Tools):
                self._draw_tools(row.rows, number, y, width)
                y += px(44) - edge if y == edge else px(44)
            else:
                self._draw_row(row, number, y, width)
                y += px(32)
        height = y + edge
        self.window.outline(width, height)
        return width, height

    def _draw_tools(self, rows: list[Row], number: int, y: int, width: int) -> None:
        theme = theme_for(self.master)
        px, canvas, edge = theme.px, self.window.canvas, theme.px(4)
        room = (width - 2 * edge) / len(rows)
        for i, row in enumerate(rows):
            left, right = edge + round(room * i), edge + round(room * (i + 1))
            cell = _Cell(row, row.usable(), left, y, right - left, px(36), number, tool=True)
            image = theme.glyph(row.icon, GLYPH if cell.usable else ROW_OFF, 20)
            cell.icon = canvas.create_image(
                left + (cell.width - image.width()) // 2,
                y + (cell.height - image.height()) // 2, image=image, anchor="nw")
            self._cells.append(cell)

    def _draw_row(self, row: Row, number: int, y: int, width: int) -> None:
        theme = theme_for(self.master)
        px, canvas, edge = theme.px, self.window.canvas, theme.px(4)
        cell = _Cell(row, row.usable(), edge, y, width - 2 * edge, px(32), number)
        ink = ROW_TEXT if cell.usable else ROW_OFF
        ticked = row.checked is not None and row.checked()
        if ticked or row.icon:
            colour = (ACCENT if ticked else GLYPH) if cell.usable else ROW_OFF
            image = theme.glyph("check" if ticked else row.icon, colour)
            cell.icon = canvas.create_image(
                px(12), y + (cell.height - image.height()) // 2, image=image, anchor="nw")
        # Both fonts stand on one line, though their heights differ.
        base = theme.font.metrics()
        baseline = y + (cell.height - base["linespace"]) // 2 + base["ascent"]
        canvas.create_text(px(40), baseline - base["ascent"], text=row.label,
                           font=theme.font, fill=ink, anchor="nw")
        if row.key:
            canvas.create_text(
                width - px(16), baseline - theme.small_font.metrics("ascent"), text=row.key,
                font=theme.small_font, fill=ROW_KEY if cell.usable else ROW_OFF, anchor="ne")
        self._cells.append(cell)

    def _select(self, cell: _Cell | None) -> None:
        if cell is not None and not cell.usable:
            cell = None
        before, self._current = self._current, cell
        if before is not cell:
            self._hint.hide()
            self._redden(before, False)
            self._redden(cell, True)
            if cell is not None and cell.tool:
                self._hint.later(cell.row.label, lambda: self._spot(cell), above=True)
        canvas = self.window.canvas
        if cell is None:
            canvas.itemconfigure(self._glow, state="hidden")
            return
        look = theme_for(self.master).pill(
            cell.width, cell.height, ROW_PRESSED if self._pressed else HOVER)
        canvas.coords(self._glow, cell.x, cell.y)
        canvas.itemconfigure(self._glow, image=look, state="normal")

    def _redden(self, cell: _Cell | None, on: bool) -> None:
        if cell is not None and cell.row.icon == "delete":
            look = theme_for(self.master).glyph("delete", ERROR if on else GLYPH)
            self.window.canvas.itemconfigure(cell.icon, image=look)

    def _spot(self, cell: _Cell) -> tuple[int, int, int]:
        """For the hint: over the menu, so that it hides none of the rows."""
        top = self.window.winfo_rooty()
        return (self.window.winfo_rootx() + cell.x + cell.width // 2, top,
                top + cell.y + cell.height)

    # ---- the mouse ---------------------------------------------------

    def _at(self, event: tk.Event) -> _Cell | None:
        return next((cell for cell in self._cells if cell.holds(event.x, event.y)), None)

    def _moved(self, event: tk.Event) -> None:
        # Windows also reports a move when a window opens under a resting mouse.
        if (event.x_root, event.y_root) != self._seen:
            self._seen = event.x_root, event.y_root
            self._select(self._at(event))

    def _down(self, event: tk.Event) -> None:
        self._pressed = True
        self._select(self._at(event))

    def _up(self, event: tk.Event) -> None:
        """Only a click that began here counts, not the end of the one that opened."""
        if not self._pressed:
            return
        self._pressed = False
        cell = self._at(event)
        self._select(cell)
        if cell is not None and cell.usable:
            self._run(cell.row)

    # ---- the rest of the program while the menu is open --------------

    def _listen(self) -> None:
        root = self.master.nametowidget(".")
        if not root.bind_class(_TAG):
            theme = theme_for(root)

            def bind(sequence: str, method: str) -> None:
                root.bind_class(_TAG, sequence, lambda event: theme.menu and getattr(
                    theme.menu, method)(event))

            bind("<KeyPress>", "_key")
            bind("<ButtonPress>", "_outside")
            for sequence in ("<Motion>", "<Enter>", "<MouseWheel>"):
                bind(sequence, "_ignore")
            for sequence in ("<FocusOut>", "<Configure>", "<Unmap>", "<Destroy>"):
                bind(sequence, "_disturbed")

        def walk(widget: tk.Misc) -> None:
            if not isinstance(widget, Floating):
                widget.bindtags((_TAG, *widget.bindtags()))
                self._tagged.append(widget)
                for child in widget.winfo_children():
                    walk(child)

        walk(root)
        top = self.master.winfo_toplevel()
        self._owner = top, top.winfo_geometry()
        self._focused = top.focus_get() or top
        if self._focused is top:
            top.focus_set()
        if WINDOWS:
            _pressed_now()
            self._watch()

    def _ignore(self, _event: tk.Event) -> str:
        return "break"

    def _outside(self, event: tk.Event) -> None:
        """A click elsewhere closes the menu and still does what it was meant for."""
        widget = event.widget
        self.close()
        if event.num == 1 and isinstance(widget, ttk.Button):
            # Its command comes with the release and may be to open this very menu.
            self._dismissed = self._point

            def released(_event) -> None:
                self._dismissed = None
                widget.bindtags([t for t in widget.bindtags() if t != _AFTER_TAG])

            widget.bindtags((*widget.bindtags(), _AFTER_TAG))
            widget.bind_class(_AFTER_TAG, "<ButtonRelease-1>", released)

    def _disturbed(self, event: tk.Event) -> None:
        top, geometry = self._owner
        if event.type == tk.EventType.FocusOut:
            self.master.after_idle(self._check_focus)
        elif event.widget is top and (
                event.type != tk.EventType.Configure or top.winfo_geometry() != geometry):
            self.close()

    def _check_focus(self) -> None:
        if self.shown and self.master.focus_displayof() is None and not self.window.active():
            self.close()

    def _watch(self) -> None:
        """Tk is not told of clicks on a title bar or in another program."""
        self._watcher = self.master.after(30, self._watch)
        if _pressed_now():
            x, y = self.master.winfo_pointerxy()
            top = self._owner[0]
            for window in (top, self.window):
                left, up = window.winfo_rootx(), window.winfo_rooty()
                if (left <= x < left + window.winfo_width()
                        and up <= y < up + window.winfo_height()):
                    return
            self.close()

    # ---- the keyboard ------------------------------------------------

    def _key(self, event: tk.Event) -> str:
        key = event.keysym.removeprefix("KP_")
        if key in ("Escape", "F10", "Alt_L", "Alt_R"):
            self.close()
        elif key in ("Return", "Enter", "space"):
            if self._current is not None:
                self._run(self._current.row)
        elif key in ("Up", "Down", "Home", "End"):
            self._step(key)
        elif key in ("Left", "Right"):
            self._step_aside(1 if key == "Right" else -1)
        return "break"

    def _step(self, key: str) -> None:
        cells = [cell for cell in self._cells if cell.usable]
        # A strip of icons is one step, wherever in it the choice stands.
        lines = sorted({cell.line for cell in cells})
        if not lines:
            return
        if key in ("Home", "End") or self._current is None:
            line = lines[0 if key in ("Home", "Down") else -1]
        else:
            at = lines.index(self._current.line) + (1 if key == "Down" else -1)
            line = lines[at % len(lines)]
        self._select(next(cell for cell in cells if cell.line == line))

    def _step_aside(self, by: int) -> None:
        now = self._current
        if now is None or not now.tool:
            return
        cells = [cell for cell in self._cells if cell.usable and cell.line == now.line]
        self._select(cells[(cells.index(now) + by) % len(cells)])
