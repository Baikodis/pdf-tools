"""The window goes on living while pictures are read and documents are written.

`gate` holds the reading back, so that «meanwhile» is a moment a test can use and
not a matter of luck.
"""
import gc
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path

import numpy as np
import pymupdf
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    _session_root = tk.Tk()
    _session_root.withdraw()
except tk.TclError:  # pragma: no cover - only when no display is available
    pytest.skip("нет дисплея для Tk", allow_module_level=True)

from app import editor as editing  # noqa: E402
from app.main import build_ui  # noqa: E402
from app.picture import Picture  # noqa: E402
from waiting import corner_alpha, save, settle, wait  # noqa: E402

PAPER, INK = (236, 233, 228), (30, 40, 140)
# It used to be from 1 to 48 s. The goal is 0.2 s, but that is for a measurement on
# a quiet machine: a busy one alone may hold a test up for most of a second.
PAUSE = 1


def _pdf(path, pages=2):
    with pymupdf.open() as doc:
        for number in range(pages):
            doc.new_page(width=595, height=842).insert_text((60, 90), f"page {number}")
        doc.save(path)
    return path


def _signature(path, size=(300, 160)):
    image = Image.new("RGB", size, PAPER)
    image.paste(INK, (size[0] // 4, size[1] // 3, size[0] * 3 // 4, size[1] // 2))
    image.save(path)
    return path


def _photo(path, size):
    """A sheet photographed by a phone: paper with noise all over and a stamp."""
    noise = np.random.default_rng(3).normal(0, 4, (size[1], size[0], 1))
    pixels = np.clip(np.array(PAPER) + noise, 0, 255).astype(np.uint8)
    pixels[size[1] // 3:size[1] // 2, size[0] // 4:size[0] // 2] = INK
    Image.fromarray(pixels, "RGB").save(path, quality=92)
    return path


@pytest.fixture
def view(tmp_path):
    window = tk.Toplevel(_session_root)
    window.geometry("1000x760+0+0")
    built = build_ui(window)
    built.open_pdf(_pdf(tmp_path / "doc.pdf"))
    window.update()
    window.focus_force()
    window.update()
    yield built
    if window.winfo_exists():
        window.destroy()


@pytest.fixture
def said(monkeypatch):
    """Titles of the messages shown."""
    titles = []
    monkeypatch.setattr("app.main.tell",
                        lambda _parent, title, text, kind="info": titles.append(title))
    monkeypatch.setattr("app.main.ask_save", lambda _parent, name: "discard")
    return titles


class _Gate:
    def __init__(self, monkeypatch):
        self.reading, self.clearing = threading.Event(), threading.Event()
        load, clear = Picture.load, Picture.clear

        def held_load(picture):
            self.reading.wait(30)
            load(picture)

        def held_clear(picture):
            held_load(picture)
            self.clearing.wait(30)
            clear(picture)

        monkeypatch.setattr(Picture, "load", held_load)
        monkeypatch.setattr(Picture, "clear", held_clear)

    def open(self):
        self.reading.set()
        self.clearing.set()


@pytest.fixture
def gate(monkeypatch):
    built = _Gate(monkeypatch)
    yield built
    built.open()


def _seen(editor, x, y):
    """Colour of a point of the page as painted, read back from Tk."""
    editor.update()
    layer = editor._layer
    left = max(min(editor._piece(i)[1][0] for i in editor.items if i.page == editor.page), 0)
    top = max(min(editor._piece(i)[1][1] for i in editor.items if i.page == editor.page), 0)
    at = editor._on_canvas((x, y))
    return layer._PhotoImage__photo.get(int(at[0] - left), int(at[1] - top))


def _close_to(colour, other):
    return all(abs(a - b) < 14 for a, b in zip(colour, other))


def _longest_pause(root, action, over):
    """The longest gap between two beats of the main loop from `action` on."""
    gaps, last = [0.0], [time.perf_counter()]

    def beat():
        now = time.perf_counter()
        gaps.append(now - last[0])
        last[0] = now
        nonlocal pending
        pending = root.after(5, beat)

    pending = root.after(5, beat)
    action()
    wait(root, over)
    root.after_cancel(pending)
    return max(*gaps, time.perf_counter() - last[0])


# ---- what the user sees ----------------------------------------------------------


@pytest.mark.parametrize("size", [(4000, 3000), (6000, 4000)])
def test_a_large_photo_does_not_stop_the_window(view, tmp_path, size):
    photo = _photo(tmp_path / "photo.jpg", size)
    editor = view.editor
    pause = _longest_pause(
        view, lambda: view._dropped([photo]),
        lambda: editor.items and not editor.worker.busy,
    )
    assert pause < PAUSE
    assert editor.items[0].background_dropped and corner_alpha(editor.items[0]) == 0
    pause = _longest_pause(view, lambda: editor.zoom_to(editor.life_size * 3),
                           lambda: editor._painting is None)
    assert pause < PAUSE, "крупный масштаб раньше останавливал окно на полминуты"


def test_first_the_place_then_the_picture_then_no_background(view, tmp_path, gate):
    editor = view.editor
    item = editor.add_image(_signature(tmp_path / "sig.png"), centre=(300, 400))
    corner = item.box.x0 + 6, item.box.y0 + 6
    assert item.box.width == pytest.approx(225) and editor.selected is item
    assert _seen(editor, *corner) == (0xe9, 0xed, 0xf2), "спокойная заливка на месте картинки"

    gate.reading.set()
    wait(view, lambda: item.picture.image is not None)
    wait(view, lambda: _close_to(_seen(editor, *corner), PAPER))

    gate.clearing.set()
    settle(editor)
    assert _seen(editor, *corner) == (255, 255, 255), "фон исчез, видна страница"


@pytest.mark.parametrize("clicks", [10, 11])
def test_the_last_click_on_the_background_counts(view, tmp_path, gate, said, clicks):
    editor = view.editor
    item = editor.add_image(_signature(tmp_path / "sig.png"))
    for number in range(clicks):
        view.background_check.invoke()
        view.update()
        if number == 4:
            gate.reading.set()
    expected = clicks % 2 == 0
    assert view.drop_background.get() is expected
    gate.open()
    settle(editor)
    assert item.background_dropped is expected
    assert corner_alpha(item) == (0 if expected else 255)
    assert view.drop_background.get() is expected

    mask = item.picture.mask
    for _ in range(10):
        view.background_check.invoke()
        assert not editor.worker.busy, "после первого раза считать нечего"
    assert item.picture.mask is mask and item.background_dropped is expected
    assert not said


def test_a_picture_can_be_moved_before_it_is_read(view, tmp_path, gate):
    editor = view.editor
    item = editor.add_image(_signature(tmp_path / "sig.png"), centre=(300, 400))
    start = item.box
    x, y = editor._on_canvas((300, 400))
    editor.on_press(x, y)
    editor.on_motion(x + 30, y + 40, alt=True)
    gate.reading.set()
    wait(view, lambda: item.picture.image is not None)
    editor.on_motion(x + 60, y + 80, alt=True)
    gate.clearing.set()
    settle(editor)
    editor.on_motion(x + 90, y + 20, alt=True)
    editor.on_release()
    assert item.box.x0 - start.x0 == pytest.approx(90 / editor.zoom, abs=1)
    assert item.box.y0 - start.y0 == pytest.approx(20 / editor.zoom, abs=1)
    editor.undo()
    assert editor.items[0].box == start, "перенос – один шаг"
    editor.undo()
    assert not editor.items


def test_tilt_and_size_set_meanwhile_stay(view, tmp_path, gate):
    editor = view.editor
    item = editor.add_image(_signature(tmp_path / "sig.png"))
    editor.tilt_selected(25)
    editor.resize_selected(1.5)
    before = item.state()
    gate.open()
    settle(editor)
    assert item.state() == before


def test_history_keys_work_meanwhile(view, tmp_path, gate):
    editor, root = view.editor, view.winfo_toplevel()

    def press(*keys):
        for key in keys:
            root.event_generate(f"<{key}>")
            root.update()

    editor.add_image(_signature(tmp_path / "sig.png"))
    press("Control-KeyPress-d", "Control-KeyPress-c", "KeyPress-Delete")
    assert len(editor.items) == 1
    gate.reading.set()
    press("Control-KeyPress-z")
    assert len(editor.items) == 2
    press("Control-KeyPress-z", "Control-KeyPress-z")
    assert not editor.items
    gate.open()
    settle(editor)
    assert not editor.items, "отменённая картинка не возвращается сама"
    press("Control-KeyPress-y", "Control-KeyPress-y")
    assert len(editor.items) == 2 and len({id(i.picture) for i in editor.items}) == 1
    press("Control-KeyPress-y")
    assert len(editor.items) == 1
    press("Control-KeyPress-v")
    assert len(editor.items) == 2
    assert all(corner_alpha(item) == 0 for item in editor.items)


def test_a_deleted_picture_stays_deleted(view, tmp_path, gate):
    editor = view.editor
    editor.add_image(_signature(tmp_path / "sig.png"))
    view.delete()
    gate.open()
    settle(editor)
    assert not editor.items and editor.selected is None
    assert not view.picture_tools.winfo_ismapped()


def test_a_copy_is_pasted_at_once_whatever_the_clipboard_is_doing(view, tmp_path, monkeypatch, gate):
    """Our copy is still being packed for other programs."""
    state = [7]
    monkeypatch.setattr("app.clipboard.sequence", lambda: state[0])
    monkeypatch.setattr("app.clipboard.pictures", lambda: pytest.fail("чужого там нет"))

    def put(data, since):
        assert since == 7
        state[0] = 8
        time.sleep(0.2)  # the clipboard is ours already, the window does not know yet
        return 8

    monkeypatch.setattr("app.clipboard.put", put)
    editor = view.editor
    editor.add_image(_signature(tmp_path / "sig.png"))
    view.copy()
    view.paste()
    assert len(editor.items) == 2, "своя копия вставляется сразу"
    gate.open()
    wait(view, lambda: state[0] == 8)
    view.paste()
    settle(editor)
    view.paste()
    assert len(editor.items) == 4
    assert len({id(item.picture) for item in editor.items}) == 1


def test_only_the_last_copy_reaches_other_programs(view, tmp_path, monkeypatch, gate):
    offered = []
    monkeypatch.setattr("app.clipboard.put", lambda data, since: offered.append(data))
    editor = view.editor
    editor.add_image(_signature(tmp_path / "sig.png"))
    view.copy()
    view.copy()
    gate.open()
    settle(editor)
    assert len(offered) == 1


def test_a_large_foreign_picture_is_pasted_without_a_pause(view, tmp_path, monkeypatch):
    photo = Image.open(_photo(tmp_path / "photo.png", (4000, 3000)))
    monkeypatch.setattr("app.clipboard.pictures", lambda: [photo])
    editor = view.editor
    pause = _longest_pause(view, view.paste, lambda: editor.items and not editor.worker.busy)
    assert pause < PAUSE
    assert editor.items[0].picture.size == (4000, 3000)
    assert corner_alpha(editor.items[0]) == 0


def test_nothing_reaches_the_next_document(view, tmp_path, monkeypatch, said, gate):
    editor = view.editor
    editor.add_image(_signature(tmp_path / "sig.png"))
    monkeypatch.setattr("app.clipboard.pictures", lambda: [Image.new("RGB", (50, 50))])
    editor.copied = None
    view.paste()
    view.open_pdf(_pdf(tmp_path / "other.pdf", pages=1))
    gate.open()
    settle(editor)
    assert editor.pages == 1 and not editor.items
    assert not editor.unsaved and not said


@pytest.mark.parametrize("dropped", [True, False])
def test_saving_right_away_waits_for_the_background(view, tmp_path, gate, dropped):
    editor = view.editor
    item = editor.add_image(_signature(tmp_path / "sig.png"), centre=(300, 400))
    editor.set_background_dropped(item, dropped)
    threading.Timer(0.3, gate.open).start()
    out = save(editor, tmp_path / "out.pdf")
    with pymupdf.open(out) as doc:
        look = doc[0].get_pixmap()
    corner = look.pixel(round(item.box.x0 + 6), round(item.box.y0 + 6))
    middle = look.pixel(round(item.box.x0 + 100), round(item.box.y0 + 50))
    assert _close_to(corner, (255, 255, 255) if dropped else PAPER)
    assert _close_to(middle, INK)
    assert not editor.unsaved


@pytest.mark.parametrize("dropped", [True, False])
def test_word_right_away_waits_for_the_background(view, tmp_path, gate, dropped):
    import io
    import zipfile

    editor = view.editor
    item = editor.add_image(_signature(tmp_path / "sig.png"))
    editor.set_background_dropped(item, dropped)
    view.export()
    dialog, out = view.export_dialog, tmp_path / "out.docx"
    dialog._convert_into(str(out))
    assert dialog.preparing
    threading.Timer(0.3, gate.open).start()
    wait(view, lambda: not dialog.preparing and dialog.job is None)
    with zipfile.ZipFile(out) as packed:
        name, = (n for n in packed.namelist() if n.startswith("word/media/"))
        picture = Image.open(io.BytesIO(packed.read(name))).convert("RGBA")
    assert picture.getpixel((4, 4))[3] == (0 if dropped else 255)


def test_an_uneven_background_is_explained_when_it_was_asked_for(view, tmp_path, said, gate):
    noise = np.random.default_rng(1).integers(0, 255, (100, 200, 3), dtype=np.uint8)
    path = tmp_path / "noise.png"
    Image.fromarray(noise, "RGB").save(path)
    editor = view.editor
    item = editor.add_image(path)
    view.background_check.invoke()
    view.background_check.invoke()  # asked for in so many words
    assert item.background_dropped and view.drop_background.get()
    gate.open()
    settle(editor)
    assert said == ["Фон не однотонный"]
    assert not item.background_dropped and view.drop_background.get() is False
    editor.undo()
    assert not editor.items, "щелчки, которые ничего не изменили, – не шаги истории"


def test_a_file_cut_short_leaves_no_trace(view, tmp_path, said):
    editor = view.editor
    first = editor.add_image(_signature(tmp_path / "sig.png"))
    settle(editor)
    editor.tilt_selected(10)
    editor.undo()
    broken = _photo(tmp_path / "cut.jpg", (900, 600))
    broken.write_bytes(broken.read_bytes()[:20_000])
    view._dropped([broken])
    wait(view, lambda: said)
    settle(editor)
    assert said == ["Не открылась картинка"]
    assert len(editor.items) == 1 and editor.items[0].picture is first.picture
    editor.redo()
    assert editor.items[0].angle == 10, "отменённое до вставки можно вернуть"
    editor.undo()
    editor.undo()
    assert not editor.items
    editor.redo()
    assert len(editor.items) == 1


def test_a_refused_picture_is_explained_in_plain_words(view, tmp_path, monkeypatch):
    told = []
    monkeypatch.setattr("app.main.tell", lambda _parent, _title, text, kind="info": told.append(text))
    avif = tmp_path / "from_browser.avif"  # the .exe has no codec for it
    avif.write_bytes(b"\0\0\0\x1cftypavif\0\0\0\0mif1avifmiaf" + bytes(200))
    monkeypatch.setattr("app.main.filedialog.askopenfilename", lambda **_kind: str(avif))
    view.pick_image()
    wait(view, lambda: told)
    cut = _photo(tmp_path / "cut.jpg", (900, 600))
    cut.write_bytes(cut.read_bytes()[:20_000])
    view._dropped([cut])
    wait(view, lambda: len(told) == 2)
    assert told[0].startswith("from_browser.avif: этот формат") and "PNG" in told[0]
    assert told[1] == "cut.jpg: файл повреждён или скачан не до конца."


def test_a_broken_picture_changed_meanwhile_leaves_no_trace(view, tmp_path, said, gate):
    editor = view.editor
    broken = _photo(tmp_path / "cut.jpg", (900, 600))
    broken.write_bytes(broken.read_bytes()[:20_000])
    editor.rotate(1)
    editor.add_image(broken)
    editor.nudge_selected(5, 5)
    editor.copy_selected()
    editor.paste_copy()
    editor.rotate(1)
    x, y = editor._on_canvas((100, 100))
    editor.on_press(x, y)
    gate.open()
    settle(editor)
    editor.on_release()
    assert said == ["Не открылась картинка"]
    assert not editor.items and editor.copied is None and editor.turns[0] == 2
    editor.undo()
    assert editor.turns[0] == 1
    editor.undo()
    assert not editor.edited


# ---- while a PDF is written --------------------------------------------------------


@pytest.fixture
def held_save(monkeypatch):
    """The writing process seems to work until let go."""
    from app import jobs

    go = threading.Event()
    poll = jobs.SaveJob.poll
    monkeypatch.setattr(
        jobs.SaveJob, "poll", lambda job: poll(job) if go.is_set() else jobs.Update()
    )
    yield go
    go.set()


def _start_saving(view, monkeypatch, target):
    monkeypatch.setattr("app.main.filedialog.asksaveasfilename", lambda **k: str(target))
    view.save()
    view.update()


def test_changes_made_while_writing_stay_unsaved(view, tmp_path, monkeypatch, held_save):
    editor = view.editor
    view.rotate(1)
    _start_saving(view, monkeypatch, tmp_path / "out.pdf")
    assert view.notice_text.cget("text") == "Сохраняю PDF…" and view.notice.winfo_ismapped()
    assert not view.open_button.winfo_ismapped()
    assert view.save_button.instate(["disabled"])
    editor.add_image(_signature(tmp_path / "sig.png"))
    view.update()
    assert view.notice.winfo_ismapped(), "полоса держится до конца записи"
    held_save.set()
    wait(view, lambda: not view.saving)
    assert view.notice_text.cget("text") == (
        "PDF сохранён: out.pdf. Правки, сделанные во время записи, в файл не попали")
    view.update()
    assert view.open_button.winfo_ismapped() and view.folder_button.winfo_ismapped()
    assert not view.save_button.instate(["disabled"])
    assert editor.unsaved
    with pymupdf.open(tmp_path / "out.pdf") as doc:
        assert doc[0].rotation == 90 and not doc[0].get_images()
    editor.undo()
    assert not editor.unsaved


def test_closing_waits_for_the_file(view, tmp_path, monkeypatch, held_save):
    window = view.winfo_toplevel()
    view.rotate(1)
    _start_saving(view, monkeypatch, tmp_path / "out.pdf")
    view.close()
    view.update()
    assert window.winfo_exists() and view.notice_text.cget("text") == "Сохраняю PDF…"
    held_save.set()
    wait(_session_root, lambda: not window.winfo_exists())
    with pymupdf.open(tmp_path / "out.pdf") as doc:
        assert doc[0].rotation == 90
    assert not list(tmp_path.glob("*.part"))


def test_another_pdf_waits_for_the_file(view, tmp_path, monkeypatch, held_save):
    view.rotate(1)
    _start_saving(view, monkeypatch, tmp_path / "out.pdf")
    other = _pdf(tmp_path / "other.pdf", pages=5)
    assert view.open_pdf(other) is False
    assert view.editor.pages == 2
    held_save.set()
    wait(view, lambda: view.editor.pages == 5)
    assert (tmp_path / "out.pdf").exists() and not view.saving


def test_a_failed_save_says_so_and_keeps_everything(view, tmp_path, monkeypatch, said):
    old = tmp_path / "out.pdf"
    old.write_bytes(b"what was there before")
    view.rotate(1)
    source = view.editor.pdf_path
    source.write_bytes(b"spoilt")
    _start_saving(view, monkeypatch, old)
    view.close()
    wait(view, lambda: not view.saving)
    assert said == ["Не сохранилось"]
    assert view.winfo_exists(), "закрывать окно после неудачи нельзя"
    assert view.editor.unsaved and not view.notice.winfo_ismapped()
    assert old.read_bytes() == b"what was there before"
    assert not list(tmp_path.glob("*.part"))


# ---- the end of the program --------------------------------------------------------

PROGRAM = """
import sys
sys.path[:0] = [{root!r}]
from app import main
main.ask_save = lambda _parent, name: "discard"
main.filedialog.asksaveasfilename = lambda **k: {out!r}
root = main.build_window()
view = next(c for c in root.winfo_children() if hasattr(c, "editor"))
view.open_pdf({pdf!r})
view._dropped([main.Path({photo!r})])
{steps}
root.mainloop()
print("the end")
"""


@pytest.mark.parametrize("steps", [
    "root.after({delay}, view.close)",
    "root.after(100, view.save)\nroot.after({delay} + 120, view.close)",
])
@pytest.mark.parametrize("delay", [0, 60, 400, 1500])
def test_closing_at_any_moment_ends_the_program_cleanly(tmp_path, steps, delay):
    out = tmp_path / "out.pdf"
    script = PROGRAM.format(
        root=str(Path(__file__).resolve().parents[1]), out=str(out),
        pdf=str(_pdf(tmp_path / "doc.pdf")),
        photo=str(_photo(tmp_path / "photo.jpg", (3000, 2000))),
        steps=steps.format(delay=delay),
    )
    temp = tmp_path / "temp"
    temp.mkdir()
    import os

    ended = subprocess.run(
        [sys.executable, "-X", "faulthandler", "-c", script], capture_output=True,
        text=True, timeout=120, env={**os.environ, "TMPDIR": str(temp), "TEMP": str(temp)},
    )
    assert (ended.returncode, ended.stdout.strip(), ended.stderr) == (0, "the end", "")
    assert not list(tmp_path.glob("*.part"))
    assert not list(temp.glob("pdftools-*")), "временные файлы остались"
    if "save" in steps:
        with pymupdf.open(out) as doc:
            assert len(doc[0].get_images()) == 1


# ---- endurance ---------------------------------------------------------------------


def _memory():
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmRSS"):
            return int(line.split()[1]) // 1024


@pytest.mark.skipif(sys.platform != "linux", reason="память читается из /proc")
def test_a_hundred_pictures_in_a_row(view, tmp_path, said):
    """Tk objects are thrown away by the hundred while the threads are at work: with
    the cycle collector left to them, this is where the program used to crash."""
    photo = _photo(tmp_path / "photo.jpg", (2000, 1500))
    editor = view.editor

    class Knot:  # garbage only the cycle collector can take, with Tk inside
        def __init__(self):
            self.me, self.variable = self, tk.StringVar(view)

    def cycle(number):
        item = editor.add_image(photo)
        Knot()
        view.update()
        if number % 3 == 0:
            editor.set_background_dropped(item, False)
        if number % 2:
            settle(editor)
        editor.copy_selected()
        editor.set_background_dropped(item, not item.background_dropped)
        view.update()
        view.delete()
        if number % 5 == 0:
            editor.undo()
            editor.undo()
        if number % 10 == 0:
            gc.collect()

    for number in range(20):
        cycle(number)
    settle(editor)
    before = _memory()
    for number in range(100):
        cycle(number)
    settle(editor)
    assert not said and not gc.isenabled()
    # Fifty steps back may each hold a photo of 12 MB.
    assert _memory() - before < 900
    view.open_pdf(_pdf(tmp_path / "other.pdf"))
    editor.copied = None
    gc.collect()
    assert len([o for o in gc.get_objects() if isinstance(o, Picture)]) <= 1


def test_history_lets_go_of_the_oldest_photos(view, tmp_path, monkeypatch):
    monkeypatch.setattr(editing, "HISTORY_WEIGHT", 300 * 160 * 8 * 3)
    editor = view.editor
    for number in range(8):
        editor.add_image(_signature(tmp_path / f"{number}.png"))
        settle(editor)
        editor.delete_selected()
    held = {id(item.picture) for step in editor._undo for item in step.items}
    assert 1 <= len(held) <= 4
    editor.undo()
    assert len(editor.items) == 1, "последнее удаление отменяется всегда"
