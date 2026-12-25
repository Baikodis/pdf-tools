"""Real Tk window driven headless, so the mouse path is exercised end to end."""
import sys
import tkinter as tk
from pathlib import Path

import pymupdf
import pytest
from PIL import Image, ImageChops, ImageStat

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

tk_root = None
try:
    tk_root = tk.Tk()
    tk_root.withdraw()
except tk.TclError:  # pragma: no cover - only when no display is available
    pytest.skip("нет дисплея для Tk", allow_module_level=True)

from app.editor import PageEditor  # noqa: E402
from app.pdfops import page_image  # noqa: E402
from waiting import corner_alpha, save, settle  # noqa: E402


@pytest.fixture
def pdf(tmp_path):
    path = tmp_path / "doc.pdf"
    doc = pymupdf.open()
    for _ in range(3):
        doc.new_page(width=600, height=800)
    doc.save(path)
    doc.close()
    return path


@pytest.fixture
def picture(tmp_path):
    path = tmp_path / "logo.png"
    Image.new("RGB", (400, 200), (10, 120, 240)).save(path)
    return path


@pytest.fixture
def editor(pdf):
    window = tk.Toplevel(tk_root)
    window.geometry("900x700")
    widget = PageEditor(window)
    widget.pack(fill="both", expand=True)
    widget.bind_mouse()
    window.update()
    widget.open_pdf(pdf)
    window.update()
    yield widget
    window.destroy()


def _screen_point(editor, x_pt, y_pt):
    return (editor.origin[0] + x_pt * editor.zoom, editor.origin[1] + y_pt * editor.zoom)


def test_page_navigation_reports_position(editor):
    assert (editor.page, editor.pages) == (0, 3)
    editor.step_page(1)
    assert editor.page == 1
    editor.step_page(5)
    assert editor.page == 2, "перелистывание за конец должно упираться в последнюю"
    editor.step_page(-9)
    assert editor.page == 0


def test_added_image_is_centred_on_the_page(editor, picture):
    item = editor.add_image(picture)
    assert item.page == 0
    centre_x = (item.box.x0 + item.box.x1) / 2
    centre_y = (item.box.y0 + item.box.y1) / 2
    assert centre_x == pytest.approx(300, abs=1)
    assert centre_y == pytest.approx(400, abs=1)


def test_dragging_the_body_moves_the_image_and_survives_saving(editor, picture, tmp_path):
    item = editor.add_image(picture)
    start = item.box

    editor.on_press(*_screen_point(editor, 300, 400))
    editor.on_motion(*_screen_point(editor, 360, 470))
    editor.on_release()

    assert item.box.x0 == pytest.approx(start.x0 + 60, abs=2)
    assert item.box.y0 == pytest.approx(start.y0 + 70, abs=2)

    out = save(editor, tmp_path / "out.pdf")
    with pymupdf.open(out) as doc:
        rect = doc[0].get_image_rects(doc[0].get_images()[0][0])[0]
    assert rect.x0 == pytest.approx(item.box.x0, abs=2)
    assert rect.y0 == pytest.approx(item.box.y0, abs=2)


def test_corner_drag_resizes_and_keeps_proportions(editor, picture):
    item = editor.add_image(picture)
    ratio = item.box.width / item.box.height

    corner = item.box.normalised()
    editor.on_press(*_screen_point(editor, corner.x1, corner.y1))
    editor.on_motion(*_screen_point(editor, corner.x1 + 120, corner.y1 + 10))
    editor.on_release()

    assert item.box.width > corner.width + 50
    assert item.box.width / item.box.height == pytest.approx(ratio, rel=0.02)


def _drag(editor, start, end, **held):
    """Drag between two points of the page, the way a hand does: in steps."""
    editor.on_press(*_screen_point(editor, *start))
    for share in (0.5, 1):
        editor.on_motion(*_screen_point(
            editor, *(a + (b - a) * share for a, b in zip(start, end))), **held)
    editor.on_release()


