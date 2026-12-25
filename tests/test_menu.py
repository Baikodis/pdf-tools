"""The pop-up menu: opens, closes and obeys the mouse and the keys like a system one."""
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

from app import glyphs, menu as menu_module  # noqa: E402
from app.menu import LINE, Hint, PopupMenu, Row, Tools, hint, placed  # noqa: E402
from app.theme import theme_for  # noqa: E402


class Bench:
    """A window with a sheet, a button and a menu that writes down what it did."""

    def __init__(self) -> None:
        self.done: list[str] = []
        self.can_paste = False
        self.ticked = True
        self.top = top = tk.Toplevel(_root)
        top.geometry("700x600+60+40")
        self.sheet = tk.Canvas(top, width=600, height=500, takefocus=True)
        self.sheet.pack()
        self.button = ttk.Button(top, text="Масштаб")
        self.button.pack()

        def row(label, **options):
            return Row(label, lambda: self.done.append((label, self.menu.shown)), **options)

        self.menu = PopupMenu(top, [
            Tools([row("Влево", icon="rotate-left"), row("Вправо", icon="rotate-right"),
                   row("Зеркально", icon="mirror", enabled=False),
                   row("Вверх ногами", icon="mirror-down")]),
            LINE,
            row("Обрезать", icon="crop"),
            row("Без фона", icon="no-background", checked=lambda: self.ticked),
            LINE,
            row("Вставить", key="Ctrl+V", icon="paste", enabled=lambda: self.can_paste),
            row("Удалить", key="Delete", icon="delete"),
        ])
        top.update()
        top.focus_force()
        self.sheet.focus_set()
        top.update()

    def open(self, x=200, y=120, **options):
        self.menu.popup(self.top.winfo_rootx() + x, self.top.winfo_rooty() + y, **options)
        self.top.update()
        assert self.menu.shown
        return self.menu

    def keys(self, *names):
        for name in names:
            self.top.focus_get().event_generate(f"<KeyPress-{name}>")
            self.top.update()

    def mouse(self, sequence, label=None, x=None, y=None):
        """An event over a row, or at a place of the menu window."""
        canvas = self.menu.window.canvas
        if label is not None:
            left, top, right, bottom = self.menu.box(label)
            x = (left + right) // 2 - canvas.winfo_rootx()
            y = (top + bottom) // 2 - canvas.winfo_rooty()
        canvas.event_generate(sequence, x=x, y=y, rootx=canvas.winfo_rootx() + x,
                              rooty=canvas.winfo_rooty() + y)
        self.top.update()

    def click(self, label, button=1):
        self.mouse(f"<ButtonPress-{button}>", label)
        self.mouse(f"<ButtonRelease-{button}>", label)


@pytest.fixture
def bench():
    built = Bench()
    yield built
    built.menu.close()
    built.top.destroy()
    _root.update()


def wait(ms):
    done = tk.BooleanVar(_root, value=False)
    _root.after(ms, lambda: done.set(True))
    _root.wait_variable(done)


# ---- choosing --------------------------------------------------------


@pytest.mark.parametrize("button", [1, 3])
def test_click_closes_the_menu_and_only_then_runs_the_command(bench, button):
    bench.open()
    bench.click("Обрезать", button)
    assert bench.done == [("Обрезать", False)]
    assert not bench.menu.window.winfo_ismapped()


def test_the_row_the_mouse_comes_in_over_is_highlighted_at_once(bench):
    bench.open()
    bench.mouse("<Enter>", "Обрезать")
    assert bench.menu.current == "Обрезать"


def test_release_of_the_button_that_opened_the_menu_chooses_nothing(bench):
    bench.open()
    bench.mouse("<ButtonRelease-3>", "Обрезать")
    assert bench.menu.shown and bench.done == []


def test_press_can_slide_to_another_row_or_out_of_the_menu(bench):
    bench.open()
    bench.mouse("<ButtonPress-1>", "Обрезать")
    bench.mouse("<ButtonRelease-1>", "Удалить")
    assert bench.done == [("Удалить", False)]
    bench.open()
    bench.mouse("<ButtonPress-1>", "Обрезать")
    bench.mouse("<ButtonRelease-1>", x=-40, y=30)
    assert bench.menu.shown and len(bench.done) == 1


def test_unavailable_row_does_not_answer_until_it_becomes_available(bench):
    bench.open()
    bench.click("Вставить")
    assert bench.menu.shown and bench.done == []
    bench.menu.invoke("Вставить")
    assert bench.done == []
    bench.menu.close()
    bench.can_paste = True
    bench.open()
    bench.click("Вставить")
    assert bench.done == [("Вставить", False)]


