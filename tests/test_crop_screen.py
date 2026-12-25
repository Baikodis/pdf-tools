"""Choosing by hand what part of a picture to keep, with real events of the mouse.

Places are given in pixels of the picture the way it is seen before it is tilted:
(0, 0) is its top left corner on the sheet, mirrored or not.
"""
import math
import sys
import threading
import tkinter as tk
from pathlib import Path

import pymupdf
import pytest
from PIL import Image, ImageChops, ImageDraw, ImageGrab, ImageStat

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    _session_root = tk.Tk()
    _session_root.withdraw()
except tk.TclError:  # pragma: no cover - only when no display is available
    pytest.skip("нет дисплея для Tk", allow_module_level=True)

from app import editor as editing  # noqa: E402
from app.editor import PageEditor  # noqa: E402
from app.picture import Picture  # noqa: E402
from app.theme import ACCENT, theme_for  # noqa: E402
from waiting import save, settle, wait  # noqa: E402

W, H = 400, 200
CROP = (100, 40, 340, 170)
HANDLES = ("nw", "n", "ne", "e", "se", "s", "sw", "w")
ANGLES = (0, 37, 90, -120)


@pytest.fixture
def pdf(tmp_path):
    path = tmp_path / "doc.pdf"
    with pymupdf.open() as doc:
        for _ in range(3):
            doc.new_page(width=600, height=800)
        doc.save(path)
    return path


@pytest.fixture
def editor(pdf):
    window = tk.Toplevel(_session_root)
    window.geometry("900x700+0+0")
    built = PageEditor(window)
    built.changes = 0

    def changed():
        built.changes += 1

    built._on_change = changed
    built.pack(fill="both", expand=True)
    built.bind_mouse()
    window.update()
    built.open_pdf(pdf)
    window.update()
    yield built
    window.destroy()