def test_a_picture_wider_than_the_page_moves_both_ways(editor, picture):
    """Once a bug: such a picture stuck to one edge and only went up and down."""
    item = editor.add_image(picture)
    item.box = type(item.box)(-150, 200, 750, 650)
    for dx, dy in ((70, 30), (-160, -50), (40, 90)):
        before = item.box
        _drag(editor, (300, 420), (300 + dx, 420 + dy), alt=True)
        assert item.box.x0 - before.x0 == pytest.approx(dx, abs=1)
        assert item.box.y0 - before.y0 == pytest.approx(dy, abs=1)
        assert item.box.width == pytest.approx(900)


@pytest.mark.parametrize("far", [(-900, -900), (2000, 420), (300, 3000)])
def test_a_picture_hangs_over_the_edge_but_is_never_lost(editor, picture, far):
    item = editor.add_image(picture)
    _drag(editor, (300, 400), far)
    box, (width, height) = item.box, editor.page_pt
    assert box.x0 < 0 or box.y0 < 0 or box.x1 > width or box.y1 > height
    assert box.x1 >= 15 and box.y1 >= 15 and box.x0 <= width - 15 and box.y0 <= height - 15


def test_click_on_empty_space_clears_selection(editor, picture):
    editor.add_image(picture)
    assert editor.selected is not None
    editor.on_press(editor.origin[0] + 5, editor.origin[1] + 5)
    assert editor.selected is None


def test_mouse_bindings_are_wired_to_the_canvas(editor, picture):
    item = editor.add_image(picture)
    start_x = item.box.x0
    x, y = _screen_point(editor, 300, 400)
    editor.canvas.event_generate("<Button-1>", x=int(x), y=int(y))
    editor.canvas.event_generate("<B1-Motion>", x=int(x) + 40, y=int(y))
    editor.canvas.event_generate("<ButtonRelease-1>", x=int(x) + 40, y=int(y))
    editor.update()
    assert item.box.x0 > start_x, "перетаскивание через настоящие события не сработало"


def test_images_stay_on_their_own_page(editor, picture, tmp_path):
    editor.add_image(picture)
    editor.step_page(1)
    editor.add_image(picture)
    out = save(editor, tmp_path / "two.pdf")
    with pymupdf.open(out) as doc:
        assert len(doc[0].get_images()) == 1
        assert len(doc[1].get_images()) == 1
        assert not doc[2].get_images()


def test_delete_removes_the_selected_image(editor, picture, tmp_path):
    editor.add_image(picture)
    editor.delete_selected()
    out = save(editor, tmp_path / "empty.pdf")
    with pymupdf.open(out) as doc:
        assert not doc[0].get_images()


def _signature_on_green(path, transparent=False):
    """A signature as graphics editors hand it over: strokes on a flat colour."""
    mode = "RGBA" if transparent else "RGB"
    fill = (0, 160, 0, 0) if transparent else (0, 160, 0)
    image = Image.new(mode, (300, 150), fill)
    for x in range(60, 240):
        for y in range(60, 90):
            image.putpixel((x, y), (20, 20, 120, 255) if transparent else (20, 20, 120))
    image.save(path)
    return path


@pytest.fixture
def text_pdf(tmp_path):
    path = tmp_path / "text.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=800)
    for i in range(20):
        page.insert_text((40, 60 + i * 30), "text under the signature", fontsize=12)
    doc.save(path)
    doc.close()
    return path


def _editor_for(pdf):
    window = tk.Toplevel(tk_root)
    window.geometry("900x700")
    widget = PageEditor(window)
    widget.pack(fill="both", expand=True)
    window.update()
    widget.open_pdf(pdf)
    window.update()
    return window, widget


def test_flat_background_does_not_cover_the_text(text_pdf, tmp_path):
    """Once a bug: a green rectangle painted over the document."""
    window, editor = _editor_for(text_pdf)
    try:
        picture = _signature_on_green(tmp_path / "sig.png")
        item = editor.add_image(picture)
        item.box = type(item.box)(50, 300, 350, 450)
        out = save(editor, tmp_path / "signed.pdf")
    finally:
        window.destroy()

    with pymupdf.open(out) as doc:
        pixels = doc[0].get_pixmap(dpi=72)
    # sample inside the picture but away from the strokes
    r, g, b = pixels.pixel(70, 320)
    assert not (g > 100 and r < 100 and b < 100), (
        f"фон подписи остался залитым: пиксель {(r, g, b)}"
    )


