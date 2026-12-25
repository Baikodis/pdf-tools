"""Look of the window: colours, flat rounded controls and drawn icons.

The native Windows theme cannot recolour a button, so the controls are images
stretched by ttk. Icons are drawn as well: an arrow glyph missing from the
system font leaves an empty button.
"""
from __future__ import annotations

import math
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk

from . import glyphs

BAR = "#ffffff"
DESK = "#eceff3"  # what the page lies on
LINE = "#dfe3e8"
TEXT = "#1f2933"
MUTED = "#66717f"
FAINT = "#aab2bd"
ACCENT = "#2563eb"
ACCENT_DARK = "#1d4fc4"
HOVER = "#eef1f5"
PRESSED = "#e1e6ec"
NOTICE = "#eaf2ff"
WARNING = "#9a5b00"
ERROR = "#b42318"

# Menus, hints and dialogs.
EDGE = "#dde2e9"  # the outline of a floating window
RULE = "#e5e7eb"
FOOT = "#f5f5f5"  # the strip with the buttons of a dialog
ROW_TEXT = "#1f2937"
ROW_KEY = "#64748b"
ROW_OFF = "#9ca3af"
ROW_PRESSED = "#e2e8f0"
GLYPH = "#374151"

_SMOOTH = 4  # drawn this many times larger, then scaled down


