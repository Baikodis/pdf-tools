"""Questions, messages, the angle window and the menu of a text field."""
import sys
import tkinter as tk
from pathlib import Path
from tkinter import ttk

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    _root = tk.Tk()
except tk.TclError:  # pragma: no cover
    pytest.skip("нет дисплея для Tk", allow_module_level=True)

from app.dialogs import (  # noqa: E402
    AngleDialog, Dialog, ask_save, field_menu, front_dialog, show_over, tell)
from app.menu import PopupMenu, Row  # noqa: E402

_root.geometry("900x700+20+20")


def _all(widget, kind):
    found = [widget] if isinstance(widget, kind) else []
    for child in widget.winfo_children():
        found += _all(child, kind)
    return found


def _button(dialog, text):
    return next(b for b in _all(dialog, ttk.Button) if b.cget("text") == text)


def _during(act):
    """Do `act(dialog)` once a modal window is on the screen."""
    def look():
        opened = [w for w in _all(_root, Dialog) if w.winfo_viewable()]
        if not opened:
            _root.after(10, look)
            return
        opened[-1].focus_force()
        opened[-1].update()
        try:
            act(opened[-1])
        finally:
            if opened[-1].winfo_exists() and opened[-1].answer is None:
                opened[-1].after(300, lambda: opened[-1].winfo_exists() and opened[-1].destroy())

    _root.after(10, look)


def _press(*keys):
    def act(dialog):
        for key in keys:
            (dialog.focus_get() or dialog).event_generate(f"<{key}>")
            dialog.winfo_exists() and dialog.update()
    return act


@pytest.fixture
def screen():
    _root.deiconify()
    _root.update()
    yield _root
    for child in _root.winfo_children():
        child.destroy()
    _root.update()


@pytest.mark.parametrize("act, answer", [
    (lambda d: _button(d, "Сохранить").invoke(), "save"),
    (lambda d: _button(d, "Не сохранять").invoke(), "discard"),
    (lambda d: _button(d, "Отмена").invoke(), None),
    (_press("Return"), "save"),
    (_press("KP_Enter"), "save"),
    (_press("Escape"), None),
    (lambda d: d.tk.call(d.protocol("WM_DELETE_WINDOW")), None),
    (_press("Tab", "Return"), "save"),
    (_press("Tab", "Tab", "Return"), "discard"),  # the focused one, not the blue one
    (_press("Tab", "Tab", "space", "KeyRelease-space"), "discard"),
    (_press("Tab", "Tab", "Tab", "Return"), None),
])
def test_question_about_unsaved_changes(screen, act, answer):
    _during(act)
    assert ask_save(screen, "doc.pdf") == answer
    assert screen.grab_current() is None


def test_question_names_the_file(screen):
    texts = []
    _during(lambda d: texts.extend(str(w.cget("text")) for w in _all(d, ttk.Label)))
    ask_save(screen, "doc.pdf")
    assert "Сохранить изменения?" in texts
    assert "В doc.pdf есть несохранённые повороты и картинки." in texts


def test_question_shortens_a_long_name_in_the_middle(screen):
    texts = []
    _during(lambda d: texts.extend(str(w.cget("text")) for w in _all(d, ttk.Label)))
    ask_save(screen, "Согласие_на_обработку_данных_" * 4 + "2026-12-23.pdf")
    text = next(text for text in texts if text.startswith("В "))
    name = text.removeprefix("В ").removesuffix(" есть несохранённые повороты и картинки.")
    assert len(name) == 40 and "…" in name
    assert name.startswith("Согласие_на_обраб") and name.endswith("2026-12-23.pdf")