def test_palette_signature_keeps_its_own_transparency(text_pdf, tmp_path):
    window, editor = _editor_for(text_pdf)
    try:
        rgba = tmp_path / "sig_rgba.png"
        _signature_on_green(rgba, transparent=True)
        palette = tmp_path / "sig_p.png"
        Image.open(rgba).convert("P", palette=Image.ADAPTIVE).save(palette)

        item = editor.add_image(palette)
        settle(editor)
        assert corner_alpha(item) == 0, "палитровый PNG потерял прозрачность"
        assert not item.background_dropped, "у картинки уже была альфа, чистить нечего"
    finally:
        window.destroy()


def test_background_removal_can_be_switched_off(text_pdf, tmp_path):
    window, editor = _editor_for(text_pdf)
    try:
        item = editor.add_image(_signature_on_green(tmp_path / "sig.png"))
        settle(editor)
        assert item.background_dropped and corner_alpha(item) == 0

        assert editor.set_background_dropped(item, False) is False
        assert corner_alpha(item) == 255

        assert editor.set_background_dropped(item, True) is True
        assert corner_alpha(item) == 0
    finally:
        window.destroy()


def test_photo_keeps_its_background(text_pdf, tmp_path):
    window, editor = _editor_for(text_pdf)
    try:
        import numpy as np

        noisy = tmp_path / "photo.png"
        Image.fromarray(
            np.random.randint(0, 255, (150, 300, 3), dtype=np.uint8), "RGB"
        ).save(noisy)
        item = editor.add_image(noisy)
        settle(editor)
        assert not item.background_dropped, "у фотографии нет однотонного фона"
    finally:
        window.destroy()


# ---- turning -------------------------------------------------------------------


def _look(editor):
    """The page as it is on screen, without the selection frame."""
    from PIL import ImageGrab

    editor.selected = None
    editor.redraw()
    editor.winfo_toplevel().lift()
    editor.update()
    left = editor.canvas.winfo_rootx() + editor.origin[0]
    top = editor.canvas.winfo_rooty() + editor.origin[1]
    width, height = (round(side * editor.zoom) for side in editor.page_pt)
    return ImageGrab.grab(
        bbox=(left, top, left + width, top + height),
        xdisplay=editor.winfo_screen() if sys.platform != "win32" else None,
    ).convert("RGB")


def _two_tone(path):
    image = Image.new("RGB", (400, 200), (255, 0, 0))
    image.paste((0, 0, 255), (0, 0, 130, 200))
    image.save(path)
    return path


@pytest.mark.parametrize("own", [0, 90])
@pytest.mark.parametrize("quarters", [1, -1, 2])
def test_screen_and_saved_file_agree_after_a_turn(editor, tmp_path, own, quarters):
    """Pictures added before and after the turn, in a file with its own /Rotate."""
    source = tmp_path / "own.pdf"
    with pymupdf.open() as doc:
        doc.new_page(width=600, height=800).insert_text((60, 90), "text", fontsize=40)
        doc[0].set_rotation(own)
        doc.save(source)
    editor.open_pdf(source)
    before = editor.add_image(_two_tone(tmp_path / "a.png"), centre=(200, 150))
    editor.rotate(quarters)
    editor.add_image(_two_tone(tmp_path / "b.png"), centre=(300, 500))
    assert before.angle % 360 == quarters * 90 % 360
    _assert_saved_as_shown(editor, tmp_path)


@pytest.mark.parametrize("own", [0, 90])
@pytest.mark.parametrize("change", [
    lambda e: e.tilt_selected(30),
    lambda e: e.mirror_selected(),
    lambda e: e.mirror_selected(vertically=True),
    lambda e: (e.tilt_selected(-20), e.mirror_selected()),
    lambda e: (e.tilt_selected(70), e.mirror_selected(vertically=True), e.rotate(1)),
    lambda e: (e.mirror_selected(), e.turn_selected(1), e.resize_selected(1.4)),
])
def test_screen_and_saved_file_agree_on_a_changed_picture(editor, tmp_path, own, change):
    source = tmp_path / "own.pdf"
    with pymupdf.open() as doc:
        doc.new_page(width=600, height=800).insert_text((60, 90), "text", fontsize=40)
        doc[0].set_rotation(own)
        doc.save(source)
    editor.open_pdf(source)
    editor.add_image(_two_tone(tmp_path / "a.png"), centre=(250, 300))
    change(editor)
    _assert_saved_as_shown(editor, tmp_path)


