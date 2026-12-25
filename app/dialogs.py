"""Small windows shown over the main one."""
from __future__ import annotations

import sys
import tkinter as tk
from tkinter import ttk

from .keys import key_name
from .menu import LINE, PopupMenu, Row, hint  # noqa: F401 - hint is part of the kit
from .theme import ACCENT, BAR, ERROR, theme_for


def front_dialog(widget: tk.Misc) -> Dialog | None:
    """The dialog that holds the input of the program, if there is one."""
    dialogs = theme_for(widget).dialogs
    return dialogs[-1] if dialogs else None


def bring_forward(dialog: Dialog) -> None:
    """Remind of a dialog that still waits for an answer."""
    _restore(dialog.master.winfo_toplevel())
    dialog.lift()
    (dialog.focus_lastfor() or dialog).focus_force()


def _restore(window: tk.Misc) -> None:
    """A dialog of a minimised window would not be seen either."""
    while isinstance(window, Dialog):
        window = window.master.winfo_toplevel()
    if window.wm_state() == "iconic":
        window.wm_deiconify()


def show_over(dialog: Dialog, parent: tk.Misc,
              clear: tuple[float, float, float, float] | None = None,
              focus: tk.Misc | None = None) -> None:
    """Place a withdrawn window over `parent` and keep the input in it, at first
    in the field `focus`.

    `clear` is a part of the screen it should not cover, if there is room.
    """
    theme = theme_for(dialog)
    if theme.menu is not None:
        theme.menu.close()
    theme.dialogs.append(dialog)
    _restore(parent)
    dialog.update_idletasks()
    left, width = parent.winfo_rootx(), parent.winfo_width()
    x = left + (width - dialog.winfo_reqwidth()) // 2
    y = parent.winfo_rooty() + (parent.winfo_height() - dialog.winfo_reqheight()) // 3
    if clear:
        gap = theme.px(24)
        needed = dialog.winfo_reqwidth() + gap
        if left + width - clear[2] >= needed:
            x = round(clear[2]) + gap
        elif clear[0] - left >= needed:
            x = round(clear[0]) - needed
    dialog.geometry(f"+{max(x, 0)}+{max(y, 0)}")
    dialog.transient(parent)
    dialog.deiconify()
    try:
        dialog.wait_visibility()
        dialog.grab_set()
        (focus or dialog).focus_set()
    except tk.TclError:
        pass  # closed before it appeared


class Dialog(tk.Toplevel):
    """White contents, a grey strip with the buttons under them.

    Descendants fill `body`, call `add_button` and at last `show_over`. Enter
    presses the focused button or else accepts, Esc and the cross cancel. The one
    in front is answered first: a cross below it only brings it forward.
    """

    def __init__(self, master: tk.Misc, title: str) -> None:
        super().__init__(master, background=BAR)
        self.withdraw()  # no flicker while it is being filled and placed
        self.title(title)
        self.resizable(False, False)
        theme = theme_for(self)
        px = theme.px
        theme.set_icon(self)
        # A question may be asked over another dialog that holds the input.
        self._grabbed, self._focused = self.grab_current(), master.focus_get()

        self.body = ttk.Frame(self, padding=px(24))
        self.body.pack(fill="both", expand=True)
        rule = ttk.Frame(self, style="Rule.TFrame", height=max(int(theme.scale), 1))
        rule.pack(fill="x")
        foot = ttk.Frame(self, style="Foot.TFrame", padding=(px(24), px(16)))
        self._strip = rule, foot
        foot.pack(fill="x")
        self._aside = ttk.Frame(foot, style="Foot.TFrame")
        self._aside.pack(side="left")
        self._actions = ttk.Frame(foot, style="Foot.TFrame")
        self._actions.pack(side="right", padx=(px(24), 0))

        for sequence in ("<Return>", "<KP_Enter>"):
            self.bind(sequence, self._enter)
        self.bind("<Escape>", lambda _e: self.cancel())
        self.protocol("WM_DELETE_WINDOW", self._cross)

    def add_button(self, text: str, command, primary: bool = False,
                   aside: bool = False) -> ttk.Button:
        """From left to right; `aside` puts it at the other end of the strip."""
        parent = self._aside if aside else self._actions
        gap = theme_for(self).px(8) if parent.winfo_children() else 0
        button = ttk.Button(parent, text=text, command=command,
                            style="FootPrimary.TButton" if primary else "Foot.TButton")
        button.pack(side="left", padx=(gap, 0))
        return button

    def without_buttons(self) -> None:
        for part in self._strip:
            part.pack_forget()

    def _enter(self, _event) -> None:
        focused = self.focus_get()
        if isinstance(focused, ttk.Button):
            focused.invoke()
        else:
            self.accept()

    def _cross(self) -> None:
        front = front_dialog(self)
        if front in (None, self):
            self.cancel()
        else:
            bring_forward(front)

    def accept(self) -> None:
        self.destroy()

    def cancel(self) -> None:
        self.destroy()

    def destroy(self) -> None:
        dialogs = theme_for(self).dialogs
        if self in dialogs:
            dialogs.remove(self)
        super().destroy()
        try:
            if self._grabbed is not None and self._grabbed.winfo_exists():
                self._grabbed.grab_set()
            if self._focused is not None and self._focused.winfo_exists():
                self._focused.focus_set()
        except tk.TclError:
            pass  # the whole program is closing