class Theme:
    """Styles and images of one Tk interpreter; keeps the images alive."""

    def __init__(self, root: tk.Misc) -> None:
        self.root = root
        self.scale = max(root.winfo_fpixels("1i") / 96, 1.0)
        self.images: dict[str, ImageTk.PhotoImage] = {}
        self.menu = None  # the pop-up menu on the screen, see menu.py
        self.dialogs: list[tk.Toplevel] = []  # on the screen, the front one last
        self._fonts()
        self._styles()

    def px(self, value: float) -> int:
        return int(round(value * self.scale))

    # ---- drawing -----------------------------------------------------

    def _image(self, name: str, width: float, height: float, draw) -> ImageTk.PhotoImage:
        """`draw(canvas, k)` paints in units of design pixels times k."""
        size = self.px(width), self.px(height)
        k = self.scale * _SMOOTH
        big = Image.new("RGBA", (size[0] * _SMOOTH, size[1] * _SMOOTH), (0, 0, 0, 0))
        draw(ImageDraw.Draw(big), k)
        photo = ImageTk.PhotoImage(big.resize(size, Image.LANCZOS), master=self.root)
        self.images[name] = photo
        return photo

    def _box(self, name: str, fill: str, outline: str | None, behind: str,
             ring: bool = False):
        def draw(d, k):
            # ttk leaves what is behind the rounded corners unpainted.
            d.rectangle((0, 0, 24 * k, 24 * k), fill=behind)
            d.rounded_rectangle((0, 0, 24 * k - 1, 24 * k - 1), radius=6 * k,
                                fill=fill, outline=outline, width=int(k))
            if ring:  # dark, then a light gap: seen on a blue button as well
                for inset, colour, width in ((2, BAR, 1), (0, TEXT, 2)):
                    d.rounded_rectangle(
                        (inset * k, inset * k, (24 - inset) * k - 1, (24 - inset) * k - 1),
                        radius=(6 - inset) * k, outline=colour, width=int(width * k))
        return self._image(name, 24, 24, draw)

    def _field(self, name: str, fill: str, outline: str, under: str = ""):
        """A text field: a thin frame, `under` colours its lower edge."""
        side, k = self.px(24), self.scale * _SMOOTH
        big = Image.new("RGB", (side * _SMOOTH, side * _SMOOTH), BAR)
        area = (0, 0, big.width - 1, big.height - 1)
        ImageDraw.Draw(big).rounded_rectangle(
            area, radius=4 * k, fill=fill, outline=outline, width=int(k))
        if under:
            line = big.copy()
            ImageDraw.Draw(line).rounded_rectangle(area, radius=4 * k, fill=under)
            strip = (0, big.height - self.px(2) * _SMOOTH, big.width, big.height)
            big.paste(line.crop(strip), strip[:2])
        photo = ImageTk.PhotoImage(big.resize((side, side), Image.LANCZOS), master=self.root)
        self.images[name] = photo
        return photo

    def pill(self, width: int, height: int, fill: str, radius: float = 4):
        """A rounded highlight; `width` and `height` are pixels of the screen."""
        name = f"pill-{width}-{height}-{fill}"
        if name not in self.images:
            mask = Image.new("L", (width * _SMOOTH, height * _SMOOTH), 0)
            ImageDraw.Draw(mask).rounded_rectangle(
                (0, 0, mask.width - 1, mask.height - 1),
                radius=radius * self.scale * _SMOOTH, fill=255)
            self.images[name] = self._tinted(mask, (width, height), fill)
        return self.images[name]

    def glyph(self, name: str, colour: str = GLYPH, size: float = 16):
        """A line icon from glyphs.py."""
        key = f"glyph-{name}-{colour}-{size}"
        if key not in self.images:
            side = self.px(size)
            mask = glyphs.draw(name, side, stroke=1.5 * self.scale)
            self.images[key] = self._tinted(mask, (side, side), colour)
        return self.images[key]

    def _tinted(self, mask: Image.Image, size: tuple[int, int], colour: str):
        look = Image.new("RGBA", size, colour)
        look.putalpha(mask if mask.size == size else mask.resize(size, Image.LANCZOS))
        return ImageTk.PhotoImage(look, master=self.root)

    def set_icon(self, window: tk.Toplevel) -> None:
        """The icon of the program in place of the Tk feather."""
        if "app-16" not in self.images:
            for size in (16, 20, 24, 32, 48, 64):
                self.images[f"app-{size}"] = ImageTk.PhotoImage(
                    glyphs.app_icon(size), master=self.root)
        window.iconphoto(False, *(
            self.images[f"app-{size}"] for size in (64, 48, 32, 24, 20, 16)))

    def _rotate_icon(self, name: str, colour: str, clockwise: bool):
        def draw(d, k):
            def at(x, y):
                return ((x if clockwise else 20 - x) * k, y * k)

            # Three quarters of a circle, open at the top right, arrow at its end.
            points = [
                at(10 + 6.5 * math.cos(math.radians(a)), 10.5 + 6.5 * math.sin(math.radians(a)))
                for a in range(0, 291, 3)
            ]
            d.line(points, fill=colour, width=int(1.8 * k), joint="curve")
            d.polygon([at(10.8, 0.6), at(17.2, 4.3), at(10.8, 8.2)], fill=colour)
        return self._image(name, 20, 20, draw)

    def _chevron(self, name: str, colour: str, right: bool):
        def draw(d, k):
            xs = (8, 13, 8) if right else (12, 7, 12)
            points = [(x * k, y * k) for x, y in zip(xs, (5, 10, 15))]
            d.line(points, fill=colour, width=int(1.8 * k), joint="curve")
        return self._image(name, 20, 20, draw)

    def _unfold(self, name: str, colour: str):
        def draw(d, k):
            d.line([(3 * k, 5 * k), (6.5 * k, 8.5 * k), (10 * k, 5 * k)],
                   fill=colour, width=int(1.5 * k), joint="curve")
        return self._image(name, 12, 13, draw)

    def _sign(self, name: str, colour: str, plus: bool):
        def draw(d, k):
            half = 0.9
            d.rectangle((4.5 * k, (10 - half) * k, 15.5 * k, (10 + half) * k), fill=colour)
            if plus:
                d.rectangle(((10 - half) * k, 4.5 * k, (10 + half) * k, 15.5 * k), fill=colour)
        return self._image(name, 20, 20, draw)

    def _knob(self) -> None:
        """The handle that tilts a picture; a canvas circle comes out jagged."""
        def draw(d, k):
            d.ellipse((0, 0, 14 * k - 1, 14 * k - 1), fill=BAR, outline=ACCENT, width=int(2 * k))
        self._image("knob", 14, 14, draw)

    def _mark(self, name: str, fill: str, outline: str, on: bool, round_: bool,
              ring: bool = False):
        """Check box or radio button, with a gap on the right before the label."""
        def draw(d, k):
            edge = 1
            if ring:  # dark, then a light gap, as around a button
                d.rounded_rectangle((0, 0, 18 * k, 18 * k), radius=(9 if round_ else 5) * k,
                                    fill=BAR, outline=TEXT, width=int(1.4 * k))
                edge = 2.6
            area = (edge * k, edge * k, (18 - edge) * k, (18 - edge) * k)
            radius = (9 - edge) * k if round_ else (5 - edge) * k
            d.rounded_rectangle(area, radius=radius, fill=fill, outline=outline,
                                width=int(1.4 * k))
            if on and round_:
                d.ellipse((6 * k, 6 * k, 12 * k, 12 * k), fill="white")
            elif on:
                d.line([(5 * k, 9.2 * k), (8 * k, 12.2 * k), (13.2 * k, 6.2 * k)],
                       fill="white", width=int(2 * k), joint="curve")
        return self._image(name, 25, 18, draw)

    # ---- styles ------------------------------------------------------

    def _fonts(self) -> None:
        base = tkfont.nametofont("TkDefaultFont", root=self.root)
        base.configure(size=10)
        tkfont.nametofont("TkTextFont", root=self.root).configure(size=10)  # text fields
        family = base.actual("family")
        self.title_font = tkfont.Font(
            root=self.root, name="PdfToolsTitle", exists=False, family=family,
            size=16,
        )
        self.font = base
        self.small_font = tkfont.Font(
            root=self.root, name="PdfToolsSmall", exists=False, family=family, size=9)
        semibold = f"{family} Semibold"
        if semibold not in tkfont.families(self.root):
            semibold = family  # the size tells a heading as well
        self.heading_font = tkfont.Font(
            root=self.root, name="PdfToolsHeading", exists=False, size=15,
            family=semibold)

    def _styles(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", background=BAR, foreground=TEXT, font="TkDefaultFont",
                        bordercolor=LINE, lightcolor=BAR, darkcolor=BAR,
                        troughcolor=HOVER, focuscolor=ACCENT)

        # clam paints everything disabled beige unless told otherwise.
        style.map(".", background=[("disabled", BAR)])

        self._button(style, "Plain", TEXT, normal=BAR, active=HOVER, pressed=PRESSED,
                     disabled=BAR, disabled_text=FAINT)
        self._button(style, "Outline", TEXT, normal=BAR, active=HOVER, pressed=PRESSED,
                     disabled=BAR, disabled_text=FAINT, outline=LINE)
        self._button(style, "Primary", "#ffffff", normal=ACCENT, active=ACCENT_DARK,
                     pressed=ACCENT_DARK, disabled=PRESSED, disabled_text="#8b95a1")
        self._button(style, "Notice", ACCENT, normal=NOTICE, active="#d9e6ff",
                     pressed="#c9dbff", disabled=NOTICE, disabled_text=FAINT, behind=NOTICE)
        # The buttons of a dialog stand on a grey strip and are 32 px high.
        self._button(style, "FootPrimary", "#ffffff", normal=ACCENT, active=ACCENT_DARK,
                     pressed=ACCENT_DARK, disabled="#dfe3e8", disabled_text="#8b95a1",
                     behind=FOOT)
        self._button(style, "Foot", TEXT, normal=BAR, active="#fafbfc",
                     pressed=PRESSED, disabled=FOOT, disabled_text=FAINT,
                     outline="#d3d8df", behind=FOOT)
        rest = max(self.px(32) - self.font.metrics("linespace"), 0)
        for name in ("Foot", "FootPrimary"):
            style.configure(f"{name}.TButton", width=-9, padding=(
                self.px(14), rest // 2, self.px(14), rest - rest // 2))
        style.configure("Icon.Plain.TButton", padding=self.px(6))
        self._button(style, "Version", MUTED, normal=DESK, active=PRESSED, pressed=LINE,
                     disabled=DESK, disabled_text=FAINT, behind=DESK)
        style.configure("Version.TButton", font=self.small_font)
        style.configure("Quiet.Plain.TButton", padding=(self.px(4), self.px(7)))

        for kind, round_ in (("Checkbutton", False), ("Radiobutton", True)):
            self._toggle(style, kind, round_)

        style.configure("Desk.TFrame", background=DESK)
        style.configure("Line.TFrame", background=LINE)
        style.configure("Notice.TFrame", background=NOTICE)
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("Warning.TLabel", foreground=WARNING)
        style.configure("Notice.TLabel", background=NOTICE)
        style.configure("Title.TLabel", background=DESK, font=self.title_font)
        style.configure("Desk.TLabel", background=DESK, foreground=MUTED)
        style.configure("Foot.TFrame", background=FOOT)
        style.configure("Rule.TFrame", background=RULE)
        style.configure("Heading.TLabel", font=self.heading_font, foreground=ROW_TEXT)
        style.configure("Small.TLabel", font=self.small_font, foreground=MUTED)
        style.configure("Error.TLabel", font=self.small_font, foreground=ERROR)
        self._entry(style)
        # clam's own bar ignores the thickness.
        for part in ("trough", "pbar"):
            style.element_create(f"Thin.{part}", "from", "default",
                                 f"Horizontal.Progressbar.{part}")
        style.layout("Horizontal.TProgressbar", [
            ("Thin.trough", {"sticky": "nsew", "children": [
                ("Thin.pbar", {"side": "left", "sticky": "ns"})]})])
        style.configure("Horizontal.TProgressbar", background=ACCENT, borderwidth=0,
                        troughcolor=PRESSED, troughrelief="flat", pbarrelief="flat",
                        thickness=self.px(6))
        style.map("TLabel", foreground=[("disabled", FAINT)])

        for name, clockwise in (("rotate-left", False), ("rotate-right", True)):
            self._rotate_icon(name, TEXT, clockwise)
            self._rotate_icon(name + "-off", FAINT, clockwise)
        for name, right in (("back", False), ("forward", True)):
            self._chevron(name, TEXT, right)
            self._chevron(name + "-off", FAINT, right)
        self._knob()
        self._unfold("unfold", MUTED)
        self._unfold("unfold-off", FAINT)
        for name, plus in (("minus", False), ("plus", True)):
            self._sign(name, TEXT, plus)
            self._sign(name + "-off", FAINT, plus)

    def _button(self, style, name: str, text: str, normal: str, active: str,
                pressed: str, disabled: str, disabled_text: str,
                outline: str | None = None, behind: str = BAR) -> None:
        def box(state, fill, edge=outline, ring=False):
            return self._box(f"{name}-{state}", fill, edge, behind, ring)

        element = f"{name}.button"
        style.element_create(
            element, "image", box("normal", normal),
            ("disabled", box("disabled", disabled)),
            ("pressed", box("pressed", pressed)),
            ("active", box("active", active)),
            ("focus", box("focus", normal, None, ring=True)),
            border=self.px(8), padding=0, sticky="nsew",
        )
        style.layout(f"{name}.TButton", [
            (element, {"sticky": "nsew", "children": [
                ("Button.padding", {"sticky": "nsew", "children": [
                    ("Button.label", {"sticky": "nsew"})]})]})])
        style.configure(f"{name}.TButton", padding=(self.px(14), self.px(7)),
                        foreground=text, anchor="center", background=behind)
        style.map(f"{name}.TButton", foreground=[("disabled", disabled_text)],
                  background=[])

    def _entry(self, style) -> None:
        style.element_create(
            "Flat.field", "image", self._field("field", BAR, "#c5ccd5"),
            ("disabled", self._field("field-off", HOVER, LINE)),
            ("invalid", self._field("field-wrong", BAR, "#c5ccd5", ERROR)),
            ("focus", self._field("field-focus", BAR, "#c5ccd5", ACCENT)),
            border=self.px(6), padding=0, sticky="nsew",
        )
        style.layout("TEntry", [("Flat.field", {"sticky": "nsew", "children": [
            ("Entry.padding", {"sticky": "nsew", "children": [
                ("Entry.textarea", {"sticky": "nsew"})]})]})])
        rest = max(self.px(32) - self.font.metrics("linespace"), 0)
        style.configure("TEntry", foreground=ROW_TEXT, padding=(
            self.px(9), rest // 2, self.px(9), rest - rest // 2),
            selectbackground=ACCENT, selectforeground="#ffffff")
        style.map("TEntry", foreground=[("disabled", FAINT)])

    def _toggle(self, style, kind: str, round_: bool) -> None:
        def mark(state, fill, outline, on):
            return self._mark(f"{kind}-{state}", fill, outline, on, round_)

        style.element_create(
            f"Flat{kind}.indicator", "image", mark("off", BAR, "#a9b3bf", False),
            ("disabled", "selected", mark("on-dead", "#c3cbd5", "#c3cbd5", True)),
            ("disabled", mark("off-dead", HOVER, LINE, False)),
            ("focus", "selected", self._mark(f"{kind}-on-focus", ACCENT, ACCENT, True,
                                             round_, ring=True)),
            ("focus", self._mark(f"{kind}-off-focus", BAR, "#a9b3bf", False,
                                 round_, ring=True)),
            ("selected", mark("on", ACCENT, ACCENT, True)),
            ("active", mark("hover", BAR, ACCENT, False)),
            sticky="w",
        )
        style.layout(f"T{kind}", [
            (f"{kind}.padding", {"sticky": "nsew", "children": [
                (f"Flat{kind}.indicator", {"side": "left", "sticky": ""}),
                (f"{kind}.label", {"side": "left", "sticky": "nsew"})]})])
        style.configure(f"T{kind}", padding=self.px(2))
        style.map(f"T{kind}", background=[], foreground=[("disabled", FAINT)])

    def icon(self, name: str):
        """Image option for a button: the drawn icon and its greyed-out twin."""
        return (self.images[name], "disabled", self.images[name + "-off"])


def theme_for(widget: tk.Misc) -> Theme:
    """The theme of the widget's interpreter, made on first use.

    ttk elements cannot be created twice, and every window of one interpreter
    shares them.
    """
    root = widget.nametowidget(".")
    theme = getattr(root, "_pdftools_theme", None)
    if theme is None:
        theme = root._pdftools_theme = Theme(root)
    return theme