def _assert_saved_as_shown(editor, tmp_path):
    import io

    from PIL import ImageChops

    from app.pdfops import render_page

    settle(editor)
    screen = _look(editor)
    out = save(editor, tmp_path / "out.pdf")
    png, *_ = render_page(out, 0, editor.zoom)
    saved = Image.open(io.BytesIO(png)).convert("RGB").resize(screen.size)
    grey = ImageChops.difference(screen, saved).convert("L")
    assert sum(grey.histogram()[80:]) / (screen.width * screen.height) < 0.01


def test_four_turns_put_the_picture_back(editor, picture):
    item = editor.add_image(picture, centre=(200, 150))
    box = item.box
    for _ in range(4):
        editor.rotate(1)
    assert item.box == box and item.angle == 0
    assert editor.turns[0] == 0
    assert editor.selected is item, "выделение при повороте не теряется"


def test_turning_every_page_takes_pictures_of_other_pages_along(editor, picture, tmp_path):
    editor.add_image(picture)
    editor.step_page(2)
    editor.rotate(1, every_page=True)
    out = save(editor, tmp_path / "out.pdf")
    with pymupdf.open(out) as doc:
        assert [page.rotation for page in doc] == [90] * 3
        assert len(doc[0].get_images()) == 1


def test_turning_back_leaves_nothing_to_save(editor):
    editor.rotate(1)
    assert editor.unsaved
    editor.rotate(-1)
    assert not editor.edited and not editor.unsaved


# ---- the picture under the mouse -------------------------------------------------


def test_the_middle_of_the_page_attracts_unless_alt_is_held(editor, picture):
    item = editor.add_image(picture, centre=(200, 300))
    near = 3 / editor.zoom
    _drag(editor, (200, 300), (300 + near, 500))
    assert (item.box.x0 + item.box.x1) / 2 == pytest.approx(300)
    assert (item.box.y0 + item.box.y1) / 2 == pytest.approx(500, abs=1)
    _drag(editor, (300, 500), (300 + near, 500), alt=True)
    assert (item.box.x0 + item.box.x1) / 2 == pytest.approx(300 + near, abs=0.5)


def test_the_knob_tilts_and_shift_keeps_to_steps(editor, picture):
    item = editor.add_image(picture)
    editor.on_press(*editor.handles(item)["tilt"])
    editor.on_motion(*_screen_point(editor, 300 + 200, 400 - 200))
    assert item.angle == pytest.approx(45, abs=0.5)
    editor.on_motion(*_screen_point(editor, 300 + 200, 400 - 170), shift=True)
    assert item.angle == 45
    editor.on_motion(*_screen_point(editor, 300 + 200, 400 - 60))
    assert item.angle == pytest.approx(73.3, abs=0.5)
    editor.on_release()
    assert item.box.width == pytest.approx(300)


def test_corners_of_a_tilted_picture_can_be_dragged(editor, picture):
    item = editor.add_image(picture)
    editor.tilt_selected(30)
    before = item.box
    x, y = editor.handles(item)["se"]
    kept = editor.handles(item)["nw"]
    editor.on_press(x, y)
    editor.on_motion(x + (x - kept[0]) * 0.5, y + (y - kept[1]) * 0.5)
    editor.on_release()
    assert item.box.width == pytest.approx(before.width * 1.5, rel=0.01)
    assert editor.handles(item)["nw"] == pytest.approx(kept, abs=1)


def test_escape_takes_the_drag_back(editor, picture):
    item = editor.add_image(picture)
    box = item.box
    editor.on_press(*_screen_point(editor, 300, 400))
    editor.on_motion(*_screen_point(editor, 360, 500))
    assert item.box != box
    editor.escape()
    assert item.box == box and editor.selected is item
    editor.on_motion(*_screen_point(editor, 100, 100))
    assert item.box == box, "после Esc мышь картинку больше не ведёт"
    editor.escape()
    assert editor.selected is None