class _Message(Dialog):
    """A heading and a few lines; `answer` is the button that was pressed."""

    def __init__(self, parent: tk.Misc, heading: str, text: str, icon: str = "") -> None:
        super().__init__(parent, "PDF Tools")
        theme = theme_for(self)
        px = theme.px
        self.answer: str | None = None
        self._default: str | None = None
        room, left = px(392), 0
        if icon:
            look = theme.glyph(icon, ERROR if icon == "error" else ACCENT, 24)
            left = look.width() + px(12)
            ttk.Label(self.body, image=look).grid(row=0, column=0, sticky="n", padx=(0, px(12)))
        self.body.columnconfigure(1, minsize=room - left)
        ttk.Label(self.body, text=heading, style="Heading.TLabel", wraplength=room - left
                  ).grid(row=0, column=1, sticky="w")
        ttk.Label(self.body, text=text, wraplength=room - left
                  ).grid(row=1, column=1, sticky="w", pady=(px(8), 0))

    def offer(self, text: str, answer: str | None, primary: bool = False) -> None:
        def choose() -> None:
            self.answer = answer
            self.destroy()

        if primary:
            self._default = answer
        self.add_button(text, choose, primary)

    def accept(self) -> None:
        self.answer = self._default
        self.destroy()

    def ask(self, parent: tk.Misc) -> str | None:
        show_over(self, parent.winfo_toplevel())
        try:
            self.wait_window()
        except tk.TclError:
            pass  # closed before it appeared, with the window under it
        return self.answer


def ask_save(parent: tk.Misc, name: str) -> str | None:
    """"save", "discard" or None, when the user would rather stay."""
    parent = front_dialog(parent) or parent
    if len(name) > 40:  # both the beginning and the end tell files apart
        name = f"{name[:20]}…{name[-19:]}"
    question = _Message(parent, "Сохранить изменения?",
                        f"В {name} есть несохранённые повороты и картинки.")
    question.offer("Сохранить", "save", primary=True)
    question.offer("Не сохранять", "discard")
    question.offer("Отмена", None)
    return question.ask(parent)


def tell(parent: tk.Misc, title: str, text: str, kind: str = "info") -> None:
    """A message with one button; `kind` is "info" or "error". It may come by
    itself and stands over the dialog that is open by then."""
    parent = front_dialog(parent) or parent
    message = _Message(parent, title, text, icon=kind)
    message.offer("Понятно", None, primary=True)
    message.ask(parent)


def editing(event: tk.Event) -> str | None:
    """What a key pressed with Ctrl means in a text field, unless Tk does it by
    itself: it knows these keys by their Latin letters only."""
    if event.keysym.isascii() and len(event.keysym) == 1:
        return None
    return {
        "x": "<<Cut>>", "c": "<<Copy>>", "v": "<<Paste>>", "a": "<<SelectAll>>",
    }.get(key_name(event.keysym, event.keycode, sys.platform == "win32"))


