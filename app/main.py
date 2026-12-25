"""PDF Tools: one open PDF - turn its pages, put pictures on them, export to Word."""
from __future__ import annotations

import sys
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from tkinter import font as tkfont

from . import clipboard
from . import dnd
from . import install, openfile
from .dialogs import AngleDialog, ask_save, bring_forward, front_dialog, tell
from .editor import CONTROL, SHIFT, PageEditor, alt_held
from .export import ExportDialog
from .keys import key_name
from .menu import LINE, PopupMenu, Row, Tools, hint
from .picture import Picture
from .reasons import plain, sentence
from .settings import Settings
from .theme import theme_for
from .updates import AboutDialog, Updates
from .version import VERSION
from .worker import CLIPBOARD

PDF_TYPES = [("PDF", "*.pdf"), ("Все файлы", "*.*")]
IMAGE_TYPES = [
    ("Картинки", "*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp"),
    ("Все файлы", "*.*"),
]

ZOOM_LEVELS = (50, 100, 150, 200, 300)
PICTURE_STEP = 1.05  # by one wheel click or press of a key
FLIP_PAUSE = 0.15  # seconds; a spun wheel must not race through the document


def describe_drop(paths, expected: str) -> str:
    """Explain a rejected drop by naming what came in - a bare «wrong file» is
    useless when a perfectly good .png is refused."""
    if not paths:
        return f"Перетащите {expected}."
    listed = ", ".join(p.name for p in paths[:3])
    if len(paths) > 3:
        listed += f" и ещё {len(paths) - 3}"
    missing = [p for p in paths if not p.exists()]
    if missing:
        return (f"Не нашёл файл: {listed}.\nПопробуйте перетащить его из другой "
                "папки или открыть кнопкой.")
    return f"Перетащите {expected}.\nЭто прочитать не удалось: {listed}"


def shortened(text: str, width: int, measure) -> str:
    """Cut the middle out of a file name so that its end stays readable."""
    if measure(text) <= width:
        return text
    for keep in range(len(text) - 1, 1, -1):
        head = (keep + 1) // 2
        candidate = f"{text[:head]}…{text[len(text) - keep // 2:]}"
        if measure(candidate) <= width:
            return candidate
    return "…"


# These three run in the worker thread.

def _looked_into(sources) -> tuple[list[Picture], str]:
    """Pictures, files or ready images, up to the first that is not one, and what
    is wrong with that."""
    found = []
    for source in sources:
        try:
            found.append(Picture(source))
        except Exception as exc:
            name = f"{source.name}: " if isinstance(source, Path) else ""
            return found, f"{name}{plain(exc)}"
    return found, ""


def _sorted_drop(paths) -> tuple[Path | None, list[Picture], str]:
    pdf, images = dnd.sort_dropped(paths)
    return pdf, *_looked_into(images)


def _on_clipboard() -> tuple[list[Picture], str]:
    found = clipboard.pictures()
    files = [content for content in found if isinstance(content, Path)]
    return _looked_into(dnd.sort_dropped(files)[1] if files else found)