def test_a_click_does_not_move_anything(editor, picture):
    item = editor.add_image(picture)
    box, steps = item.box, len(editor._undo)
    x, y = _screen_point(editor, 300, 400)
    editor.on_press(x, y)
    editor.on_motion(x + 1, y + 1)
    editor.on_release()
    assert item.box == box and len(editor._undo) == steps


# ---- zoom and scrolling ------------------------------------------------------------


def test_zoom_keeps_the_point_under_the_cursor(editor):
    editor.zoom_to(editor.life_size * 1.5)
    at = (300, 250)
    point = editor._to_points(*at)
    editor.zoom_by(2, at)
    assert editor._to_points(*at) == pytest.approx(point, abs=1)
    editor.zoom_by(-1, at)
    assert editor._to_points(*at) == pytest.approx(point, abs=1)
    editor.fit_page()
    assert editor.whole_page_visible


def test_zoom_has_limits(editor):
    editor.zoom_by(100)
    assert editor.percent == 600
    editor.zoom_by(-100)
    assert editor.percent == 10


def test_an_enlarged_page_is_rendered_whole_only_once_it_is_scrolled(
    editor, tmp_path, monkeypatch
):
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=800)
    for y in range(20, 800, 20):
        page.insert_text((20, y), "The quick brown fox jumps over the lazy dog " * 2)
    doc.save(tmp_path / "text.pdf")
    editor.open_pdf(tmp_path / "text.pdf")
    rendered = []

    def spy(path, page, zoom, turns, clip=None):
        rendered.append(clip)
        return page_image(path, page, zoom, turns, clip)

    monkeypatch.setattr("app.editor.page_image", spy)
    editor.zoom_to(editor.life_size * 3)
    editor.update()
    at_once = editor._page_seen
    assert len(rendered) == 1 and rendered[0] is not None
    editor.scroll(0, -40)
    editor.update()
    editor.scroll(0, 40)
    editor.update()
    assert rendered[1:] == [None]
    difference = ImageChops.difference(at_once, editor._page_seen)
    assert ImageStat.Stat(difference).mean == pytest.approx([0, 0, 0], abs=0.1)


def test_an_enlarged_page_scrolls_no_further_than_its_edges(editor):
    editor.zoom_to(editor.life_size * 3)
    editor.scroll(5000, 5000)
    assert max(editor.origin) <= 20
    editor.scroll(-99999, -99999)
    right, bottom = _screen_point(editor, *editor.page_pt)
    assert right == pytest.approx(editor.canvas.winfo_width() - 20, abs=1)
    assert bottom == pytest.approx(editor.canvas.winfo_height() - 20, abs=1)


def test_dragging_works_the_same_on_an_enlarged_page(editor, picture):
    item = editor.add_image(picture)
    editor.zoom_to(editor.life_size * 2)
    before = item.box
    _drag(editor, (300, 400), (340, 430), alt=True)
    assert item.box.x0 - before.x0 == pytest.approx(40, abs=1)
    assert item.box.y0 - before.y0 == pytest.approx(30, abs=1)


def test_an_empty_spot_drags_the_enlarged_page(editor):
    editor.zoom_to(editor.life_size * 3)
    x, y = editor.origin
    editor.on_press(400, 400)
    editor.on_motion(370, 380)
    editor.on_release()
    assert editor.origin == (x - 30, y - 20)


def test_the_middle_button_moves_the_page_from_under_a_picture(editor, picture):
    item = editor.add_image(picture)
    editor.fit_selected()
    editor.zoom_to(editor.life_size * 3)
    (x, y), box = editor.origin, item.box
    editor.on_middle_press(400, 400)
    editor.on_motion(370, 380)
    editor.on_release()
    assert editor.origin == (x - 30, y - 20) and item.box == box
    assert editor.selected is item


def test_hanging_over_the_edge_is_pointed_out_while_dragging(editor, picture):
    editor.add_image(picture)
    editor.on_press(*_screen_point(editor, 300, 400))
    editor.on_motion(*_screen_point(editor, 330, 450))
    assert not editor._readout
    editor.on_motion(*_screen_point(editor, 560, 450))
    assert "не сохранится" in editor._readout
    editor.on_release()
    assert not editor._readout


