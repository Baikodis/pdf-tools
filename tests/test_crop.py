"""A cropped picture: what remains stays where it was, everywhere the same."""
import io
import sys
import tkinter as tk
import zipfile
from pathlib import Path

import pymupdf
import pytest
from PIL import Image, ImageChops

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    _session_root = tk.Tk()
    _session_root.withdraw()
except tk.TclError:  # pragma: no cover - only when no display is available
    pytest.skip("нет дисплея для Tk", allow_module_level=True)

from app.editor import PageEditor  # noqa: E402
from app.main import build_ui  # noqa: E402
from waiting import save, settle, wait  # noqa: E402

CROP = (100, 40, 340, 170)


@pytest.fixture
def pdf(tmp_path):
    path = tmp_path / "doc.pdf"
    with pymupdf.open() as doc:
        doc.new_page(width=600, height=800)
        doc.save(path)
    return path


@pytest.fixture
def editor(pdf):
    window = tk.Toplevel(_session_root)
    window.geometry("900x700+0+0")
    built = PageEditor(window)
    built.pack(fill="both", expand=True)
    window.update()
    built.open_pdf(pdf)
    window.update()
    yield built
    window.destroy()


def _patches(size=(400, 200)):
    """Every place of it looks different from its neighbours."""
    image = Image.new("RGB", size)
    for x in range(0, size[0], 40):
        for y in range(0, size[1], 40):
            colour = (x * 110 // size[0], y * 110 // size[1], 0)
            if (x + y) // 40 % 2:  # light ones between them: a shift shows at once
                colour = tuple(255 - c for c in colour)
            image.paste(colour, (x, y, x + 40, y + 40))
    return image


def _drawn(editor):
    """The page as painted, by Tk itself."""
    editor.select(None)
    settle(editor)
    size = editor.canvas.winfo_width(), editor.canvas.winfo_height()
    shown = Image.new("RGB", size, "white")
    x, y = (int(at) for at in editor.canvas.coords(editor.canvas.find_all()[1]))
    from PIL import ImageTk

    shown.paste(ImageTk.getimage(editor._layer).convert("RGB"), (x, y))
    return shown


def _differ(one, other):
    grey = ImageChops.difference(one, other).convert("L")
    return sum(grey.histogram()[60:]) / (one.width * one.height)


@pytest.mark.parametrize("vertically", [None, False, True])
@pytest.mark.parametrize("angle", [0, 90, 180, 270, 33, -70])
def test_what_remains_does_not_move(editor, angle, vertically):
    item = editor.add_image(_patches(), drop_background=False, centre=(300, 400))
    if vertically is not None:
        editor.mirror_selected(vertically)
    editor.tilt_selected(item.angle + angle)
    whole = _drawn(editor)
    editor.select(item)
    editor.crop_selected(CROP)
    assert item.crop == CROP
    assert item.box.width == pytest.approx(240 * .75) and item.box.height == pytest.approx(130 * .75)
    cropped = _drawn(editor)

    from app import geometry as geo

    # Everything inside the new outline is as it was.
    mask = Image.new("L", whole.size, 0)
    from PIL import ImageDraw

    corners = geo.corners(geo.grown(item.box, 0.94), item.angle)
    ImageDraw.Draw(mask).polygon(
        [editor._on_canvas(corners[name]) for name in ("nw", "ne", "se", "sw")], fill=255
    )
    blank = Image.new("RGB", whole.size)
    assert _differ(Image.composite(whole, blank, mask),
                   Image.composite(cropped, blank, mask)) < 0.004
    # And nothing outside of it is left.
    corners = geo.corners(geo.grown(item.box, 1.06), item.angle)
    ImageDraw.Draw(mask).polygon(
        [editor._on_canvas(corners[name]) for name in ("nw", "ne", "se", "sw")], fill=255
    )
    white = Image.new("RGB", whole.size, "white")
    assert _differ(Image.composite(white, cropped, mask), white) < 0.001


def test_cropping_is_one_step_and_can_be_taken_back(editor):
    item = editor.add_image(_patches(), centre=(300, 400))
    settle(editor)
    editor.tilt_selected(20)
    box, state = item.box, editor.state()
    editor.crop_selected(CROP)
    editor.crop_selected((150, 60, 300, 150))
    assert item.box.width == pytest.approx(150 * .75)
    editor.crop_selected((0, 0, 400, 200))
    assert item.crop is None, "вся картинка – значит без обрезки"
    for name in ("x0", "y0", "x1", "y1"):
        assert getattr(item.box, name) == pytest.approx(getattr(box, name))
    editor.undo()
    editor.undo()
    assert editor.items[0].crop == CROP
    editor.undo()
    assert editor.state() == state
    editor.redo()
    assert editor.items[0].crop == CROP


@pytest.mark.parametrize("asked,got", [
    ((-50, -9, 200, 900), (0, 0, 200, 200)),
    ((399.6, 10, 390, 5), (399, 10, 400, 11)),
    ((10.4, 20.6, 99.5, 101.2), (10, 21, 100, 101)),
])
def test_a_crop_stays_within_the_picture(editor, asked, got):
    item = editor.add_image(_patches())
    editor.crop_selected(asked)
    assert item.crop == got and item.box.width > 0 and item.box.height > 0


def test_the_same_crop_again_is_not_a_step(editor):
    editor.add_image(_patches())
    editor.crop_selected(CROP)
    steps = len(editor._undo)
    editor.crop_selected(CROP)
    assert len(editor._undo) == steps


@pytest.mark.parametrize("change", [
    lambda e: None, lambda e: e.tilt_selected(30), lambda e: e.mirror_selected(),
    lambda e: (e.tilt_selected(-65), e.mirror_selected(vertically=True)),
    lambda e: e.rotate(1),
])
def test_screen_and_saved_file_agree(editor, tmp_path, change):
    from app.pdfops import page_image

    item = editor.add_image(_patches((1600, 800)), drop_background=False, centre=(300, 400))
    editor.crop_selected((400, 160, 1360, 680))
    change(editor)
    shown = _drawn(editor)
    out = save(editor, tmp_path / "out.pdf")
    saved = Image.new("RGB", shown.size, "white")
    saved.paste(page_image(out, 0, editor.zoom), editor.origin)
    # The desk around the page is not in the file.
    left, top = editor.origin
    page = (left, top, left + round(editor.page_pt[0] * editor.zoom),
            top + round(editor.page_pt[1] * editor.zoom))
    assert _differ(shown.crop(page), saved.crop(page)) < 0.01
    assert item.crop


def test_the_cropped_away_part_is_not_in_the_files(pdf, tmp_path):
    """Neither in the PDF nor in Word nor on the clipboard."""
    window = tk.Toplevel(_session_root)
    try:
        view = build_ui(window)
        view.open_pdf(pdf)
        image = Image.new("RGB", (400, 200), (250, 10, 10))
        image.paste((10, 10, 250), (200, 0, 400, 200))
        item = view.editor.add_image(image, drop_background=False)
        view.editor.crop_selected((200, 0, 400, 200))
        out = save(view.editor, tmp_path / "out.pdf")
        view.export()
        dialog, word = view.export_dialog, tmp_path / "out.docx"
        dialog._convert_into(str(word))
        wait(view, lambda: not dialog.preparing and dialog.job is None)
        look = item.look()
        copy = view.editor.copy_selected()
        view.editor.paste_copy()
        assert view.editor.selected.crop == copy.crop == (200, 0, 400, 200)
    finally:
        window.destroy()

    with pymupdf.open(out) as doc:
        stored = Image.open(io.BytesIO(doc.extract_image(doc[0].get_images()[0][0])["image"]))
    with zipfile.ZipFile(word) as packed:
        name, = (n for n in packed.namelist() if n.startswith("word/media/"))
        in_word = Image.open(io.BytesIO(packed.read(name)))
    for picture in (stored, in_word, look):
        assert picture.width == pytest.approx(picture.height, abs=1)
        reds = picture.convert("RGB").getchannel("R").histogram()
        assert not sum(reds[60:]), "отрезанное осталось в файле"