def _enable_crisp_text() -> None:
    """Windows scales the desktop; without this Tk renders blurred."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


class MainView(ttk.Frame):
    """Toolbar on top, the page in the middle, page controls underneath.

    The controls take no focus: a ring left on a button after a mouse click
    looks like a selection.
    """

    def __init__(self, master: tk.Misc, settings: Settings | None = None,
                 exe: Path | None = None, copies: install.Copies | None = None) -> None:
        super().__init__(master)
        self.theme = theme_for(self)
        self.saved_path: str | None = None
        self.export_dialog: ExportDialog | None = None
        self.angle_dialog: AngleDialog | None = None
        self.saving = False
        self._next = None  # to be done once the PDF is written and dialogs are closed
        self._waiting: str | None = None  # timer that looks whether it is time for it
        self._choosing = False  # a file, in a dialog of the system
        self._said: tuple | None = None  # state of the document when «сохранён» was shown
        self._copied_at: int | None = None  # state of the clipboard after our copy
        self._copies = 0
        self._putting = False  # our copy is on its way to the clipboard
        self._wheel_left = 0.0
        self._flipped_at = 0.0
        self._shown: tuple | None = None

        self._build_toolbar()
        self.top_line = self._line()
        self.top_line.pack(side="top", fill="x")
        self._build_notice()
        self._build_page_bar()
        self._line().pack(side="bottom", fill="x")

        self.editor = PageEditor(
            self, on_change=self._sync, on_unreadable=self._report_unreadable,
            on_no_background=self._report_no_background,
            on_drawn=lambda: self.updates.document_drawn(),
        )
        self.editor.pack(fill="both", expand=True)
        self.editor.bind_mouse()
        self.drops_work = dnd.accept_files(self, self._dropped)
        dnd.accept_files(self.editor.canvas, self._dropped)
        self._build_welcome()
        self.updates = Updates(self, settings or Settings(), exe, copies)
        self.about_dialog: AboutDialog | None = None

        self._build_menus()
        self._bind_input()
        self._sync()

    # ---- layout ------------------------------------------------------

    def _line(self) -> ttk.Frame:
        return ttk.Frame(self, style="Line.TFrame", height=1)

    def _build_toolbar(self) -> None:
        px = self.theme.px
        bar = ttk.Frame(self, padding=(px(12), px(10)))
        bar.pack(side="top", fill="x")
        ttk.Button(
            bar, text="Открыть PDF", style="Outline.TButton", command=self.pick_pdf,
            takefocus=False,
        ).pack(side="left")
        self.save_button = ttk.Button(
            bar, text="Сохранить PDF", style="Primary.TButton", command=self.save,
            takefocus=False,
        )
        self.save_button.pack(side="right")
        self.word_button = ttk.Button(
            bar, text="Экспорт в Word", style="Plain.TButton", command=self.export,
            takefocus=False,
        )
        self.word_button.pack(side="right", padx=(0, px(8)))
        self.add_button = ttk.Button(
            bar, text="Добавить картинку", style="Plain.TButton", command=self.pick_image,
            takefocus=False,
        )
        self.add_button.pack(side="right")
        # width=1: the label takes whatever is left instead of pushing buttons out.
        self.file_label = ttk.Label(bar, width=1)
        self.file_label.pack(side="left", fill="x", expand=True, padx=px(14))
        self.file_label.bind("<Configure>", lambda _e: self._show_name())

    def _build_notice(self) -> None:
        px = self.theme.px
        self.notice = ttk.Frame(self, style="Notice.TFrame", padding=(px(16), px(4)))
        self.notice_text = ttk.Label(self.notice, style="Notice.TLabel", width=1)
        self.folder_button = ttk.Button(
            self.notice, text="Показать папку", style="Notice.TButton",
            command=self.show_saved_folder,
            takefocus=False,
        )
        self.folder_button.pack(side="right")
        self.open_button = ttk.Button(
            self.notice, text="Открыть", style="Notice.TButton", command=self.open_saved,
            takefocus=False,
        )
        self.open_button.pack(side="right")
        self.notice_text.pack(side="left", fill="x", expand=True)

    def _build_page_bar(self) -> None:
        px, icon = self.theme.px, self.theme.icon
        bar = ttk.Frame(self, padding=(px(12), px(8)))
        bar.pack(side="bottom", fill="x")
        bar.columnconfigure((0, 2), weight=1, uniform="sides")
        bar.rowconfigure(0, minsize=px(32))

        def icon_button(parent, name, words, command):
            button = ttk.Button(
                parent, image=icon(name), style="Icon.Plain.TButton", command=command,
                takefocus=False,
            )
            hint(button, words)
            return button

        flip = ttk.Frame(bar)
        flip.grid(row=0, column=0, sticky="w")
        self.back_button = icon_button(
            flip, "back", "Предыдущая страница", lambda: self.flip(-1))
        self.back_button.pack(side="left")
        self.page_label = ttk.Label(flip, anchor="center")
        self.page_label.pack(side="left", padx=px(6))
        self.forward_button = icon_button(
            flip, "forward", "Следующая страница", lambda: self.flip(1))
        self.forward_button.pack(side="left")
        self.zoom_out_button = icon_button(
            flip, "minus", "Уменьшить", lambda: self.editor.zoom_by(-1))
        self.zoom_out_button.pack(side="left", padx=(px(14), 0))
        self.zoom_button = ttk.Button(
            flip, width=6, image=icon("unfold"), compound="right",
            style="Quiet.Plain.TButton", command=self._show_zoom_menu, takefocus=False,
        )
        self.zoom_button.pack(side="left")
        self.zoom_in_button = icon_button(
            flip, "plus", "Увеличить", lambda: self.editor.zoom_by(1))
        self.zoom_in_button.pack(side="left")

        turn = ttk.Frame(bar)
        turn.grid(row=0, column=1)
        self.turn_label = ttk.Label(turn, text="Повернуть лист")
        self.turn_label.pack(side="left", padx=(0, px(6)))
        self.left_button = icon_button(
            turn, "rotate-left", "Повернуть лист влево", lambda: self.rotate(-1))
        self.left_button.pack(side="left")
        self.right_button = icon_button(
            turn, "rotate-right", "Повернуть лист вправо", lambda: self.rotate(1))
        self.right_button.pack(side="left", padx=(px(2), 0))
        self.every_page = tk.BooleanVar(self, value=False)
        self.every_page_check = ttk.Checkbutton(
            turn, text="все страницы", variable=self.every_page, takefocus=False
        )

        self.picture_tools = ttk.Frame(bar)
        self.picture_tools.grid(row=0, column=2, sticky="e")
        self.drop_background = tk.BooleanVar(self, value=True)
        self.background_check = ttk.Checkbutton(
            self.picture_tools, text="Без фона", variable=self.drop_background,
            command=self.apply_background_choice, takefocus=False,
        )
        self.background_check.pack(side="left", padx=(0, px(8)))
        self.delete_button = ttk.Button(
            self.picture_tools, text="Удалить картинку", style="Plain.TButton",
            command=self.delete,
            takefocus=False,
        )
        self.delete_button.pack(side="left")
        self._build_crop_tools(bar)

    def _build_crop_tools(self, bar: ttk.Frame) -> None:
        """Stands in the place of the sheet and picture tools while cropping."""
        self.crop_tools = tools = ttk.Frame(bar)
        ttk.Label(tools, text="Обрезка").pack(side="left", padx=(0, self.theme.px(6)))

        def button(text, style, command, **options):
            built = ttk.Button(
                tools, text=text, style=style, command=command, takefocus=False, **options)
            built.pack(side="left", padx=(self.theme.px(2), 0))
            return built

        self.crop_reset_button = button(
            "Сбросить", "Plain.TButton", lambda: self.editor.reset_crop(), width=0)
        self.crop_cancel_button = button(
            "Отмена", "Plain.TButton", lambda: self.editor.cancel_crop(), width=0)
        self.crop_done_button = button(
            "Готово", "Primary.TButton", lambda: self.editor.finish_crop())
        tools.grid(row=0, column=1, columnspan=2, sticky="e")
        tools.grid_remove()

    def _build_welcome(self) -> None:
        px = self.theme.px
        self.welcome = ttk.Frame(self.editor.canvas, style="Desk.TFrame")
        title = "Перетащите сюда PDF" if self.drops_work else "Откройте PDF"
        self.welcome_title = ttk.Label(self.welcome, text=title, style="Title.TLabel")
        self.welcome_title.pack()
        hint = ttk.Label(
            self.welcome, style="Desk.TLabel", justify="center",
            text="Повернуть страницы, вставить подпись или печать,\n"
                 "сохранить новым PDF или в Word",
        )
        hint.pack(pady=(px(8), 0))
        # The invitation itself is the first place a file gets dropped on.
        for widget in (self.welcome, self.welcome_title, hint):
            dnd.accept_files(widget, self._dropped)
        self.version_button = ttk.Button(
            self.editor.canvas, text=f"Версия {VERSION}", style="Version.TButton",
            command=self.about, takefocus=False)

    def _build_menus(self) -> None:
        editor = self.editor
        self._menu_point: tuple[float, float] | None = None

        def may_paste() -> bool:
            return editor.copied is not None or clipboard.may_hold_picture()

        def paste_row() -> Row:
            return Row("Вставить", lambda: self.paste(self._menu_point), "Ctrl+V", "paste",
                       enabled=may_paste)

        self.picture_menu = PopupMenu(self, [
            Tools([
                Row("Повернуть влево на 90°", lambda: editor.turn_selected(-1),
                    icon="rotate-left"),
                Row("Повернуть вправо на 90°", lambda: editor.turn_selected(1),
                    icon="rotate-right"),
                Row("Отразить слева направо", editor.mirror_selected, icon="mirror"),
                Row("Отразить сверху вниз", lambda: editor.mirror_selected(vertically=True),
                    icon="mirror-down"),
            ]),
            LINE,
            Row("Обрезать", editor.start_crop, icon="crop", enabled=lambda: editor.can_crop),
            Row("Задать угол…", self.ask_angle, icon="angle"),
            Row("Без фона", self._switch_background, icon="no-background",
                checked=self.drop_background.get),
            LINE,
            Row("По центру листа", editor.centre_selected, icon="centre"),
            Row("Вписать в лист", editor.fit_selected, icon="fit"),
            LINE,
            Row("Вырезать", self.cut, "Ctrl+X", "cut"),
            Row("Копировать", self.copy, "Ctrl+C", "copy"),
            paste_row(),
            Row("Дублировать", editor.duplicate_selected, "Ctrl+D", "duplicate"),
            LINE,
            Row("Удалить", self.delete, "Delete", "delete"),
        ])
        self.page_menu = PopupMenu(self, [
            paste_row(),
            Row("Добавить картинку…", lambda: self.pick_image(self._menu_point),
                icon="picture"),
        ])

        def level_row(level: int) -> Row:
            return Row(f"{level} %", lambda: self.zoom_to_percent(level),
                       "Ctrl+1" if level == 100 else "",
                       checked=lambda: not editor.fitting and editor.percent == level)

        self.zoom_menu = PopupMenu(self, [
            Row("Лист целиком", editor.fit_page, "Ctrl+0", "page",
                checked=lambda: editor.fitting),
            LINE,
            *map(level_row, ZOOM_LEVELS),
        ], width=200)

    def _bind_input(self) -> None:
        # On the window, so that they work wherever the focus has stopped.
        top = self.winfo_toplevel()
        top.bind("<KeyPress>", self._key)
        top.bind("<MouseWheel>", self._wheel)
        canvas = self.editor.canvas
        canvas.bind("<ButtonRelease-3>", self._show_menu)
        canvas.bind("<Button-1>", lambda _e: canvas.focus_set(), add="+")

    def narrowest(self) -> int:
        """Window width at which every control still fits, whatever the font."""
        px = self.theme.px
        self.update_idletasks()
        turning = self.turn_label.master.winfo_reqwidth()
        if not self.every_page_check.winfo_manager():
            turning += self.every_page_check.winfo_reqwidth() + px(12)
        # The side columns are kept equal so that the turn buttons stay centred.
        # The page numbers are not there yet, hence the allowance for them.
        side = max(self.picture_tools.winfo_reqwidth(),
                   self.back_button.master.winfo_reqwidth() + px(70))
        bottom = turning + 2 * side + px(48)
        cropping = 2 * max(self.crop_tools.winfo_reqwidth(), side) + px(48)
        top = self.file_label.master.winfo_reqwidth() + px(120)
        return max(bottom, cropping, top)

    # ---- keeping the controls in step with the document ----------------

    def _sync(self) -> None:
        """Called by the editor after every change."""
        editor = getattr(self, "editor", None)
        if editor is None or not hasattr(self, "welcome"):
            return  # still being built
        opened = bool(editor.pdf_path)

        def switch(widget, on: bool) -> None:
            # This runs on every step of the mouse, so only real changes count.
            if widget.instate(["disabled"]) == on:
                widget.configure(state="normal" if on else "disabled")

        switch(self.save_button, opened and not self.saving)
        for widget in (self.word_button, self.add_button,
                       self.turn_label, self.left_button, self.right_button,
                       self.zoom_out_button, self.zoom_button, self.zoom_in_button):
            switch(widget, opened)
        switch(self.back_button, opened and editor.page > 0)
        switch(self.forward_button, opened and editor.page < editor.pages - 1)
        shown = (opened, editor.page, editor.pages, editor.percent, editor.selected is not None,
                 editor.selected is not None and editor.selected.background_dropped,
                 editor.cropping)
        if shown != self._shown:
            self._shown = shown
            self._show_state(editor, opened)
        if self._said is not None and editor.state() != self._said:
            self._hide_notice()

    def _show_state(self, editor: PageEditor, opened: bool) -> None:
        self.page_label.configure(
            text=f"{editor.page + 1} из {editor.pages}" if opened else ""
        )
        self.zoom_button.configure(text=f"{editor.percent} %" if opened else "")
        if opened:
            self.welcome.place_forget()
            self.version_button.place_forget()
        else:
            self.welcome.place(relx=0.5, rely=0.45, anchor="center")
            self.version_button.place(relx=0.5, rely=1, y=-self.theme.px(8), anchor="s")
        if editor.pages > 1:
            self.every_page_check.pack(side="left", padx=(self.theme.px(12), 0))
        else:
            self.every_page.set(False)
            self.every_page_check.pack_forget()

        if editor.selected is not None:
            self.drop_background.set(editor.selected.background_dropped)
        for tools, on in (
                (self.turn_label.master, not editor.cropping),
                (self.picture_tools, editor.selected is not None and not editor.cropping),
                (self.crop_tools, editor.cropping)):
            if on:
                tools.grid()
            else:
                tools.grid_remove()

    def _show_name(self) -> None:
        name = self.editor.pdf_path.name if self.editor.pdf_path else ""
        font = tkfont.nametofont("TkDefaultFont", root=self)
        self.file_label.configure(
            text=shortened(name, self.file_label.winfo_width(), font.measure)
        )

    def _show_saving(self) -> None:
        self._said = None
        self.notice_text.configure(text="Сохраняю PDF…")
        for button in (self.open_button, self.folder_button):
            button.pack_forget()
        self.notice.pack(side="top", fill="x", after=self.top_line)

    def _show_saved(self) -> None:
        """Stays until the next change of the document."""
        self._said = self.editor.state()
        text = f"PDF сохранён: {Path(self.saved_path).name}"
        if self.editor.unsaved:
            text += ". Правки, сделанные во время записи, в файл не попали"
        self.notice_text.configure(text=text)
        for button in (self.folder_button, self.open_button):
            button.pack(side="right", before=self.notice_text)
        self.notice.pack(side="top", fill="x", after=self.top_line)

    def _hide_notice(self) -> None:
        self._said = None
        self.notice.pack_forget()

    # ---- keyboard and mouse --------------------------------------------

    def _key(self, event: tk.Event) -> str | None:
        if event.keysym != "F1" and not self.editor.pdf_path and not event.state & CONTROL:
            return None
        if front_dialog(self) is not None:
            return None
        if event.keysym == "F1":
            self.about()
            return "break"
        windows = self.tk.call("tk", "windowingsystem") == "win32"
        name = key_name(event.keysym, event.keycode, windows)
        shift, alt = bool(event.state & SHIFT), alt_held(event)
        # AltGr, which types letters in some layouts, reports itself as Ctrl+Alt.
        action = None if alt else (
            self._with_control(name, shift) if event.state & CONTROL
            else self._without_control(name, shift)
        )
        if action is None:
            return None
        action()
        return "break"

    def _with_control(self, name: str, shift: bool):
        if name == "o":
            return self.pick_pdf
        if not self.editor.pdf_path:
            return None
        editor = self.editor
        if editor.cropping and name in ("z", "y"):
            return editor.undo_crop if name == "z" and not shift else None
        return {
            "s": self.save, "c": self.copy, "x": self.cut, "v": self.paste,
            "Insert": self.copy, "d": editor.duplicate_selected,
            "z": editor.redo if shift else editor.undo, "y": editor.redo,
            "plus": lambda: editor.zoom_by(1), "minus": lambda: editor.zoom_by(-1),
            "0": editor.fit_page, "1": lambda: self.zoom_to_percent(100),
        }.get(name)

    def _without_control(self, name: str, shift: bool):
        editor = self.editor
        arrows = {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}
        if name in arrows:
            dx, dy = arrows[name]
            if editor.selected is not None:
                step = 10 if shift else 1
                nudge = editor.nudge_crop if editor.cropping else editor.nudge_selected
                return lambda: nudge(dx * step, dy * step)
            step = self.theme.px(60)
            return lambda: editor.scroll(-dx * step, -dy * step)
        in_crop = {"Return": editor.finish_crop, "KP_Enter": editor.finish_crop,
                   "Escape": editor.cancel_crop, "plus": None, "minus": None}
        if editor.cropping and name in in_crop:
            return in_crop[name]
        if shift and name in ("Insert", "Delete"):  # the older pair of keys
            return self.paste if name == "Insert" else self.cut
        return {
            "Delete": self.delete, "Escape": editor.escape,
            "Prior": lambda: self.flip(-1), "Next": lambda: self.flip(1),
            "plus": lambda: editor.resize_selected(PICTURE_STEP),
            "minus": lambda: editor.resize_selected(1 / PICTURE_STEP),
        }.get(name)

    def _wheel(self, event: tk.Event) -> None:
        """Ctrl zooms the page, Alt resizes the picture, Shift goes sideways.
        While cropping it neither resizes nor turns the page over."""
        editor, canvas = self.editor, self.editor.canvas
        x, y = event.x_root - canvas.winfo_rootx(), event.y_root - canvas.winfo_rooty()
        inside = 0 <= x < canvas.winfo_width() and 0 <= y < canvas.winfo_height()
        if not editor.pdf_path or not inside:
            return
        notches = event.delta / 120
        if event.state & CONTROL:
            editor.zoom_by(notches, (x, y))
        elif alt_held(event):
            if not editor.cropping:
                editor.resize_selected(PICTURE_STEP ** notches)
        elif event.state & SHIFT:
            editor.scroll(notches * self.theme.px(80), 0)
        elif editor.whole_page_visible:
            if not editor.cropping:
                self._flip_by_wheel(notches)
        else:
            editor.scroll(0, notches * self.theme.px(80))

    def _flip_by_wheel(self, notches: float) -> None:
        # Touchpads send a stream of small fractions of a click.
        if notches * self._wheel_left < 0:
            self._wheel_left = 0.0
        self._wheel_left += notches
        now = time.monotonic()
        if abs(self._wheel_left) >= 1:
            if now - self._flipped_at >= FLIP_PAUSE:
                self._flipped_at = now
                self.flip(-1 if self._wheel_left > 0 else 1)
            self._wheel_left = 0.0

    def _show_menu(self, event: tk.Event) -> None:
        editor = self.editor
        if not editor.pdf_path or editor.cropping:
            return
        item, _part = editor.grabbed(event.x, event.y)
        editor.select(item)
        self._menu_point = editor._to_points(event.x, event.y)
        menu = self.page_menu if item is None else self.picture_menu
        menu.popup(event.x_root, event.y_root)

    def _show_zoom_menu(self) -> None:
        button = self.zoom_button
        self.zoom_menu.popup(
            button.winfo_rootx(), button.winfo_rooty() - self.theme.px(4), above=True)

    def zoom_to_percent(self, percent: float) -> None:
        self.editor.zoom_to(self.editor.life_size * percent / 100)

    # ---- document ----------------------------------------------------

    def about(self) -> None:
        if front_dialog(self) is None:
            self.about_dialog = AboutDialog(self, self.updates)

    def part_with_document(self, action) -> None:
        self._leave(action)

    def document_to_reopen(self) -> str:
        """What the window should show again after a restart."""
        if self.saved_path and not self.editor.unsaved:
            return str(Path(self.saved_path).resolve())
        return str(self.editor.pdf_path.resolve()) if self.editor.pdf_path else ""

    def _leave(self, action) -> bool:
        """Do `action`, which parts with this document, when no work is lost by it.

        A PDF being written and an open dialog come first; of the actions put off
        only the last counts. «Сохранить» puts it off too: anything but a written
        file leaves the document as it is. True if `action` is done already.
        """
        self._next = None
        if self.saving or self._occupied():
            self._next = action
            self._go_on()
            return False
        self.editor.finish_crop()
        if self.editor.unsaved:
            answer = ask_save(self, self.editor.pdf_path.name)
            if answer == "save":
                self.save(then=action)
            if answer != "discard":
                return False
        return bool(action())

    def _occupied(self) -> bool:
        return self._choosing or front_dialog(self) is not None

    def _go_on(self) -> None:
        """Come back to what was put off, if nothing holds it any more."""
        if self._waiting is not None:
            self.after_cancel(self._waiting)
            self._waiting = None
        if self._next is None or self.saving:
            return
        if self._occupied():
            self._waiting = self.after(100, self._go_on)
        else:
            self._leave(self._next)

    def destroy(self) -> None:
        self._next = None
        self._go_on()  # stops the timer
        self.updates.stop()
        super().destroy()

    def _choose(self, dialog, **options) -> str:
        """A file from a dialog of the system; nothing is closed under it."""
        self._choosing = True
        try:
            return dialog(**options)
        finally:
            self._choosing = False

    def pick_pdf(self) -> None:
        chosen = self._choose(
            filedialog.askopenfilename, title="Выберите PDF", filetypes=PDF_TYPES)
        if chosen:
            self.open_pdf(chosen)

    def close(self) -> None:
        # On Windows the cross works even while a dialog holds the input.
        dialog = front_dialog(self)
        if dialog is not None:
            bring_forward(dialog)
        elif not self._choosing:
            self._leave(self.winfo_toplevel().destroy)

    def open_pdf(self, path) -> bool:
        """True if it is open now, not later or never."""
        return self._leave(lambda: self._open(path))

    def _open(self, path) -> bool:
        try:
            self.show_pdf(path)
        except Exception as exc:
            tell(self, "Не открылся PDF", f"{Path(path).name}: {plain(exc)}", "error")
            return False
        return True

    def show_pdf(self, path) -> None:
        self.editor.open_pdf(path)
        self.saved_path = None
        self.every_page.set(False)
        self._hide_notice()
        self._show_name()
        top = self.winfo_toplevel()
        top.title(f"{Path(path).name} – PDF Tools")

    def flip(self, delta: int) -> None:
        self.editor.step_page(delta)

    def rotate(self, quarters: int) -> None:
        self.editor.rotate(quarters, every_page=self.every_page.get())

    def export(self) -> None:
        self.editor.finish_crop()
        if self.editor.pdf_path:
            self.export_dialog = ExportDialog(self, self.editor)

    def _suggested_name(self) -> str:
        if self.editor.items:
            suffix = "-с-картинками"
        elif self.editor.edited:
            suffix = "-повёрнутый"
        else:
            suffix = "-копия"
        return f"{self.editor.pdf_path.stem}{suffix}.pdf"

    def save(self, then=None) -> None:
        """Write a new PDF; `then` is done once that has succeeded, never else."""
        if not self.editor.pdf_path or self.saving:
            return
        target = self._choose(
            filedialog.asksaveasfilename,
            title="Куда сохранить PDF",
            defaultextension=".pdf",
            initialfile=self._suggested_name(),
            filetypes=[("PDF", "*.pdf")],
        )
        if not target:
            return
        if Path(target).resolve() == self.editor.pdf_path.resolve():
            tell(
                self, "Это исходный файл",
                "Исходный PDF программа не перезаписывает. Выберите другое имя.",
                "error",
            )
            return
        self.saving = True
        if then is not None:
            self._next = then
        self._show_saving()
        self._sync()
        try:
            self.editor.save_as(target, lambda: self._saved(target), self._not_saved)
        except Exception as exc:
            self._not_saved(exc)

    def _saved(self, target: str) -> None:
        self.saving = False
        self.saved_path = target
        self._show_saved()
        self._sync()
        self._go_on()

    def _not_saved(self, error: Exception) -> None:
        self.saving = False
        self._next = None  # nobody would want to lose the document now
        self._hide_notice()
        self._sync()
        tell(self, "Не сохранилось", sentence(error), "error")

    def open_saved(self) -> None:
        self._hand_over(openfile.open_file)

    def show_saved_folder(self) -> None:
        self._hand_over(openfile.show_in_folder)

    def _hand_over(self, action) -> None:
        if not self.saved_path:
            return
        try:
            action(self.saved_path)
        except Exception as exc:
            tell(self, "Не открылось", sentence(exc), "error")

    # ---- pictures ----------------------------------------------------

    def _dropped(self, paths, event=None) -> None:
        dialog = front_dialog(self)
        if dialog is not None:
            bring_forward(dialog)
            return
        centre = None
        if event is not None:
            centre = self.editor.point_from_screen(event.x_root, event.y_root)
        self._look_up(
            lambda found: self._take_dropped(paths, found, centre), _sorted_drop, paths
        )

    def _look_up(self, take, task, *args) -> None:
        """Files and the clipboard may be slow. What they turn out to hold goes to
        `take`, or nowhere if another PDF has been opened meanwhile.

        A picture that has just come is the selected one. So it waits while
        something is being done to another: a drag, an open menu or dialog.
        """
        document = self.editor.pdf_path

        def found(result) -> None:
            if self.editor.pdf_path is not document:
                return
            if self.editor.dragging or self._occupied() or self.theme.menu:
                self.after(50, found, result)
            else:
                take(result)

        self.editor.worker.run(task, *args, done=found, lane=CLIPBOARD)

    def _take_dropped(self, paths, found, centre) -> None:
        pdf, images, trouble = found
        if pdf:
            self._leave(lambda: self._open(pdf) and self._add_pictures(images, trouble))
        elif not images and not trouble:
            tell(self, "Не тот файл", describe_drop(paths, "PDF или картинку"))
        elif not self.editor.pdf_path:
            tell(self, "Сначала PDF", "Сначала откройте или перетащите PDF.")
        else:
            self._add_pictures(images, trouble, centre)

    def pick_image(self, centre=None) -> None:
        chosen = self._choose(
            filedialog.askopenfilename, title="Выберите картинку", filetypes=IMAGE_TYPES
        )
        if chosen:
            self._look_up(
                lambda found: self._add_pictures(*found, centre),
                _looked_into, [Path(chosen)],
            )

    def _add_pictures(self, pictures, trouble: str, centre=None) -> None:
        for picture in pictures:
            self.editor.add_image(picture, centre=centre)
            centre = None  # only the first one lands under the cursor
        if trouble:
            tell(self, "Не открылась картинка", trouble, "error")

    def _report_unreadable(self, picture: Picture, error: Exception) -> None:
        name = f"{Path(picture.name).name}: " if picture.name else ""
        tell(self, "Не открылась картинка", f"{name}{plain(error)}", "error")

    def _switch_background(self) -> None:
        """The row of the menu; the check box switches the variable itself."""
        self.drop_background.set(not self.drop_background.get())
        self.apply_background_choice()

    def apply_background_choice(self) -> None:
        item = self.editor.selected
        if item is None:
            return
        wanted = self.drop_background.get()
        actual = self.editor.set_background_dropped(item, wanted)
        if wanted and not actual:
            self._report_no_background()

    def _report_no_background(self) -> None:
        selected = self.editor.selected  # it may be about another picture
        self.drop_background.set(selected is not None and selected.background_dropped)
        tell(
            self, "Фон не однотонный",
            "У этой картинки нет ровного фона по краям – убирать нечего.",
        )

    def delete(self) -> None:
        self.editor.delete_selected()

    def ask_angle(self) -> None:
        self.editor.finish_crop()
        if self.editor.selected is not None:
            self.angle_dialog = AngleDialog(self, self.editor)

    def copy(self) -> None:
        """At once for this window, a little later for other programs."""
        copied = self.editor.copy_selected()
        if copied is None:
            return
        self._copies += 1
        number, worker = self._copies, self.editor.worker
        since = self._copied_at = clipboard.sequence()

        def put(data) -> None:
            if number == self._copies:  # nothing newer has been copied
                self._putting = True
                worker.run(clipboard.put, data, since, done=placed, lane=CLIPBOARD)

        def placed(state: int | None) -> None:
            self._putting = False
            if state is not None:
                self._copied_at = state

        worker.run(lambda: clipboard.encoded(copied.look()), done=put)

    def cut(self) -> None:
        self.copy()
        self.delete()

    def paste(self, centre=None) -> None:
        """Paste whatever was copied last, here or in another program.

        Our own copy keeps its size, angle and background; the clipboard only
        has its pixels.
        """
        if self.editor.copied is not None and clipboard.sequence() == self._copied_at:
            self.editor.paste_copy(centre)
        elif self._putting:  # whose picture is there will be known in a moment
            self._look_up(lambda _nothing: self.paste(centre), lambda: None)
        else:
            self._look_up(lambda found: self._take_pasted(*found, centre), _on_clipboard)

    def _take_pasted(self, pictures, trouble: str, centre) -> None:
        if pictures or trouble:
            self._add_pictures(pictures, trouble, centre)
        elif self.editor.paste_copy(centre) is None:
            tell(
                self, "Нет картинки",
                "В буфере обмена нет картинки. Скопируйте картинку, снимок "
                "экрана или файл с картинкой.",
            )


def build_ui(container: tk.Misc, *args) -> MainView:
    """Fill a window. Split out so tests can reuse one Tk."""
    view = MainView(container, *args)
    view.pack(fill="both", expand=True)
    return view


def build_window(exe: Path | None = None) -> tk.Tk:
    root, _drops = dnd.make_root()
    root.title("PDF Tools")
    theme = theme_for(root)
    theme.set_icon(root)
    px = theme.px
    width = min(px(1040), root.winfo_screenwidth() - 40)
    height = min(px(760), root.winfo_screenheight() - 100)
    root.geometry(f"{width}x{height}")
    root.view = view = build_ui(root, Settings(), exe, install.Copies(exe) if exe else None)
    root.minsize(min(view.narrowest(), width), min(px(520), height))
    root.protocol("WM_DELETE_WINDOW", view.close)
    return root


def _report_for_duty(root: tk.Tk, answer: Path, document: str) -> bool:
    """Started by the old version, which is waiting to hear that all is well: the
    window is drawn, and so is the document. An error ends this program, then the
    old one goes on. It has the last word: False if it has given up already.
    """
    errors = []
    # Tk only prints what goes wrong while it draws.
    root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)
    view = root.view
    view.updates.just_updated = True
    root.update()
    if document and Path(document).is_file():
        view.show_pdf(document)
        root.update()
    del root.report_callback_exception
    if errors:
        raise errors[0]
    if not install.claim(answer):
        return False
    root.lift()
    root.focus_force()
    view.updates.welcome_back()
    view.updates.start()
    return True


def main(argv: list[str] | None = None) -> None:
    argv = argv or []
    exe = install.running_exe()
    if exe is not None:
        install.heal(exe)
        if install.set_aside(exe):
            exe = None
    _enable_crisp_text()
    root = build_window(exe)
    if argv[:1] == [install.AFTER_UPDATE] and len(argv) == 3:
        if not _report_for_duty(root, Path(argv[1]), argv[2]):
            root.destroy()
            return
    else:
        root.view.updates.start()
    root.mainloop()


if __name__ == "__main__":
    main(sys.argv[1:])