def test_invoke_works_without_showing_and_names_a_mistake(bench):
    bench.menu.invoke("Вправо")
    assert bench.done == [("Вправо", False)]
    with pytest.raises(ValueError):
        bench.menu.invoke("Нет такой")


def test_command_that_closes_the_window_leaves_no_trace():
    bench = Bench()
    bench.menu.rows.append(Row("Закрыть", bench.top.destroy))
    bench.open()
    bench.click("Закрыть")
    assert theme_for(_root).menu is None


def test_mouse_highlights_rows_but_not_dead_ones(bench):
    bench.open()
    bench.mouse("<Motion>", "Обрезать")
    assert bench.menu.current == "Обрезать"
    bench.mouse("<Motion>", "Вставить")
    assert bench.menu.current is None
    bench.mouse("<Motion>", "Влево")
    assert bench.menu.current == "Влево"


# ---- closing ---------------------------------------------------------


@pytest.mark.parametrize("key", ["Escape", "F10", "Alt_L"])
def test_keys_that_close(bench, key):
    bench.open()
    bench.keys(key)
    assert not bench.menu.shown and bench.done == []


def test_click_elsewhere_closes_and_does_its_own_work(bench):
    pressed = []
    bench.sheet.bind("<Button-1>", lambda e: pressed.append(e.x))
    bench.open()
    bench.sheet.event_generate("<ButtonPress-1>", x=15, y=20)
    assert not bench.menu.shown and pressed == [15]
    assert menu_module._TAG not in bench.sheet.bindtags()


def test_right_click_elsewhere_moves_the_menu_there(bench):
    bench.sheet.bind(
        "<ButtonRelease-3>", lambda e: bench.menu.popup(e.x_root, e.y_root))
    seen = []
    for x in (100, 180):
        bench.sheet.event_generate("<ButtonPress-3>", x=x, y=60)
        assert not bench.menu.shown
        bench.sheet.event_generate("<ButtonRelease-3>", x=x, y=60,
                                   rootx=bench.sheet.winfo_rootx() + x, rooty=200)
        bench.top.update()
        assert bench.menu.shown
        seen.append(bench.menu.window.winfo_rootx())
    assert seen[1] - seen[0] == 80


def test_right_press_may_open_it_again_as_well(bench):
    bench.sheet.bind("<ButtonPress-3>", lambda e: bench.menu.popup(300, 200))
    for _ in range(2):
        bench.sheet.event_generate("<ButtonPress-3>", x=5, y=5)
        bench.top.update()
        assert bench.menu.shown


def test_button_that_opened_it_closes_it(bench):
    bench.button.configure(command=lambda: bench.menu.popup(300, 500, above=True))

    def click():
        bench.button.event_generate("<Enter>")
        bench.button.event_generate("<ButtonPress-1>", x=5, y=5)
        bench.button.event_generate("<ButtonRelease-1>", x=5, y=5)
        bench.top.update()

    states = []
    for _ in range(4):
        click()
        states.append(bench.menu.shown)
    assert states == [True, False, True, False]


@pytest.mark.parametrize("change", [
    lambda top: top.geometry("+90+70"), lambda top: top.geometry("640x560"),
    lambda top: top.withdraw(), lambda top: top.destroy()])
def test_moving_hiding_or_closing_the_window_closes_it(bench, change):
    bench.open()
    change(bench.top)
    _root.update()
    assert not bench.menu.shown
    assert theme_for(_root).menu is None


def test_losing_the_focus_closes_it(bench):
    bench.open()
    # Without a window manager the focus is taken from Tk by giving it to nobody.
    display = pytest.importorskip("Xlib.display").Display()
    display.set_input_focus(display.screen().root, 0, 0)
    display.sync()
    for _ in range(50):
        if not bench.menu.shown:
            break
        wait(10)
    assert not bench.menu.shown


def test_focus_moving_inside_the_window_does_not_close_it(bench):
    bench.top.focus_set()
    bench.top.update()
    bench.open()
    bench.sheet.focus_set()
    bench.top.update()
    wait(30)
    assert bench.menu.shown


def test_opening_another_menu_closes_the_first(bench):
    other = PopupMenu(bench.top, [Row("Лист целиком", lambda: None)], width=200)
    bench.open()
    other.popup(400, 300)
    bench.top.update()
    assert other.shown and not bench.menu.shown
    other.close()


# ---- the focus and the rest of the program ---------------------------