@pytest.mark.parametrize("kind", ["info", "error"])
@pytest.mark.parametrize("text", [
    "Коротко.",
    "Не удалось записать файл. " * 12,
    "C:\\Users\\" + "оченьдлиннаяпапкабезпробелов" * 12 + "\\doc.pdf",
])
def test_message_wraps_whatever_the_text(screen, kind, text):
    seen = {}

    def act(dialog):
        dialog.update()
        seen.update(width=dialog.winfo_width(), right=max(
            w.winfo_rootx() + w.winfo_width() - dialog.winfo_rootx()
            for w in _all(dialog, ttk.Label)))
        dialog.event_generate("<Return>")

    _during(act)
    assert tell(screen, "Не сохранилось", text, kind) is None
    px = screen._pdftools_theme.px
    assert px(420) <= seen["width"] <= px(460)
    assert seen["right"] <= seen["width"] - px(24)


def test_message_over_a_dialog_gives_the_input_back(screen):
    first = Dialog(screen, "Экспорт")
    first.add_button("Закрыть", first.cancel)
    entry = ttk.Entry(first.body)
    entry.pack()
    show_over(first, screen)
    first.focus_force()
    entry.focus_set()
    first.update()
    _during(_press("Return"))
    tell(first, "Страницы", "Такой страницы нет.", "error")
    first.update()
    assert first.grab_current() is first
    assert first.focus_lastfor() is entry  # no window manager to hand the focus back
    first.destroy()


def test_dialog_has_the_icon_of_the_program(screen):
    dialog = Dialog(screen, "Окно")
    assert "app-16" in screen._pdftools_theme.images
    dialog.destroy()


# ---- angle -----------------------------------------------------------


class Editor:
    """What the window needs of the page editor."""

    def __init__(self, master, angle=0.0):
        self.canvas = tk.Canvas(master)
        self.canvas.pack()
        self.selected = type("Item", (), {"angle": angle})()
        self.tilted = []

    def handles(self, _item):
        return {"nw": (10, 10), "se": (60, 40)}

    def preview_angle(self, angle):
        self.selected.angle = angle

    def tilt_selected(self, angle):
        self.tilted.append(angle)
        self.selected.angle = angle


def test_angle_field_has_its_size_and_shows_the_angle(screen):
    dialog = AngleDialog(screen, Editor(screen, -8.5))
    dialog.update()
    px = screen._pdftools_theme.px
    assert (dialog.entry.winfo_width(), dialog.entry.winfo_height()) == (px(88), px(32))
    assert dialog.text.get() == "-8,5"
    dialog.cancel()


def test_wrong_angle_is_explained_under_the_field(screen):
    editor = Editor(screen, 5)
    dialog = AngleDialog(screen, editor)
    dialog.text.set("12,5")
    assert editor.selected.angle == 12.5
    dialog.text.set("abc")
    assert dialog.note.cget("text") == dialog.WRONG
    assert dialog.ok_button.instate(["disabled"])
    dialog.accept()
    assert dialog.winfo_exists() and editor.tilted == []
    dialog.text.set("")
    assert dialog.note.cget("text") == dialog.HELP
    dialog.text.set("−7")
    assert dialog.ok_button.instate(["!disabled"])
    dialog.accept()
    assert editor.tilted == [-7] and not dialog.winfo_exists()


def test_enter_accepts_the_angle_and_escape_drops_it(screen):
    editor = Editor(screen, 5)
    for key, left in (("Escape", 5), ("Return", 30)):
        dialog = AngleDialog(screen, editor)
        dialog.focus_force()
        dialog.entry.focus_set()
        dialog.update()
        dialog.text.set("30")
        dialog.entry.event_generate(f"<{key}>")
        assert editor.selected.angle == left and not dialog.winfo_exists()


# ---- the menu of a field ---------------------------------------------


@pytest.fixture
def field(screen):
    entry = ttk.Entry(screen)
    entry.insert(0, "12,5")
    entry.pack()
    menu = field_menu(entry)
    screen.update()
    screen.focus_force()
    screen.update()

    def show():
        entry.event_generate("<ButtonPress-3>", x=5, y=5)
        entry.event_generate("<ButtonRelease-3>", x=5, y=5, rootx=200, rooty=200)
        screen.update()
        assert menu.shown
        return {cell.row.label for cell in menu._cells if cell.usable}

    yield entry, menu, show
    menu.close()