def _patches(size=(W, H)):
    """Every place of it looks different from its neighbours."""
    image = Image.new("RGB", size)
    for x in range(0, size[0], 40):
        for y in range(0, size[1], 40):
            colour = (x * 110 // size[0], y * 110 // size[1], 0)
            if (x + y) // 40 % 2:  # light ones between them: a shift shows at once
                colour = tuple(255 - c for c in colour)
            image.paste(colour, (x, y, x + 40, y + 40))
    return image


def _put(editor, image=None, angle=0, flipped=False, crop=None, drop=False,
         centre=(300, 400)):
    """A picture on the sheet, and the box all of it takes there."""
    item = editor.add_image(image or _patches(), drop_background=drop, centre=centre)
    if flipped:
        editor.mirror_selected()
    editor.tilt_selected(angle)
    whole = item.box
    if crop:
        editor.crop_selected(crop)
    settle(editor)
    return item, whole


def _seen(crop, flipped):
    """The crop as it is seen, and back."""
    return (W - crop[2], crop[1], W - crop[0], crop[3]) if flipped else tuple(crop)


def _at(editor, whole, angle, u, v):
    """Where on the canvas a place of the picture is."""
    dx, dy = (u / W - .5) * whole.width, (v / H - .5) * whole.height
    cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    x = (whole.x0 + whole.x1) / 2 + dx * cos - dy * sin
    y = (whole.y0 + whole.y1) / 2 + dx * sin + dy * cos
    return editor.origin[0] + x * editor.zoom, editor.origin[1] + y * editor.zoom


def _spot(frame, name):
    """Where on the picture a handle of its frame is."""
    u = frame[0] if "w" in name else frame[2] if "e" in name else (frame[0] + frame[2]) / 2
    v = frame[1] if "n" in name else frame[3] if "s" in name else (frame[1] + frame[3]) / 2
    return u, v


_clock = iter(range(100_000, 10 ** 9, 5_000))  # far enough apart not to be double clicks


def _press(editor, at, button=1, soon=False):
    """`soon`: right after the previous press, a double click for Tk."""
    _press.time = _press.time + 60 if soon else next(_clock)
    x, y = (round(c) for c in at)
    editor.canvas.event_generate(f"<Button-{button}>", x=x, y=y, time=_press.time)


def _move(editor, at, button=1):
    x, y = (round(c) for c in at)
    editor.canvas.event_generate(f"<B{button}-Motion>", x=x, y=y)


def _release(editor, at, button=1):
    x, y = (round(c) for c in at)
    editor.canvas.event_generate(f"<ButtonRelease-{button}>", x=x, y=y)
    editor.update()


def _pull(editor, start, end, **how):
    _press(editor, start, **how)
    for share in (.5, 1):
        _move(editor, [a + (b - a) * share for a, b in zip(start, end)])
    _release(editor, end)


def _double(editor, at):
    _press(editor, at)
    _release(editor, at)
    _press(editor, at, soon=True)
    _release(editor, at)


def _hover(editor, at):
    """The cursor asked for: some of them exist on Windows only."""
    x, y = (round(c) for c in at)
    asked, canvas = [], editor.canvas
    canvas.configure = lambda **options: asked.append(options["cursor"])
    try:
        canvas.event_generate("<Motion>", x=x, y=y)
    finally:
        del canvas.configure
    return asked[-1]


def _screen(editor):
    """What is really on the screen, lines and handles included."""
    settle(editor)
    canvas = editor.canvas
    x, y = canvas.winfo_rootx(), canvas.winfo_rooty()
    return ImageGrab.grab((x, y, x + canvas.winfo_width(), y + canvas.winfo_height())
                          ).convert("RGB")


def _pixel(editor, at):
    return _screen(editor).getpixel(tuple(round(c) for c in at))


def _near(colour, other, by=14):
    return all(abs(a - b) <= by for a, b in zip(colour, other))


def _inside(editor, whole, angle, frame, shrink):
    """A mask of the canvas: the frame without `shrink` pixels at its edges."""
    canvas = editor.canvas
    mask = Image.new("L", (canvas.winfo_width(), canvas.winfo_height()))
    du = shrink / (whole.width / W * editor.zoom)
    a, b, c, d = frame[0] + du, frame[1] + du, frame[2] - du, frame[3] - du
    ImageDraw.Draw(mask).polygon(
        [_at(editor, whole, angle, *p) for p in ((a, b), (c, b), (c, d), (a, d))], fill=255)
    return mask


def _differ(one, other, mask):
    """The share of the masked pixels that are clearly not the same."""
    grey = ImageChops.difference(one, other).convert("L")
    return sum(grey.histogram(mask)[60:]) / max(mask.histogram()[255], 1)


def _shift(before, after, mask, reach=3):
    """By how many pixels across and down the picture has moved."""
    def distance(by):
        moved = ImageChops.offset(after, -by[0], -by[1])
        grey = ImageChops.difference(before, moved).convert("L")
        return ImageStat.Stat(grey, mask).mean[0]

    steps = range(-reach, reach + 1)
    return min(((dx, dy) for dx in steps for dy in steps), key=distance)


# ---- into the mode and out of it ---------------------------------------------------


def test_a_double_click_on_the_picture_starts_it(editor):
    item, whole = _put(editor)
    changes = editor.changes
    _double(editor, _at(editor, whole, 0, 200, 100))
    assert editor.cropping and editor.selected is item
    assert editor.changes > changes, "окно должно узнать о режиме"
    assert item.box == whole and len(editor._undo) == 1


def test_a_double_click_on_the_knob_still_straightens(editor):
    item, _whole = _put(editor, angle=30)
    _double(editor, editor.handles(item)["tilt"])
    assert item.angle == 0 and not editor.cropping


def test_a_double_click_past_everything_does_nothing(editor):
    _put(editor)
    _double(editor, (editor.origin[0] + 30, editor.origin[1] + 30))
    assert not editor.cropping


def test_it_needs_a_picture_that_is_read_already(editor, monkeypatch):
    assert not editor.can_crop and not editor.start_crop()
    held, load = threading.Event(), Picture.load
    monkeypatch.setattr(Picture, "load", lambda p: (held.wait(30), load(p))[1])
    try:
        item = editor.add_image(_patches(), centre=(300, 400))
        assert not editor.can_crop and not editor.start_crop() and not editor.cropping
        _double(editor, _at(editor, item.box, 0, 200, 100))
        assert not editor.cropping
    finally:
        held.set()
    settle(editor)
    assert editor.can_crop and editor.start_crop() and editor.cropping
    assert not editor.can_crop and not editor.start_crop(), "режим уже включён"
    editor.cancel_crop()
    editor.select(None)
    assert not editor.can_crop and not editor.start_crop()


def test_without_the_mode_its_commands_do_nothing(editor):
    _item, _whole = _put(editor, crop=CROP)
    state, steps = editor.state(), len(editor._undo)
    for command in (editor.reset_crop, editor.finish_crop, editor.cancel_crop,
                    editor.undo_crop, lambda: editor.nudge_crop(3, 3)):
        command()
    assert editor.state() == state and len(editor._undo) == steps
    assert editor.selected is not None and not editor.cropping


@pytest.mark.parametrize("zoom", [None, 1.0, 1.37])
@pytest.mark.parametrize("flipped", [False, True])
@pytest.mark.parametrize("angle", ANGLES)
def test_what_is_left_does_not_stir_on_the_way_in(editor, angle, flipped, zoom):
    """Compared on the screen itself."""
    _item, whole = _put(editor, angle=angle, flipped=flipped, crop=CROP,
                        centre=(301.3, 399.1))
    if zoom:
        editor.zoom_to(zoom)
    view = editor.zoom, editor.origin
    before = _screen(editor)
    editor.start_crop()
    after = _screen(editor)
    assert (editor.zoom, editor.origin) == view
    mask = _inside(editor, whole, angle, _seen(CROP, flipped), 8)
    assert _shift(before, after, mask) == (0, 0)
    if angle:  # an upright picture is stretched to whole pixels of the screen
        assert _differ(before, after, mask) < 0.004


@pytest.mark.parametrize("angle", [0, 37])
def test_all_of_the_picture_is_seen_and_what_goes_is_dark(editor, angle):
    _item, whole = _put(editor, angle=angle, crop=CROP)
    editor.start_crop()
    for u, v in ((20, 20), (380, 20), (20, 180), (380, 180), (60, 100)):
        colour = _patches().getpixel((u, v))
        seen = _pixel(editor, _at(editor, whole, angle, u, v))
        assert _near(seen, [c * .5 for c in colour]), (u, v)
    assert _near(_pixel(editor, _at(editor, whole, angle, 180, 100)),
                 _patches().getpixel((180, 100)))
    # The sheet itself is not dimmed.
    assert _pixel(editor, _at(editor, whole, angle, -60, 100)) == (255, 255, 255)


def test_a_cleared_background_stays_cleared(editor):
    image = Image.new("RGB", (W, H), (236, 233, 228))
    image.paste((30, 40, 140), (150, 60, 250, 140))
    _item, whole = _put(editor, image, drop=True, crop=(100, 30, 300, 170))
    editor.start_crop()
    assert _pixel(editor, _at(editor, whole, 0, 120, 50)) == (255, 255, 255)
    assert _near(_pixel(editor, _at(editor, whole, 0, 30, 100)), (127, 127, 127), 2)


def test_the_usual_frame_and_handles_are_gone(editor):
    def blue():
        accent = tuple(c // 257 for c in editor.winfo_rgb(ACCENT))
        return sum(_near(c, accent, 3) for _n, c in _screen(editor).getcolors(10 ** 6))

    _put(editor)
    assert blue()
    editor.start_crop()
    assert not blue()
    editor.cancel_crop()
    assert blue()


@pytest.mark.parametrize("angle", [0, 90])
def test_handles_are_white_with_a_dark_edge(editor, angle):
    """On white paper as well, where only the edge gives them away."""
    white = Image.new("RGB", (W, H), "white")
    _item, whole = _put(editor, white, angle=angle)
    editor.start_crop()
    shot = _screen(editor)
    for name in HANDLES:
        x, y = (round(c) for c in _at(editor, whole, angle, *_spot((0, 0, W, H), name)))
        around = shot.crop((x - 7, y - 7, x + 8, y + 8)).convert("L")
        low, high = around.getextrema()
        assert high == 255 and low < 110, name


def test_a_tilted_handle_is_of_one_piece_with_the_frame(editor):
    white = Image.new("RGB", (W, H), "white")
    _item, whole = _put(editor, white, angle=30)
    editor.start_crop()
    shot = _screen(editor).convert("L")
    px = theme_for(editor).px
    for along in range(-px(5), px(5) + 1):
        for out in range(0, px(3) + 1):  # from the middle of the line outwards
            x, y = _at(editor, whole, 30, W / 2, 0)
            turn = math.radians(30)
            x += along * math.cos(turn) + out * math.sin(turn)
            y += along * math.sin(turn) - out * math.cos(turn)
            assert shot.getpixel((round(x), round(y))) == 255, (along, out)


# ---- the mouse ---------------------------------------------------------------------


@pytest.mark.parametrize("flipped", [False, True])
@pytest.mark.parametrize("angle", ANGLES)
@pytest.mark.parametrize("name", HANDLES)
def test_every_handle_moves_its_own_sides(editor, name, angle, flipped):
    item, whole = _put(editor, angle=angle, flipped=flipped, crop=CROP)
    before = _screen(editor)
    editor.start_crop()
    frame = _seen(CROP, flipped)
    u, v = _spot(frame, name)
    # Inwards, so that what is left can be compared with what was there.
    du = 50 if "w" in name else -50 if "e" in name else 17
    dv = 40 if "n" in name else -40 if "s" in name else 17
    _pull(editor, _at(editor, whole, angle, u, v), _at(editor, whole, angle, u + du, v + dv))
    assert item.crop == CROP, "до «Готово» документ прежний"
    editor.finish_crop()
    wanted = list(frame)
    for side, letter, by in ((0, "w", du), (2, "e", du), (1, "n", dv), (3, "s", dv)):
        if letter in name:
            wanted[side] += by
    got = _seen(item.crop, flipped)
    assert got == pytest.approx(wanted, abs=3)
    for side, letter in ((0, "w"), (2, "e"), (1, "n"), (3, "s")):
        if letter not in name:
            assert got[side] == frame[side], "чужая сторона не двигается"
    mask = _inside(editor, whole, angle, got, 9)
    # Each look is put on a whole pixel by itself.
    assert max(map(abs, _shift(before, _screen(editor), mask))) <= 1


@pytest.mark.parametrize("flipped", [False, True])
@pytest.mark.parametrize("angle", ANGLES)
def test_the_inside_carries_the_frame(editor, angle, flipped):
    item, whole = _put(editor, angle=angle, flipped=flipped, crop=CROP)
    editor.start_crop()
    _pull(editor, _at(editor, whole, angle, 200, 100), _at(editor, whole, angle, 170, 115))
    editor.finish_crop()
    frame, got = _seen(CROP, flipped), _seen(item.crop, flipped)
    assert got[0] == pytest.approx(frame[0] - 30, abs=2)
    assert got[1] == pytest.approx(frame[1] + 15, abs=2)
    assert (got[2] - got[0], got[3] - got[1]) == (240, 130)


@pytest.mark.parametrize("flipped", [False, True])
@pytest.mark.parametrize("angle", ANGLES)
def test_the_frame_never_leaves_the_picture(editor, angle, flipped):
    item, whole = _put(editor, angle=angle, flipped=flipped, crop=CROP)
    editor.start_crop()
    _pull(editor, _at(editor, whole, angle, 200, 100), _at(editor, whole, angle, -300, 900))
    editor.finish_crop()
    assert _seen(item.crop, flipped) == (0, 70, 240, 200)
    editor.start_crop()
    _pull(editor, _at(editor, whole, angle, 240, 70), _at(editor, whole, angle, 900, -500))
    editor.finish_crop()
    assert item.crop is None, "вся картинка – значит без обрезки"
    assert item.box.x0 == pytest.approx(whole.x0) and item.box.y1 == pytest.approx(whole.y1)


@pytest.mark.parametrize("name", HANDLES)
def test_the_frame_does_not_shrink_to_nothing(editor, name):
    item, whole = _put(editor)
    editor.start_crop()
    u, v = _spot((0, 0, W, H), name)
    _pull(editor, _at(editor, whole, 0, u, v), _at(editor, whole, 0, W - u, H - v))
    editor.finish_crop()
    on_screen = whole.width / W * editor.zoom
    least = theme_for(editor).px(24)
    left, top, right, bottom = item.crop
    if "w" in name or "e" in name:
        assert (right - left) * on_screen == pytest.approx(least, abs=1)
        assert left == 0 if "e" in name else right == W
    if "n" in name or "s" in name:
        assert (bottom - top) * on_screen == pytest.approx(least, abs=1)
        assert top == 0 if "s" in name else bottom == H


def test_a_frame_that_is_smaller_already_keeps_its_size(editor):
    item, whole = _put(editor, crop=(100, 80, 120, 170))
    editor.start_crop()
    _pull(editor, _at(editor, whole, 0, 120, 125), _at(editor, whole, 0, 60, 125))
    editor.finish_crop()
    assert item.crop == (100, 80, 120, 170)
    editor.start_crop()
    _pull(editor, _at(editor, whole, 0, 120, 125), _at(editor, whole, 0, 160, 125))
    editor.finish_crop()
    assert item.crop[2] == pytest.approx(160, abs=2)


def test_a_click_on_the_dark_part_does_nothing(editor):
    item, whole = _put(editor, crop=CROP)
    editor.start_crop()
    origin = editor.origin
    editor.zoom_to(editor.life_size * 2)
    origin = editor.origin
    _pull(editor, _at(editor, whole, 0, 30, 20), _at(editor, whole, 0, 200, 150))
    assert editor.cropping and editor.origin == origin
    editor.finish_crop()
    assert item.crop == CROP


@pytest.mark.parametrize("double", [False, True])
def test_a_click_past_the_picture_applies_and_does_no_more(editor, double):
    other, _ = _put(editor, centre=(300, 150))
    item, whole = _put(editor, centre=(300, 500))
    editor.zoom_to(editor.life_size)
    editor.start_crop()
    _pull(editor, _at(editor, whole, 0, 0, 100), _at(editor, whole, 0, 120, 100))
    steps, origin, box = len(editor._undo), editor.origin, other.box
    # Right on the other picture, and dragged from there.
    start = editor._on_canvas((300, 150))
    if double:
        _double(editor, start)
    _pull(editor, start, (start[0] + 50, start[1] + 40), soon=double)
    assert not editor.cropping and item.crop[0] == pytest.approx(120, abs=2)
    assert editor.selected is item and other.box == box and editor.origin == origin
    assert len(editor._undo) == steps + 1


def test_a_double_click_where_the_knob_comes_back_does_not_straighten(editor):
    item, _whole = _put(editor, angle=30)
    knob = editor.handles(item)["tilt"]
    editor.start_crop()
    _double(editor, knob)
    assert not editor.cropping and item.angle == 30


def test_the_middle_button_moves_the_sheet(editor):
    item, whole = _put(editor, crop=CROP)
    editor.fit_selected()
    editor.zoom_to(editor.life_size * 3)
    editor.start_crop()
    (x, y), box = editor.origin, item.box
    _press(editor, (400, 400), button=2)
    _move(editor, (370, 380), button=2)
    _release(editor, (370, 380), button=2)
    assert editor.origin == (x - 30, y - 20) and editor.cropping
    assert item.box == box and item.crop == CROP


def test_the_size_and_the_thirds_are_shown_only_while_dragging(editor):
    _item, whole = _put(editor, Image.new("RGB", (W, H), (0, 60, 0)))
    editor.start_crop()

    def third():
        return _pixel(editor, _at(editor, whole, 0, 200 / 3, 50))

    assert not editor._readout and _near(third(), (0, 60, 0))
    _press(editor, _at(editor, whole, 0, W, 100))
    editor.update()
    assert not editor._readout and _near(third(), (0, 60, 0)), "ещё не двигали"
    _move(editor, _at(editor, whole, 0, 200, 100))
    # 200 of 400 pixels: 150 of 300 points across, 150 down.
    assert editor._readout == "53 × 53 мм"
    colour = _pixel(editor, _at(editor, whole, 0, 200 / 3, 50))
    assert _near(colour, (127, 157, 127), 40), "сетка третей – белая наполовину"
    _release(editor, _at(editor, whole, 0, 200, 100))
    assert not editor._readout and _near(third(), (0, 60, 0))


def test_a_trembling_click_moves_nothing(editor):
    item, whole = _put(editor, crop=CROP)
    editor.start_crop()
    x, y = _at(editor, whole, 0, 100, 40)
    _press(editor, (x, y))
    _move(editor, (x + 1, y + 1))
    _release(editor, (x + 1, y + 1))
    editor.finish_crop()
    assert item.crop == CROP


def test_a_quick_second_press_takes_hold_as_well(editor):
    """Tk reports it as a double click, and only as that."""
    item, whole = _put(editor)
    editor.start_crop()
    corner = _at(editor, whole, 0, W, H)
    _press(editor, corner)
    _release(editor, corner)
    _pull(editor, corner, _at(editor, whole, 0, 300, 150), soon=True)
    assert editor.cropping
    editor.finish_crop()
    assert item.crop == pytest.approx((0, 0, 300, 150), abs=2)


@pytest.mark.parametrize("angle", ANGLES)
def test_a_handle_can_be_taken_anywhere_around(editor, angle):
    """At least 16 by 16 pixels each."""
    _item, whole = _put(editor, angle=angle, crop=CROP)
    editor.start_crop()
    for name in HANDLES:
        x, y = _at(editor, whole, angle, *_spot(CROP, name))
        cursors = {_hover(editor, (x + dx, y + dy))
                   for dx in (-5, 0, 5) for dy in (-5, 0, 5)}
        assert len(cursors) == 1 and cursors.isdisjoint({"", "fleur"}), name


ACROSS, FALLING, DOWN, RISING = (
    "sb_h_double_arrow", "size_nw_se", "sb_v_double_arrow", "size_ne_sw")


@pytest.mark.parametrize("flipped", [False, True])
@pytest.mark.parametrize("angle,arrows", [
    (0, {"n": DOWN, "e": ACROSS, "nw": FALLING, "ne": RISING}),
    (90, {"n": ACROSS, "e": DOWN, "nw": RISING, "ne": FALLING}),
    (45, {"n": RISING, "e": FALLING, "nw": DOWN, "ne": ACROSS}),
])
def test_the_pointer_tells_what_will_happen(editor, angle, arrows, flipped):
    _item, whole = _put(editor, angle=angle, flipped=flipped, crop=CROP)
    editor.start_crop()
    frame, opposite = _seen(CROP, flipped), dict(zip("nsew", "snwe"))
    for name, arrow in arrows.items():
        for one in (name, "".join(opposite[c] for c in name)):
            at = _at(editor, whole, angle, *_spot(frame, one))
            assert _hover(editor, at) == arrow, one
    assert _hover(editor, _at(editor, whole, angle, 200, 100)) == "fleur"
    assert _hover(editor, _at(editor, whole, angle, 10, 10)) == ""
    assert _hover(editor, _at(editor, whole, angle, -60, 100)) == ""


# ---- applying, cancelling, once more -------------------------------------------------


def test_done_is_one_step_and_can_be_taken_back(editor):
    item, whole = _put(editor, angle=20)
    state, steps = editor.state(), len(editor._undo)
    editor.start_crop()
    _pull(editor, _at(editor, whole, 20, 0, 0), _at(editor, whole, 20, 80, 50))
    _pull(editor, _at(editor, whole, 20, W, H), _at(editor, whole, 20, 300, 150))
    assert editor.state() == state and len(editor._undo) == steps
    editor.finish_crop()
    assert not editor.cropping and editor.selected is item
    assert item.crop == pytest.approx((80, 50, 300, 150), abs=2)
    assert len(editor._undo) == steps + 1
    editor.undo()
    assert editor.state() == state
    editor.redo()
    assert editor.items[0].crop == pytest.approx((80, 50, 300, 150), abs=2)


def test_an_untouched_frame_leaves_no_trace(editor, tmp_path):
    _put(editor, crop=CROP)
    save(editor, tmp_path / "out.pdf")
    steps = len(editor._undo)
    editor.start_crop()
    assert not editor.unsaved
    changes = editor.changes
    editor.finish_crop()
    assert not editor.unsaved and len(editor._undo) == steps
    assert not editor.cropping and editor.changes > changes


def test_cancel_leaves_everything_as_it_was(editor):
    item, whole = _put(editor, crop=CROP)
    state, steps = editor.state(), len(editor._undo)
    before = _screen(editor)
    editor.start_crop()
    _pull(editor, _at(editor, whole, 0, 100, 40), _at(editor, whole, 0, 20, 10))
    editor.cancel_crop()
    assert not editor.cropping and editor.selected is item
    assert editor.state() == state and len(editor._undo) == steps
    assert not ImageChops.difference(before, _screen(editor)).getbbox()


def test_the_frame_is_there_again_and_can_be_widened(editor):
    item, whole = _put(editor, angle=37, flipped=True)
    before = _screen(editor)
    editor.crop_selected(CROP)
    editor.start_crop()
    changes = editor.changes
    editor.finish_crop()
    assert item.crop == CROP
    editor.start_crop()
    frame = _seen(CROP, True)
    _pull(editor, _at(editor, whole, 37, frame[0], frame[1]),
          _at(editor, whole, 37, -30, -30))
    _pull(editor, _at(editor, whole, 37, frame[2], frame[3]),
          _at(editor, whole, 37, W + 30, H + 30))
    editor.finish_crop()
    assert item.crop is None and editor.changes > changes
    mask = _inside(editor, whole, 37, (0, 0, W, H), -10)
    assert _differ(before, _screen(editor), mask) < 0.004


def test_reset_brings_all_of_it_back_and_stays_in_the_mode(editor):
    item, _whole = _put(editor, crop=CROP)
    editor.start_crop()
    changes = editor.changes
    editor.reset_crop()
    assert editor.cropping and item.crop == CROP and editor.changes > changes
    editor.undo_crop()
    editor.finish_crop()
    assert item.crop == CROP, "сброс тоже можно вернуть"
    editor.start_crop()
    editor.reset_crop()
    editor.finish_crop()
    assert item.crop is None


def test_undo_in_the_mode_goes_one_movement_back(editor):
    item, whole = _put(editor)
    editor.start_crop()
    _pull(editor, _at(editor, whole, 0, 0, 0), _at(editor, whole, 0, 100, 40))
    _pull(editor, _at(editor, whole, 0, W, H), _at(editor, whole, 0, 340, 170))
    _press(editor, _at(editor, whole, 0, 200, 100))
    _release(editor, _at(editor, whole, 0, 200, 100))  # not a movement
    editor.undo_crop()
    assert editor.cropping
    editor.finish_crop()
    assert item.crop == pytest.approx((100, 40, W, H), abs=2)
    editor.undo()
    editor.start_crop()
    _pull(editor, _at(editor, whole, 0, 0, 0), _at(editor, whole, 0, 100, 40))
    editor.undo_crop()
    assert editor.cropping
    state = editor.state()
    editor.undo_crop()
    assert not editor.cropping and editor.state() == state, "двигать было нечего"


def test_undo_during_a_drag_lets_go_of_the_frame(editor):
    item, whole = _put(editor, crop=CROP)
    editor.start_crop()
    _press(editor, _at(editor, whole, 0, 100, 40))
    _move(editor, _at(editor, whole, 0, 150, 80))
    editor.undo_crop()
    _move(editor, _at(editor, whole, 0, 180, 90))
    _release(editor, _at(editor, whole, 0, 180, 90))
    assert editor.cropping and not editor._readout
    editor.finish_crop()
    assert item.crop == CROP


@pytest.mark.parametrize("leave", ["finish_crop", "cancel_crop"])
def test_leaving_during_a_drag_ends_it(editor, leave):
    item, whole = _put(editor, crop=CROP)
    editor.start_crop()
    _press(editor, _at(editor, whole, 0, 100, 40))
    _move(editor, _at(editor, whole, 0, 160, 80))
    getattr(editor, leave)()
    after = editor.state()
    _move(editor, _at(editor, whole, 0, 250, 150))
    _release(editor, _at(editor, whole, 0, 250, 150))
    assert editor.state() == after and not editor._readout
    kept = item.crop == CROP
    assert kept if leave == "cancel_crop" else not kept


@pytest.mark.parametrize("angle,by,seen", [
    (0, (15, 0), (20, 0)), (0, (0, -7.5), (0, -10)), (90, (0, 15), (20, 0)),
    (-120, (-7.5, -12.99), (20, 0)),
])
@pytest.mark.parametrize("flipped", [False, True])
def test_arrows_carry_the_frame_over_the_sheet(editor, angle, by, seen, flipped):
    """Points of the sheet, as with a whole picture: 0.75 of one is a pixel here."""
    item, _whole = _put(editor, angle=angle, flipped=flipped, crop=CROP)
    editor.start_crop()
    changes = editor.changes
    for _ in range(10):
        editor.nudge_crop(by[0] / 10, by[1] / 10)
    assert editor.changes > changes and item.crop == CROP
    editor.finish_crop()
    frame, got = _seen(CROP, flipped), _seen(item.crop, flipped)
    assert (got[0] - frame[0], got[1] - frame[1]) == pytest.approx(seen, abs=1)
    assert (got[2] - got[0], got[3] - got[1]) == (240, 130)


def test_arrows_stop_at_the_edge_and_turn_back_at_once(editor):
    item, _whole = _put(editor, crop=CROP)
    editor.start_crop()
    for _ in range(40):
        editor.nudge_crop(-10, 0)
    editor.nudge_crop(7.5, 0)
    editor.undo_crop()
    assert editor.cropping, "ряд нажатий подряд – одно движение"
    editor.nudge_crop(-400, 0)
    editor.nudge_crop(7.5, 0)
    editor.finish_crop()
    assert item.crop == (10, 40, 250, 170)


# ---- everything else applies it first --------------------------------------------------


def _another(editor):
    return next(i for i in editor.items if i is not editor.selected)


ACTIONS = {
    "rotate": lambda e, _: e.rotate(1),
    "show_page": lambda e, _: e.show_page(1),
    "step_page": lambda e, _: e.step_page(1),
    "add_image": lambda e, _: e.add_image(_patches()),
    "turn": lambda e, _: e.turn_selected(1),
    "mirror": lambda e, _: e.mirror_selected(),
    "tilt": lambda e, _: e.tilt_selected(12),
    "resize": lambda e, _: e.resize_selected(1.2),
    "nudge": lambda e, _: e.nudge_selected(5, 5),
    "centre": lambda e, _: e.centre_selected(),
    "fit": lambda e, _: e.fit_selected(),
    "background": lambda e, _: e.set_background_dropped(e.selected, True),
    "select": lambda e, _: e.select(_another(e)),
    "deselect": lambda e, _: e.select(None),
    "copy": lambda e, _: e.copy_selected(),
    "paste": lambda e, _: e.paste_copy(),
    "duplicate": lambda e, _: e.duplicate_selected(),
    "store_pictures": lambda e, t: e.store_pictures(str(t), print, print),
    "save_as": lambda e, t: save(e, t / "out.pdf"),
}


@pytest.mark.parametrize("name", ACTIONS)
def test_any_other_action_applies_the_crop_first(editor, tmp_path, name):
    _put(editor, centre=(300, 120))
    editor.copy_selected()
    item, whole = _put(editor)
    start = editor.state()
    editor.start_crop()
    _pull(editor, _at(editor, whole, 0, 0, 0), _at(editor, whole, 0, 100, 40))
    steps = len(editor._undo)
    result = ACTIONS[name](editor, tmp_path)
    assert not editor.cropping
    assert item.crop == pytest.approx((100, 40, W, H), abs=2)
    if name in ("copy", "duplicate"):
        assert result.crop == item.crop
    if name == "resize":
        assert item.box.width == pytest.approx(300 * 1.2 * .75, abs=2)
    while len(editor._undo) > steps:
        editor.undo()
    assert editor.state() == start, "обрезка отменяется"
    settle(editor)


def test_the_saved_file_has_the_crop(editor, tmp_path):
    _item, whole = _put(editor)
    editor.start_crop()
    _pull(editor, _at(editor, whole, 0, 0, 0), _at(editor, whole, 0, 200, 100))
    out = save(editor, tmp_path / "out.pdf")
    assert not editor.unsaved
    with pymupdf.open(out) as doc:
        rect = doc[0].get_image_rects(doc[0].get_images()[0][0])[0]
    assert (rect.width, rect.height) == pytest.approx((150, 75), abs=2)


def test_deleting_takes_the_cropped_picture(editor):
    item, whole = _put(editor)
    editor.start_crop()
    _pull(editor, _at(editor, whole, 0, 0, 0), _at(editor, whole, 0, 100, 40))
    editor.delete_selected()
    assert not editor.items and not editor.cropping
    editor.undo()
    assert editor.items[0].crop == pytest.approx((100, 40, W, H), abs=2)
    editor.undo()
    assert editor.items[0].crop is None


def test_undo_and_redo_of_the_document(editor):
    item, whole = _put(editor)
    editor.nudge_selected(10, 0)
    moved = editor.state()
    editor.undo()
    editor.start_crop()
    editor.redo()
    assert not editor.cropping and editor.state() == moved, "рамку не трогали"
    editor.undo()
    before, whole = editor.state(), editor.items[0].box
    editor.select(editor.items[0])
    editor.start_crop()
    _pull(editor, _at(editor, whole, 0, 0, 0), _at(editor, whole, 0, 100, 40))
    editor.undo()
    assert not editor.cropping and editor.state() == before
    editor.redo()
    assert editor.items[0].crop == pytest.approx((100, 40, W, H), abs=2)


def test_the_same_page_and_the_same_picture_do_not_interrupt(editor):
    item, whole = _put(editor)
    editor.start_crop()
    _pull(editor, _at(editor, whole, 0, 0, 0), _at(editor, whole, 0, 100, 40))
    editor.step_page(-1)
    editor.step_page(-99)
    editor.show_page(0)
    editor.select(item)
    assert editor.cropping and editor.selected is item and item.crop is None


def test_zoom_and_scrolling_do_not_interrupt(editor):
    item, whole = _put(editor, angle=37)
    editor.start_crop()
    _pull(editor, _at(editor, whole, 37, 0, 0), _at(editor, whole, 37, 100, 40))
    editor.zoom_to(editor.life_size * 2.5)
    editor.scroll(-40, 60)
    editor.zoom_by(-1, (300, 300))
    editor.update()
    assert editor.cropping
    _pull(editor, _at(editor, whole, 37, W, H), _at(editor, whole, 37, 340, 170))
    assert _near(_pixel(editor, _at(editor, whole, 37, 220, 100)),
                 _patches().getpixel((220, 100)))
    editor.fit_page()
    assert editor.cropping
    editor.finish_crop()
    assert item.crop == pytest.approx((100, 40, 340, 170), abs=2)


def test_zooming_during_a_drag_keeps_hold_of_the_same_spot(editor):
    item, whole = _put(editor)
    editor.start_crop()
    _press(editor, _at(editor, whole, 0, 0, 0))
    _move(editor, _at(editor, whole, 0, 40, 20))
    editor.zoom_to(editor.life_size * 2)
    _move(editor, _at(editor, whole, 0, 100, 40))
    _release(editor, _at(editor, whole, 0, 100, 40))
    editor.finish_crop()
    assert item.crop == pytest.approx((100, 40, W, H), abs=2)


def test_another_document_drops_the_mode(editor, pdf, tmp_path):
    _item, whole = _put(editor)
    editor.start_crop()
    _press(editor, _at(editor, whole, 0, 0, 0))
    _move(editor, _at(editor, whole, 0, 100, 40))
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"nothing")
    with pytest.raises(Exception):
        editor.open_pdf(broken)
    assert editor.cropping, "документ остался прежним, режим тоже"
    editor.open_pdf(pdf)
    assert not editor.cropping and not editor.items and not editor.unsaved
    assert not editor._undo and not editor._readout
    _move(editor, _at(editor, whole, 0, 200, 90))
    _release(editor, _at(editor, whole, 0, 200, 90))
    assert not editor.unsaved


# ---- what happens by itself meanwhile ------------------------------------------------


def test_the_background_found_meanwhile_is_shown_and_the_frame_stays(editor, monkeypatch):
    held, clear = threading.Event(), Picture.clear
    monkeypatch.setattr(Picture, "clear", lambda p: (held.wait(30), clear(p))[1])
    image = Image.new("RGB", (W, H), (200, 220, 200))
    image.paste((30, 40, 140), (150, 60, 250, 140))
    try:
        item = editor.add_image(image, centre=(300, 400))
        whole = item.box
        wait(editor, lambda: item.picture.image is not None)
        editor.update()
        editor.start_crop()
        _pull(editor, _at(editor, whole, 0, 0, 0), _at(editor, whole, 0, 100, 40))
        steps = len(editor._undo)
    finally:
        held.set()
    settle(editor)
    assert editor.cropping and len(editor._undo) == steps
    assert _pixel(editor, _at(editor, whole, 0, 120, 60)) == (255, 255, 255)
    editor.finish_crop()
    assert item.crop == pytest.approx((100, 40, W, H), abs=2)


def test_a_picture_that_turns_out_broken_takes_the_mode_along(editor):
    item, whole = _put(editor)
    editor.start_crop()
    _press(editor, _at(editor, whole, 0, 0, 0))
    _move(editor, _at(editor, whole, 0, 100, 40))
    editor._forget(item.picture, editor._undo[-1], [])
    assert not editor.cropping and not editor.items and not editor._undo
    assert not editor.unsaved and not editor._readout
    _move(editor, _at(editor, whole, 0, 150, 60))
    _release(editor, _at(editor, whole, 0, 150, 60))
    editor.update()


def test_another_broken_picture_leaves_the_mode_alone(editor, tmp_path, monkeypatch):
    held, load = threading.Event(), Picture.load
    item, whole = _put(editor)
    monkeypatch.setattr(Picture, "load", lambda p: (held.wait(30), load(p))[1])
    path = tmp_path / "cut.png"
    _patches().save(path)
    path.write_bytes(path.read_bytes()[:300])
    try:
        editor.add_image(path)
        editor.select(item)
        editor.start_crop()
        _pull(editor, _at(editor, whole, 0, 0, 0), _at(editor, whole, 0, 100, 40))
    finally:
        held.set()
    settle(editor)
    assert editor.items == [item] and editor.cropping
    editor.finish_crop()
    assert item.crop == pytest.approx((100, 40, W, H), abs=2)
    editor.undo()
    assert editor.items[0].crop is None


def test_a_file_begun_before_is_finished_without_a_word(editor, tmp_path):
    item, whole = _put(editor)
    over = []
    editor.save_as(tmp_path / "out.pdf", lambda: over.append(None), over.append)
    editor.start_crop()
    _pull(editor, _at(editor, whole, 0, 0, 0), _at(editor, whole, 0, 100, 40))
    wait(editor, lambda: over)
    assert over == [None] and editor.cropping and not editor.unsaved
    editor.finish_crop()
    assert item.crop and editor.unsaved, "в записанном файле обрезки ещё нет"


# ---- drawing -------------------------------------------------------------------------


def test_moving_the_frame_draws_neither_the_picture_nor_the_sheet_again(editor, monkeypatch):
    _item, whole = _put(editor, angle=37)
    editor.start_crop()
    settle(editor)
    drawn, draw = [], editing.draw_picture
    monkeypatch.setattr(editing, "draw_picture",
                        lambda *a, **k: (drawn.append(1), draw(*a, **k))[1])
    blend = editor._blended
    monkeypatch.setattr(editor, "_blended", lambda *a: (drawn.append(2), blend(*a))[1])
    _press(editor, _at(editor, whole, 37, 0, 0))
    for step in range(5):
        _move(editor, _at(editor, whole, 37, 20 * step, 10 * step))
        editor.update()
    _release(editor, _at(editor, whole, 37, 80, 40))
    settle(editor)
    assert not drawn


def test_a_picture_under_another_one_is_seen_whole(editor):
    item, whole = _put(editor)
    _put(editor, Image.new("RGB", (W, H), "red"), centre=(400, 430))
    editor.select(item)
    editor.start_crop()
    at = _at(editor, whole, 0, 260, 140)
    assert _near(_pixel(editor, at), _patches().getpixel((260, 140)))
    editor.cancel_crop()
    assert _near(_pixel(editor, at), (255, 0, 0)), "порядок картинок прежний"


@pytest.mark.parametrize("dx, dy", [(-1, 0), (1, 0), (0, -1), (0, 1)])
def test_the_frame_stops_at_every_side(dx, dy):
    from types import SimpleNamespace

    from app import geometry as geo
    from app.cropping import Cropping
    from app.editor import Item

    item = Item(0, SimpleNamespace(size=(W, H)), geo.around(300, 400, 240, 130), crop=CROP)
    crop = Cropping(item, lambda n: n)
    for _ in range(40):
        crop.nudge(dx * 20, dy * 20)
    x0, y0, x1, y1 = crop.frame
    assert (x1 - x0, y1 - y0) == (240, 130)
    assert 0 in (x0, y0) or x1 == W or y1 == H
    assert 0 <= x0 and 0 <= y0 and x1 <= W and y1 <= H


def test_slow_presses_add_up_on_a_picture_blown_up(monkeypatch):
    from types import SimpleNamespace

    from app import cropping
    from app import geometry as geo
    from app.editor import Item

    item = Item(0, SimpleNamespace(size=(60, 60)), geo.around(300, 400, 1150, 1150),
                crop=(10, 10, 50, 50))
    crop, clock = cropping.Cropping(item, lambda n: n), iter(range(0, 1000, 10))
    monkeypatch.setattr(cropping.time, "monotonic", lambda: next(clock))
    for _ in range(35):
        crop.nudge(1, 0)
    assert crop.frame == (11, 10, 51, 50)