def field_menu(entry: ttk.Entry) -> PopupMenu:
    """The menu of the right button in a text field."""
    def ready(states: tuple[str, ...]) -> bool:
        return not entry.instate(["disabled"]) and not any(
            entry.instate([state]) for state in states)

    def selected() -> bool:
        return bool(entry.selection_present())

    def may_paste() -> bool:
        try:
            return ready(("readonly",)) and bool(entry.clipboard_get())
        except tk.TclError:
            return False  # empty, or not a text

    def send(event: str):
        return lambda: entry.event_generate(event)

    menu = PopupMenu(entry, [
        Row("Вырезать", send("<<Cut>>"), "Ctrl+X", "cut",
            enabled=lambda: ready(("readonly",)) and selected()),
        Row("Копировать", send("<<Copy>>"), "Ctrl+C", "copy",
            enabled=lambda: ready(()) and selected()),
        Row("Вставить", send("<<Paste>>"), "Ctrl+V", "paste", enabled=may_paste),
        LINE,
        Row("Выделить всё", send("<<SelectAll>>"), "Ctrl+A",
            enabled=lambda: ready(()) and bool(entry.get())),
    ], width=232)

    def show(event: tk.Event) -> None:
        if ready(()):
            entry.focus_set()
        menu.popup(event.x_root, event.y_root)

    def by_key(event: tk.Event) -> str | None:
        if (action := editing(event)) is None:
            return None
        entry.event_generate(action)
        return "break"

    entry.bind("<ButtonRelease-3>", show)
    entry.bind("<Control-KeyPress>", by_key)
    return menu


class AngleDialog(Dialog):
    """Types the exact tilt of the selected picture; the page shows it at once."""

    HELP = "Против часовой – со знаком минус"
    WRONG = "Нужно число, например 12,5"

    def __init__(self, master: tk.Misc, editor) -> None:
        super().__init__(master, "Угол поворота")
        self.editor = editor
        self.before: float = editor.selected.angle

        px = theme_for(self).px
        row = ttk.Frame(self.body)
        row.pack(anchor="w")
        self.text = tk.StringVar(self, value=f"{self.before:g}".replace(".", ","))
        box = ttk.Frame(row, width=px(88), height=px(32))
        box.pack_propagate(False)
        box.pack(side="left")
        self.entry = ttk.Entry(box, textvariable=self.text, justify="right")
        self.entry.pack(fill="both", expand=True)
        self.entry_menu = field_menu(self.entry)
        ttk.Label(row, text="° по часовой стрелке").pack(side="left", padx=(px(8), 0))
        self.note = ttk.Label(self.body, text=self.HELP, style="Small.TLabel")
        self.note.pack(anchor="w", pady=(px(6), 0))

        self.add_button("Сбросить", lambda: self.text.set("0"), aside=True)
        self.ok_button = self.add_button("Готово", self.accept, primary=True)
        self.add_button("Отмена", self.cancel)

        self.text.trace_add("write", lambda *_: self._preview())
        self.entry.select_range(0, "end")
        show_over(self, master.winfo_toplevel(), clear=self._around_picture(),
                  focus=self.entry)

    def _around_picture(self) -> tuple[float, float, float, float]:
        """The circle the picture turns in, on screen."""
        spots = self.editor.handles(self.editor.selected).values()
        canvas = self.editor.canvas
        xs, ys = zip(*spots)
        x, y = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        reach = max(max(xs) - min(xs), max(ys) - min(ys)) / 2
        x, y = x + canvas.winfo_rootx(), y + canvas.winfo_rooty()
        return x - reach, y - reach, x + reach, y + reach

    def angle(self) -> float | None:
        typed = self.text.get().strip().rstrip("°").replace(",", ".").replace("−", "-")
        try:
            value = float(typed)
        except ValueError:
            return None
        return value if abs(value) <= 3600 else None  # also turns away nan and inf

    def _preview(self) -> None:
        angle = self.angle()
        wrong = angle is None and bool(self.text.get().strip())
        self.entry.state(["invalid" if wrong else "!invalid"])
        self.note.configure(text=self.WRONG if wrong else self.HELP,
                            style="Error.TLabel" if wrong else "Small.TLabel")
        self.ok_button.configure(state="disabled" if angle is None else "normal")
        if angle is not None:
            self.editor.preview_angle(angle)

    def accept(self) -> None:
        angle = self.angle()
        if angle is None:
            return
        self.editor.preview_angle(self.before)  # so that undo leads back to it
        self.editor.tilt_selected(angle)
        self.destroy()

    def cancel(self) -> None:
        self.editor.preview_angle(self.before)
        self.destroy()