def test_focus_never_leaves_its_place(bench):
    assert bench.top.focus_get() is bench.sheet
    bench.open()
    assert bench.top.focus_get() is bench.sheet
    bench.keys("Down", "Return")
    assert bench.done and bench.top.focus_get() is bench.sheet


def test_focus_comes_back_even_if_the_menu_was_given_it(bench):
    bench.open()
    bench.menu.window.focus_force()
    bench.top.update()
    wait(30)
    assert bench.menu.shown
    bench.menu.window.event_generate("<KeyPress-Down>")
    assert bench.menu.current == "Влево"
    bench.menu.window.event_generate("<KeyPress-Escape>")
    bench.top.update()
    assert not bench.menu.shown and bench.top.focus_get() is bench.sheet


def test_keys_and_wheel_do_not_reach_the_window_while_it_is_open(bench):
    heard = []
    bench.top.bind("<KeyPress>", lambda e: heard.append(e.keysym))
    bench.sheet.bind("<Motion>", lambda e: heard.append("motion"))
    bench.sheet.bind("<MouseWheel>", lambda e: heard.append("wheel"))
    bench.open()
    bench.keys("Delete", "Left", "c")
    bench.sheet.event_generate("<Motion>", x=3, y=3)
    bench.sheet.event_generate("<MouseWheel>", delta=120)
    assert heard == [] and bench.menu.shown
    bench.keys("Escape")
    assert heard == []
    bench.keys("Delete")
    bench.sheet.event_generate("<Motion>", x=4, y=3)
    assert heard == ["Delete", "motion"]


# ---- the keyboard ----------------------------------------------------


def test_arrows_go_round_and_skip_lines_and_dead_rows(bench):
    bench.open()
    walked = []
    for _ in range(5):
        bench.keys("Down")
        walked.append(bench.menu.current)
    assert walked == ["Влево", "Обрезать", "Без фона", "Удалить", "Влево"]
    bench.keys("Up")
    assert bench.menu.current == "Удалить"
    bench.keys("Up")
    assert bench.menu.current == "Без фона"


def test_up_starts_from_the_end_and_home_and_end_jump(bench):
    bench.open()
    bench.keys("Up")
    assert bench.menu.current == "Удалить"
    bench.keys("Home")
    assert bench.menu.current == "Влево"
    bench.keys("End")
    assert bench.menu.current == "Удалить"


def test_sideways_in_the_strip_of_icons_only(bench):
    bench.open()
    bench.keys("Down")
    walked = []
    for _ in range(3):
        bench.keys("Right")
        walked.append(bench.menu.current)
    assert walked == ["Вправо", "Вверх ногами", "Влево"]
    bench.keys("Left")
    assert bench.menu.current == "Вверх ногами"
    bench.keys("Down", "Left")
    assert bench.menu.current == "Обрезать"


@pytest.mark.parametrize("key", ["Return", "space", "KP_Enter"])
def test_enter_and_space_choose(bench, key):
    bench.open()
    bench.keys(key)
    assert bench.menu.shown and bench.done == []  # nothing is highlighted yet
    bench.keys("End", key)
    assert bench.done == [("Удалить", False)]


# ---- place and look --------------------------------------------------


@pytest.mark.parametrize("point, area, above, expected", [
    ((100, 100), (0, 0, 1280, 860), False, (100, 100)),
    ((1200, 100), (0, 0, 1280, 860), False, (928, 100)),  # turned to the left
    ((100, 700), (0, 0, 1280, 860), False, (100, 300)),  # and upwards
    ((1270, 850), (0, 0, 1280, 860), False, (998, 450)),
    ((-300, 1000), (-1920, -200, 0, 880), False, (-300, 480)),  # monitor on the left
    ((-100, -150), (-1920, -200, 0, 880), False, (-372, -150)),
    ((100, 850), (0, 0, 1280, 860), True, (100, 450)),
    ((100, 300), (0, 0, 1280, 860), True, (100, 300)),  # no room above
    ((100, 200), (0, 0, 1280, 500), False, (100, 100)),  # no room either way
    ((10, 10), (0, 0, 1280, 300), False, (10, 0)),  # taller than the screen
])
def test_menu_stays_on_the_monitor(point, area, above, expected):
    assert placed(*point, 272, 400, area, above) == expected


def test_window_is_turned_over_at_the_corner_of_the_screen(bench):
    right, bottom = bench.top.winfo_screenwidth(), bench.top.winfo_screenheight()
    bench.menu.popup(right - 5, bottom - 5)
    bench.top.update()
    window = bench.menu.window
    assert window.winfo_rootx() + window.winfo_width() == right - 5
    assert window.winfo_rooty() + window.winfo_height() == bottom - 5