def test_an_enormous_zoom_renders_only_what_is_visible(editor, picture, tmp_path):
    editor.add_image(_two_tone(tmp_path / "a.png"))
    editor.zoom_to(editor.life_size * 6)
    editor.update()
    assert editor._page_photo.width() <= editor.canvas.winfo_width()
    assert editor._page_photo.height() <= editor.canvas.winfo_height()


# ---- history -------------------------------------------------------------------


def test_every_change_can_be_undone_and_repeated(editor, picture):
    editor.add_image(picture)
    states = [editor._snapshot().state()]
    changes = [
        lambda: _drag(editor, (300, 400), (350, 480)),
        lambda: editor.tilt_selected(25),
        lambda: editor.mirror_selected(),
        lambda: editor.set_background_dropped(editor.selected, False),
        lambda: editor.resize_selected(1.5),
        lambda: editor.rotate(1),
        lambda: editor.duplicate_selected(),
        lambda: editor.delete_selected(),
    ]
    for change in changes:
        change()
        states.append(editor._snapshot().state())
        assert states[-1] != states[-2]
    for state in reversed(states[:-1]):
        editor.undo()
        assert editor._snapshot().state() == state
    editor.undo()
    assert not editor.items and not editor.edited
    editor.undo()  # nothing left, nothing happens
    for state in states:
        editor.redo()
        assert editor._snapshot().state() == state
    editor.redo()


def test_undo_goes_to_the_page_it_changes(editor, picture):
    editor.add_image(picture)
    editor.step_page(2)
    editor.undo()
    assert editor.page == 0 or not editor.items


def test_redo_goes_to_the_page_it_changes(editor, picture):
    editor.add_image(picture)
    editor.step_page(1)
    editor.add_image(picture)
    editor.step_page(1)
    editor.undo()
    assert editor.page == 1
    editor.undo()
    assert editor.page == 0
    editor.step_page(2)
    for page in (0, 1):
        editor.redo()
        assert editor.page == page and editor.selected in (None, editor.items[page])
    editor.undo()
    assert editor.page == 1


def test_a_row_of_small_steps_is_one_change(editor, picture):
    item = editor.add_image(picture)
    box = item.box
    for _ in range(5):
        editor.nudge_selected(1, 0)
    assert item.box.x0 == pytest.approx(box.x0 + 5)
    editor.undo()
    assert editor.items[0].box == box


def test_undoing_to_what_was_saved_leaves_nothing_unsaved(editor, picture, tmp_path):
    editor.add_image(picture)
    save(editor, tmp_path / "out.pdf")
    assert not editor.unsaved
    editor.tilt_selected(10)
    assert editor.unsaved
    editor.undo()
    assert not editor.unsaved
    editor.undo()
    assert not editor.items


# ---- copies --------------------------------------------------------------------


def test_a_copy_keeps_everything_and_steps_aside(editor, picture):
    first = editor.add_image(picture)
    editor.tilt_selected(33)
    editor.mirror_selected()
    editor.copy_selected()
    second, third = editor.paste_copy(), editor.paste_copy()
    assert (second.angle, second.flipped) == (first.angle, first.flipped)
    assert second.box.width == first.box.width
    assert len({item.box for item in (first, second, third)}) == 3
    assert editor.selected is third


def test_a_copy_lands_in_the_same_place_of_another_page(editor, picture):
    first = editor.add_image(picture, centre=(200, 150))
    editor.copy_selected()
    editor.step_page(1)
    second = editor.paste_copy()
    assert second.page == 1 and second.box == first.box


def test_a_copy_does_not_miss_a_smaller_page(editor, picture):
    editor.add_image(picture, centre=(150, 720))
    editor.copy_selected()
    editor.step_page(1)
    editor.rotate(1)
    box = editor.paste_copy().box
    assert ((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2) == pytest.approx((400, 300))


def test_a_picture_can_be_cut_and_pasted_where_asked(editor, picture):
    item = editor.add_image(picture)
    editor.copy_selected()
    editor.delete_selected()
    again = editor.paste_copy(centre=(200, 300))
    assert again is not item and editor.items == [again]
    assert (again.box.x0 + again.box.x1) / 2 == pytest.approx(200)