def test_field_menu_offers_what_makes_sense(screen, field):
    entry, menu, show = field
    screen.clipboard_clear()
    assert show() == {"Выделить всё"}
    menu.close()
    entry.select_range(0, "end")
    screen.clipboard_append("7")
    assert show() == {"Вырезать", "Копировать", "Вставить", "Выделить всё"}
    assert entry.selection_present()  # the right button leaves it alone
    menu.close()
    entry.state(["readonly"])
    assert show() == {"Копировать", "Выделить всё"}
    menu.close()
    entry.state(["!readonly", "disabled"])
    assert show() == set()


def test_field_menu_edits_the_text(screen, field):
    entry, menu, show = field
    show()
    menu.invoke("Выделить всё")
    screen.update()
    show()
    menu.invoke("Вырезать")
    screen.update()
    assert entry.get() == "" and screen.clipboard_get() == "12,5"
    entry.insert(0, "8")
    menu.invoke("Выделить всё")
    menu.invoke("Вставить")
    assert "12,5" in entry.get()
    menu.invoke("Выделить всё")
    menu.invoke("Копировать")
    assert screen.clipboard_get() == entry.get()


# ---- several at once -------------------------------------------------------------


def _open(master):
    dialog = Dialog(master, "Проба")
    ttk.Label(dialog.body, text="Слова").pack()
    show_over(dialog, master.winfo_toplevel())
    dialog.update()
    return dialog


def _cross(dialog):
    dialog.tk.call(dialog.protocol("WM_DELETE_WINDOW"))


def test_the_front_dialog_is_answered_first(screen):
    lower = _open(_root)
    upper = _open(lower)
    assert front_dialog(_root) is upper
    _cross(lower)
    assert lower.winfo_exists() and upper.winfo_exists()
    _cross(upper)
    assert front_dialog(_root) is lower and lower.grab_current() is lower
    _cross(lower)
    assert front_dialog(_root) is None and not lower.winfo_exists()


def test_a_dialog_that_failed_to_open_is_not_waited_for(screen):
    class Broken(Dialog):
        def __init__(self, master):
            super().__init__(master, "Проба")
            raise ValueError("файл удалён")

    with pytest.raises(ValueError):
        Broken(_root)
    assert front_dialog(_root) is None


def test_a_dialog_closes_the_open_menu(screen):
    menu = PopupMenu(_root, [Row("Проба", lambda: None)])
    menu.popup(100, 100)
    dialog = _open(_root)
    assert not menu.shown
    dialog.destroy()


@pytest.mark.parametrize("ask, answer", [
    (lambda top: ask_save(top, "a.pdf"), None),
    (lambda top: tell(top, "Заголовок", "Слова"), None),
])
def test_a_message_that_goes_with_its_window_is_no_answer(screen, monkeypatch, ask, answer):
    """The window is closed before the message has even appeared."""
    top = tk.Toplevel(_root)
    top.update()
    monkeypatch.setattr(Dialog, "wait_visibility", lambda _dialog: top.destroy())
    assert ask(top) is answer
    assert front_dialog(_root) is None


# ---- the icon of the .exe --------------------------------------------------------


def test_the_icon_of_the_exe_is_that_of_the_window():
    from PIL import Image, ImageChops

    from app.glyphs import app_icon

    with Image.open(Path(__file__).resolve().parents[1] / "tools" / "PDF-Tools.ico") as ico:
        assert ico.info["sizes"] == {(side, side) for side in (16, 24, 32, 48, 256)}
        for side in (16, 24, 32, 48, 256):
            stored = ico.ico.getimage((side, side)).convert("RGBA")
            assert not ImageChops.difference(stored, app_icon(side)).getbbox(alpha_only=False)