def test_above_puts_the_lower_edge_at_the_point(bench):
    window = bench.open(y=500, above=True).window
    assert window.winfo_rooty() + window.winfo_height() == bench.top.winfo_rooty() + 500


def test_sizes(bench):
    px = theme_for(_root).px
    menu = bench.open()
    left, top, right, bottom = menu.box("Обрезать")
    assert menu.window.winfo_width() >= px(272)
    assert bottom - top == px(32)
    assert left - menu.window.winfo_rootx() == px(4)
    tools = [menu.box(name) for name in ("Влево", "Вправо", "Зеркально", "Вверх ногами")]
    widths = [box[2] - box[0] for box in tools]
    assert max(widths) - min(widths) <= 1 and tools[0][0] == left and tools[3][2] == right


def test_long_label_widens_the_menu(bench):
    menu = PopupMenu(bench.top, [Row("Очень длинное название действия с картинкой",
                                     lambda: None, "Ctrl+Shift+X")], width=100)
    menu.popup(200, 200)
    bench.top.update()
    canvas = menu.window.canvas
    label, key = (canvas.bbox(item) for item in canvas.find_all()
                  if canvas.type(item) == "text")
    assert label[2] < key[0] and key[2] < canvas.winfo_width()
    menu.close()


def test_tick_follows_the_choice(bench):
    def look():
        cell = next(c for c in bench.menu._cells if c.row.label == "Без фона")
        return bench.menu.window.canvas.itemcget(cell.icon, "image")

    bench.open()
    ticked = look()
    bench.menu.close()
    bench.ticked = False
    bench.open()
    assert look() != ticked


def test_every_icon_leaves_a_picture_inside_its_square():
    looks = {name: glyphs.draw(name, 32, 3) for name in glyphs.DRAW}
    assert all(look.getbbox() for look in looks.values())
    assert len({look.tobytes() for look in looks.values()}) == len(looks)
    for name, look in looks.items():
        if name not in ("info", "error"):  # full circles
            edges = [look.crop(box).getextrema()[1] for box in (
                (0, 0, 32, 1), (0, 31, 32, 32), (0, 0, 1, 32), (31, 0, 32, 32))]
            assert max(edges) < 200, f"{name} срезан краем"


# ---- hints -----------------------------------------------------------


def test_icon_of_the_strip_is_explained_after_a_pause(bench):
    bench.open()
    bench.mouse("<Motion>", "Вправо")
    tip = bench.menu._hint
    assert not tip.shown
    wait(menu_module.HINT_DELAY + 80)
    assert tip.shown
    canvas = tip.window.canvas
    texts = [canvas.itemcget(i, "text") for i in canvas.find_all() if canvas.type(i) == "text"]
    assert texts == ["Вправо"]
    bench.mouse("<Motion>", "Обрезать")
    assert not tip.shown
    bench.mouse("<Motion>", "Вправо")
    bench.keys("Escape")
    wait(menu_module.HINT_DELAY + 80)
    assert not tip.shown


def test_hint_of_a_button_goes_away_with_the_mouse(bench):
    tip = hint(bench.button, "Повернуть лист")
    assert isinstance(tip, Hint)
    bench.button.event_generate("<Enter>")
    wait(menu_module.HINT_DELAY + 80)
    assert tip.shown
    bench.button.event_generate("<Leave>")
    assert not tip.shown


def test_the_window_is_ready_before_the_first_opening(bench):
    """Drawing the icons takes longer than an opening may."""
    asked = []
    menu = PopupMenu(bench.top, [
        Row("Обрезать", print, icon="crop", enabled=lambda: asked.append(1) or True)])
    bench.top.after(menu_module.READY_DELAY + 50, bench.top.quit)
    bench.top.mainloop()
    assert menu.window is not None and menu.window.state() == "withdrawn"
    assert not asked, "the state of the rows is asked about at the opening"


def test_a_menu_whose_window_is_gone_is_not_prepared(bench):
    errors = []
    _root.report_callback_exception = lambda *error: errors.append(error)
    _root.createcommand("bgerror", errors.append)  # what Tcl itself complains of
    top = tk.Toplevel(_root)
    menu = PopupMenu(top, [Row("Раз", print)])
    top.destroy()
    _root.after(menu_module.READY_DELAY + 50, _root.quit)
    _root.mainloop()
    del _root.report_callback_exception
    _root.deletecommand("bgerror")
    assert not errors and menu.window is None
