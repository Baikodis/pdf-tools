"""Window-level checks: opening, turning, button states, the Word export window."""
import os
import sys
import time
import tkinter as tk
import tkinter.ttk
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import dnd  # noqa: E402

try:
    # The same kind of root the program itself makes, so tkdnd really loads.
    _session_root, _DROPS_AVAILABLE = dnd.make_root()
    _session_root.withdraw()
except tk.TclError:  # pragma: no cover
    pytest.skip("нет дисплея для Tk", allow_module_level=True)

from app.main import build_ui, shortened  # noqa: E402
from waiting import corner_alpha, save, settle, wait  # noqa: E402


def _pdf(tmp_path, pages=3, with_text=True):
    path = tmp_path / f"doc{pages}{with_text}.pdf"
    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page(width=595, height=842)
        if with_text:
            page.insert_text((60, 80), f"page {i}", fontsize=12)
    doc.save(path)
    doc.close()
    return path


@pytest.fixture
def window():
    """One Tk interpreter for the whole file: a fresh Tk per test exhausts Tcl
    and takes the run down with SIGILL somewhere past the sixtieth window."""
    frame = tk.Toplevel(_session_root)
    frame.geometry("1040x760")
    view = build_ui(frame)
    frame.update()
    yield frame, view
    frame.destroy()


class _Said(list):
    """Titles of the messages shown; what they said is in `texts`."""

    def __init__(self):
        super().__init__()
        self.texts = []


@pytest.fixture
def said(monkeypatch):
    messages = _Said()

    def tell(_parent, title, text, kind="info"):
        messages.append(title)
        messages.texts.append(text)

    monkeypatch.setattr("app.main.tell", tell)
    monkeypatch.setattr("app.export.tell", tell)
    return messages


def _export(view, pdf):
    """Open a document and the «Экспорт в Word» window for it."""
    assert view.open_pdf(pdf)
    view.export()
    return view.export_dialog


@pytest.fixture
def convert(window, tmp_path):
    return _export(window[1], _pdf(tmp_path, pages=4))


def test_opening_a_pdf_names_it_and_counts_pages(window, tmp_path):
    root, view = window
    view.open_pdf(_pdf(tmp_path, pages=5))
    root.update()
    assert view.file_label.cget("text") == "doc5True.pdf"
    assert view.page_label.cget("text") == "1 из 5"
    assert "doc5True.pdf" in root.title()


def test_scan_without_text_layer_is_called_out(window, tmp_path):
    convert = _export(window[1], _pdf(tmp_path, pages=2, with_text=False))
    assert "скан" in convert.note.cget("text").lower()


def test_text_pdf_shows_no_warning(convert):
    assert convert.note.cget("text") == ""


def test_whole_document_ignores_the_range_fields(convert):
    assert convert.last.get() == "4"
    convert.first.set("3")
    assert convert._page_range() == (0, None)


def test_explicit_range_is_converted_to_zero_based(convert):
    convert.all_pages.set(False)
    convert.first.set("2")
    convert.last.set("3")
    assert convert._page_range() == (1, 3)


@pytest.mark.parametrize(
    "first,last", [("0", "3"), ("2", "9"), ("3", "2"), ("x", "2")]
)
def test_bad_ranges_are_rejected(convert, first, last):
    convert.all_pages.set(False)
    convert.first.set(first)
    convert.last.set(last)
    with pytest.raises(ValueError):
        convert._page_range()


def test_range_fields_follow_the_choice(convert):
    convert.all_pages.set(False)
    convert._toggle_range()
    assert str(convert.first_entry.cget("state")) == "normal"
    convert.all_pages.set(True)
    convert._toggle_range()
    assert str(convert.first_entry.cget("state")) == "disabled"


def test_buttons_wake_up_only_after_a_pdf_is_open(window, tmp_path):
    root, images = window
    buttons = (images.add_button, images.save_button, images.word_button,
               images.left_button, images.right_button)
    assert {str(b.cget("state")) for b in buttons} == {"disabled"}
    assert images.welcome.winfo_ismapped()
    images.open_pdf(_pdf(tmp_path, pages=2))
    root.update()
    assert {str(b.cget("state")) for b in buttons} == {"normal"}
    assert not images.welcome.winfo_ismapped()


def test_page_label_tracks_flipping(window, tmp_path):
    root, images = window
    images.open_pdf(_pdf(tmp_path, pages=3))
    images.flip(1)
    root.update()
    assert images.page_label.cget("text") == "2 из 3"
    assert str(images.forward_button.cget("state")) == "normal"
    images.flip(1)
    assert str(images.forward_button.cget("state")) == "disabled"


def test_delete_key_removes_the_selection(window, tmp_path):
    root, images = window
    images.open_pdf(_pdf(tmp_path, pages=1))
    picture = tmp_path / "pic.png"
    Image.new("RGB", (120, 90), (0, 160, 0)).save(picture)
    images.editor.add_image(picture)
    root.update()
    root.event_generate("<Delete>")
    root.update()
    assert images.editor.items == []


class _FakeDrop:
    """Stands in for the tkdnd event, which carries the pointer position."""

    def __init__(self, x_root=0, y_root=0):
        self.x_root = x_root
        self.y_root = y_root


def _picture(tmp_path, name="pic.png", colour=(0, 160, 0)):
    path = tmp_path / name
    Image.new("RGB", (200, 100), colour).save(path)
    return path


def test_drag_and_drop_is_actually_switched_on(window):
    _, images = window
    assert images.drops_work, "tkdnd не подключился — перетаскивание работать не будет"
    assert "перетащите" in images.welcome_title.cget("text").lower()


def test_dropping_a_pdf_opens_it(window, tmp_path):
    root, images = window
    images._dropped([_pdf(tmp_path, pages=2)], _FakeDrop())
    settle(images.editor)
    assert images.editor.pages == 2
    assert str(images.save_button.cget("state")) == "normal"


def test_dropping_a_picture_adds_it(window, tmp_path):
    root, images = window
    images.open_pdf(_pdf(tmp_path, pages=1))
    root.update()
    images._dropped([_picture(tmp_path)], _FakeDrop())
    settle(images.editor)
    assert len(images.editor.items) == 1


def test_dropping_pdf_and_picture_together_does_both(window, tmp_path):
    root, images = window
    images._dropped([_pdf(tmp_path, pages=1), _picture(tmp_path)], _FakeDrop())
    settle(images.editor)
    assert images.editor.pages == 1
    assert len(images.editor.items) == 1


def test_dropped_picture_lands_where_it_was_dropped(window, tmp_path):
    root, images = window
    images.open_pdf(_pdf(tmp_path, pages=1))
    root.update()
    canvas = images.editor.canvas
    x_root = canvas.winfo_rootx() + images.editor.origin[0] + 40
    y_root = canvas.winfo_rooty() + images.editor.origin[1] + 40
    images._dropped([_picture(tmp_path)], _FakeDrop(x_root, y_root))
    settle(images.editor)

    box = images.editor.items[0].box
    centre_x = (box.x0 + box.x1) / 2
    centre_y = (box.y0 + box.y1) / 2
    expected_x, expected_y = images.editor._to_points(
        images.editor.origin[0] + 40, images.editor.origin[1] + 40
    )
    # Clamping may slide it back onto the page, so allow the box's own half-size.
    assert abs(centre_x - expected_x) <= box.width / 2 + 1
    assert abs(centre_y - expected_y) <= box.height / 2 + 1


def test_dropping_a_picture_without_a_pdf_says_so(window, tmp_path, said):
    _, images = window
    images._dropped([_picture(tmp_path)], _FakeDrop())
    settle(images.editor)
    assert said == ["Сначала PDF"]
    assert images.editor.items == []


def test_dropping_junk_is_explained(window, tmp_path, said):
    _, images = window
    junk = tmp_path / "notes.txt"
    junk.write_text("hello")
    images._dropped([junk], _FakeDrop())
    settle(images.editor)
    assert said == ["Не тот файл"]


def test_background_switch_follows_the_selected_picture(window, tmp_path):
    root, images = window
    images.open_pdf(_pdf(tmp_path, pages=1))
    root.update()
    images._dropped([_picture(tmp_path)], _FakeDrop())
    settle(images.editor)

    assert images.picture_tools.winfo_ismapped()
    assert images.drop_background.get() is True, "однотонный фон снимается сразу"

    images.drop_background.set(False)
    images.apply_background_choice()
    assert corner_alpha(images.editor.items[0]) == 255

    images.drop_background.set(True)
    images.apply_background_choice()
    assert corner_alpha(images.editor.items[0]) == 0


def test_switch_explains_itself_on_a_busy_picture(window, tmp_path, said):
    import numpy as np

    root, images = window
    images.open_pdf(_pdf(tmp_path, pages=1))
    noisy = tmp_path / "noisy.png"
    Image.fromarray(
        np.random.randint(0, 255, (100, 200, 3), dtype=np.uint8), "RGB"
    ).save(noisy)
    images._dropped([noisy], _FakeDrop())
    settle(images.editor)
    assert images.drop_background.get() is False

    images.drop_background.set(True)
    images.apply_background_choice()
    assert said == ["Фон не однотонный"]
    assert images.drop_background.get() is False, "галка должна вернуться назад"


def test_blank_pages_are_listed_by_number(window, tmp_path, cyrillic_font):
    from conftest import write_pdf

    convert = _export(window[1], write_pdf(
        tmp_path / "gaps.pdf", ["Согласие", None, "Подпись", None], cyrillic_font
    ))
    note = convert.note.cget("text")
    assert "2, 4" in note, f"должны быть названы пустые страницы, а не проценты: {note}"
    assert "%" not in note


def test_no_note_when_every_page_has_text(window, tmp_path, cyrillic_font):
    from conftest import write_pdf

    convert = _export(window[1], write_pdf(tmp_path / "full.pdf", ["Первая", "Вторая"], cyrillic_font))
    assert convert.note.cget("text") == ""


def test_conversion_defaults_to_the_readable_mode(convert):
    """The default is the plain flow of formatted paragraphs."""
    assert convert.mode.get() == "rich"
    note = convert.mode_note.cget("text").lower()
    assert "шрифт" in note and "выравнивание" in note


def test_mode_note_changes_with_the_mode(convert):
    convert.mode.set("text")
    convert._explain_mode()
    assert "без всякого оформления" in convert.mode_note.cget("text").lower()


def test_only_two_modes_are_offered(convert):
    assert [mode for mode, _label in convert.MODES] == ["rich", "text"]


def test_full_result_reports_plainly(convert):
    convert._finish("C:/out.docx", 1.0)
    assert convert.status.cget("text") == "Готово: out.docx"


def test_partial_result_is_reported_not_hidden(convert, said):
    convert._finish("C:/out.docx", 0.42)
    assert said == ["Готово, но не полностью"]
    assert "42%" in said.texts[0] and "C:/out.docx" in said.texts[0]


def test_shuffled_text_is_reported_even_at_full_volume(convert, said):
    """Every letter arrived and the document still reads as nonsense - the count
    of letters says 100%, so only the reading order gives it away."""
    convert._finish("C:/out.docx", 1.0, 0.47)
    assert "порядке" in said.texts[0]


def test_correct_order_is_not_complained_about(convert, said):
    convert._finish("C:/out.docx", 1.0, 1.0)
    assert not said, "порядок в порядке – жаловаться не на что"
    assert "Готово" in convert.status.cget("text")


def test_closing_the_window_mid_conversion_is_survivable(tmp_path, cyrillic_font):
    """Nobody waits politely: the window can be shut while the converter runs."""
    from conftest import write_pdf

    root = tk.Toplevel(_session_root)
    view = build_ui(root)
    root.update()
    convert = _export(
        view, write_pdf(tmp_path / "doc.pdf", ["Согласие"] * 3, cyrillic_font)
    )
    convert._convert_into(str(tmp_path / "out.docx"))
    root.update()
    job = convert.job
    root.destroy()

    # The pending after() callback must not blow up on the dead widget, and the
    # child must not be left running.
    for _ in range(40):
        _session_root.update()
        time.sleep(0.05)
        if job is not None and job.process.poll() is not None:
            break
    assert job is None or job.process.poll() is not None, "дочерний процесс остался жив"


def test_open_buttons_are_hidden_until_something_is_saved(window, convert):
    root, view = window
    root.update()
    assert not convert.open_button.winfo_ismapped()
    assert not convert.folder_button.winfo_ismapped()
    assert not view.open_button.winfo_ismapped()


def test_saved_pdf_can_be_opened_from_the_window(window, tmp_path, monkeypatch):
    root, images = window
    images.open_pdf(_pdf(tmp_path, pages=1))
    root.update()
    images._dropped([_picture(tmp_path)], _FakeDrop())
    settle(images.editor)

    target = tmp_path / "signed.pdf"
    monkeypatch.setattr("app.main.filedialog.asksaveasfilename", lambda **k: str(target))
    images.save()
    wait(root, lambda: not images.saving)

    assert images.open_button.winfo_ismapped()
    opened = {}
    monkeypatch.setattr("app.openfile.open_file", lambda path: opened.update(path=path))
    images.open_saved()
    assert opened["path"] == str(target)


def test_converted_word_can_be_opened_and_revealed(convert, monkeypatch):
    convert._finish("C:/out.docx", 1.0)

    convert.update()
    assert convert.open_button.winfo_ismapped()
    calls = {}
    monkeypatch.setattr("app.openfile.open_file", lambda p: calls.update(open=p))
    monkeypatch.setattr("app.openfile.show_in_folder", lambda p: calls.update(folder=p))
    convert.open_result()
    convert.show_result_folder()
    assert calls == {"open": "C:/out.docx", "folder": "C:/out.docx"}


def test_open_failure_is_reported_not_swallowed(convert, monkeypatch, said):
    convert._finish("C:/out.docx", 1.0)

    def boom(_path):
        raise OSError("файла больше нет")

    monkeypatch.setattr("app.openfile.open_file", boom)
    convert.open_result()
    assert said == ["Не открылось"] and "файла больше нет" in said.texts[0]


def test_rejected_drop_names_the_files(tmp_path):
    from app.main import describe_drop

    junk = tmp_path / "заметки.txt"
    junk.write_text("hi", encoding="utf-8")
    message = describe_drop([junk], "PDF или картинку")
    assert "заметки.txt" in message

    missing = describe_drop([Path("C:/nowhere/подпись.png")], "картинку")
    assert "Не нашёл файл" in missing
    assert "подпись.png" in missing


def test_dropping_an_unusual_image_extension_works(window, tmp_path):
    """A .jfif from the browser is a JPEG - the old extension list refused it."""
    root, images = window
    images.open_pdf(_pdf(tmp_path, pages=1))
    root.update()
    odd = tmp_path / "снимок.jfif"
    Image.new("RGB", (120, 80), (0, 160, 0)).save(odd, format="JPEG")

    images._dropped([odd], _FakeDrop())
    settle(images.editor)
    assert len(images.editor.items) == 1


def test_blank_page_note_says_how_many_not_just_which(window, tmp_path, cyrillic_font):
    """«Страница без текста: 2» reads as «two pages» - it was the page number."""
    from conftest import write_pdf

    convert = _export(window[1], write_pdf(tmp_path / "blank.pdf", ["Согласие", None], cyrillic_font))
    note = convert.note.cget("text")
    assert note.startswith("Одна страница без текста")
    assert "№ 2" in note


# ---- turning pages -----------------------------------------------------------


def _saved(view, monkeypatch, target):
    monkeypatch.setattr("app.main.filedialog.asksaveasfilename", lambda **k: str(target))
    view.save()
    wait(view, lambda: not view.saving)
    return target


def test_turn_buttons_turn_the_current_page(window, tmp_path, monkeypatch):
    root, view = window
    view.open_pdf(_pdf(tmp_path, pages=3))
    view.flip(1)
    view.right_button.invoke()
    root.update()
    assert view.editor.page_pt == (842, 595), "поворот должен быть виден сразу"
    assert view.editor.page == 1

    with pymupdf.open(_saved(view, monkeypatch, tmp_path / "out.pdf")) as doc:
        assert [page.rotation for page in doc] == [0, 90, 0]
        assert not doc[1].get_images()

    view.left_button.invoke()
    view.left_button.invoke()
    assert view.editor.turns[1] == 3


def test_every_page_turns_when_asked(window, tmp_path, monkeypatch):
    root, view = window
    view.open_pdf(_pdf(tmp_path, pages=3))
    root.update()
    assert view.every_page_check.winfo_ismapped()
    view.every_page.set(True)
    view.left_button.invoke()
    with pymupdf.open(_saved(view, monkeypatch, tmp_path / "out.pdf")) as doc:
        assert [page.rotation for page in doc] == [270] * 3


def test_every_page_is_not_offered_for_a_single_page(window, tmp_path):
    root, view = window
    view.open_pdf(_pdf(tmp_path, pages=3))
    view.every_page.set(True)
    view.open_pdf(_pdf(tmp_path, pages=1))
    root.update()
    assert not view.every_page_check.winfo_ismapped()
    assert view.every_page.get() is False


def test_the_source_file_is_never_overwritten(window, tmp_path, monkeypatch, said):
    _, view = window
    source = _pdf(tmp_path, pages=1)
    before = source.read_bytes()
    view.open_pdf(source)
    view.rotate(1)
    _saved(view, monkeypatch, source)
    assert said == ["Это исходный файл"]
    assert source.read_bytes() == before
    assert view.editor.unsaved


@pytest.mark.parametrize("answer", ["discard", None])
def test_unsaved_turn_is_not_lost_silently(window, tmp_path, monkeypatch, answer):
    _, view = window
    asked = []
    monkeypatch.setattr(
        "app.main.ask_save", lambda _parent, name: asked.append(name) or answer
    )
    view.open_pdf(_pdf(tmp_path, pages=1))
    view.open_pdf(_pdf(tmp_path, pages=2))
    assert not asked, "без правок спрашивать не о чем"
    view.rotate(1)
    view.open_pdf(_pdf(tmp_path, pages=3))
    assert asked == ["doc2True.pdf"]
    assert view.editor.pages == (3 if answer else 2)


def test_a_broken_pdf_keeps_the_open_document(window, tmp_path, said):
    _, view = window
    view.open_pdf(_pdf(tmp_path, pages=2))
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.7 nothing here")
    view.open_pdf(broken)
    assert said == ["Не открылся PDF"]
    assert view.editor.pages == 2


def test_saved_notice_leaves_with_the_next_change(window, tmp_path, monkeypatch):
    root, view = window
    view.open_pdf(_pdf(tmp_path, pages=1))
    view.rotate(1)
    _saved(view, monkeypatch, tmp_path / "out.pdf")
    root.update()
    assert view.notice.winfo_ismapped()
    view.rotate(1)
    root.update()
    assert not view.notice.winfo_ismapped()


def test_word_gets_what_is_on_screen(window, tmp_path, cyrillic_font):
    """Turned page and pasted picture included, and no temporary copy left."""
    from conftest import write_pdf
    from docx import Document

    root, view = window
    source = write_pdf(
        tmp_path / "doc.pdf", ["\n".join(f"Строка {n}" for n in range(1, 9))], cyrillic_font
    )
    view.open_pdf(source)
    view.editor.add_image(_picture(tmp_path))
    view.rotate(1)
    view.export()
    dialog = view.export_dialog
    out = tmp_path / "out.docx"
    dialog._convert_into(str(out))
    folder = Path(dialog._folder)
    assert folder.exists()
    wait(root, lambda: not dialog.preparing and dialog.job is None)

    assert dialog.status.cget("text") == "Готово: out.docx"
    assert not folder.exists()
    document = Document(str(out))
    text = " ".join(p.text for p in document.paragraphs)
    assert text.index("Строка 1") < text.index("Строка 8")
    assert "wp:anchor" in document.element.xml, "картинка лежит поверх, а не в строке"
    assert not document.inline_shapes


def test_everything_fits_at_the_narrowest_width(window, tmp_path):
    root, view = window
    view.open_pdf(_pdf(tmp_path, pages=12))
    view.editor.add_image(_picture(tmp_path))
    root.geometry(f"{view.narrowest()}x520")
    root.update()
    assert view.delete_button.winfo_width() >= view.delete_button.winfo_reqwidth()
    turning = view.every_page_check
    assert (turning.winfo_rootx() + turning.winfo_width()
            <= view.picture_tools.winfo_rootx())
    assert (view.zoom_in_button.winfo_rootx() + view.zoom_in_button.winfo_width()
            <= view.turn_label.winfo_rootx())


def test_long_file_name_loses_its_middle():
    assert shortened("договор.pdf", 20, len) == "договор.pdf"
    short = shortened("очень длинное имя договора.pdf", 15, len)
    assert len(short) == 15 and short.startswith("очень") and short.endswith("pdf")


# ---- keys, wheel and menus -----------------------------------------------------


@pytest.fixture
def placed(window, tmp_path):
    """An open document with one picture, ready for the keyboard."""
    root, view = window
    view.open_pdf(_pdf(tmp_path, pages=3))
    view.editor.add_image(_picture(tmp_path))
    root.update()
    root.focus_force()
    root.update()
    return root, view


@pytest.mark.parametrize("keysym,keycode,windows,name", [
    ("c", 67, True, "c"), ("Cyrillic_es", 67, True, "c"), ("??", 86, True, "v"),
    ("Cyrillic_em", 55, False, "v"), ("Cyrillic_CHE", 53, False, "x"),
    ("Z", 52, False, "z"), ("equal", 187, True, "plus"), ("KP_Subtract", 109, True, "minus"),
    ("Delete", 46, True, "Delete"),
])
def test_keys_are_known_in_any_layout(keysym, keycode, windows, name):
    from app.keys import key_name

    assert key_name(keysym, keycode, windows) == name


def test_copy_and_paste_by_keys(placed):
    root, view = placed
    copy, paste = "c", "v"
    root.event_generate(f"<Control-KeyPress-{copy}>")
    root.event_generate(f"<Control-KeyPress-{paste}>")
    assert len(view.editor.items) == 2
    root.event_generate("<KeyPress-Next>")
    root.event_generate(f"<Control-KeyPress-{paste}>")
    assert [item.page for item in view.editor.items] == [0, 0, 1]
    for _ in range(3):
        root.event_generate("<Control-KeyPress-z>")
    assert not view.editor.items
    root.event_generate("<Control-KeyPress-y>")
    assert len(view.editor.items) == 1


def test_cut_leaves_the_picture_for_pasting(placed):
    root, view = placed
    root.event_generate("<Control-KeyPress-x>")
    assert not view.editor.items
    root.event_generate("<Control-KeyPress-v>")
    assert len(view.editor.items) == 1


def test_arrows_move_the_picture(placed):
    root, view = placed
    x0 = view.editor.items[0].box.x0
    root.event_generate("<KeyPress-Right>")
    root.event_generate("<Shift-KeyPress-Right>")
    assert view.editor.items[0].box.x0 == pytest.approx(x0 + 11)


def test_a_screenshot_and_a_copied_file_are_pasted(placed, tmp_path, monkeypatch):
    _, view = placed
    content = [Image.new("RGB", (300, 200), (200, 30, 30))]
    monkeypatch.setattr("app.clipboard.pictures", lambda: content)
    view.paste()
    settle(view.editor)
    shot = view.editor.selected
    assert shot.box.width == pytest.approx(225), "снимок – в размере, какой был на экране"
    content[:] = [_picture(tmp_path, "copied.png")]
    view.paste(centre=(300, 300))
    settle(view.editor)
    assert view.editor.selected.image_path.endswith("copied.png")
    assert len(view.editor.items) == 3


def test_the_later_copy_wins(placed, monkeypatch):
    """Copied here, then a screenshot was made: the screenshot is what is pasted."""
    _, view = placed
    state = [1]
    monkeypatch.setattr("app.clipboard.sequence", lambda: state[0])
    monkeypatch.setattr("app.clipboard.pictures", lambda: [Image.new("RGB", (300, 200))])
    view.copy()
    view.paste()
    assert view.editor.selected.image_path
    state[0] = 2
    view.paste()
    settle(view.editor)
    assert not view.editor.selected.image_path


def test_pasting_nothing_is_explained(placed, monkeypatch, said):
    _, view = placed
    monkeypatch.setattr("app.clipboard.pictures", lambda: [])
    view.paste()
    settle(view.editor)
    assert said == ["Нет картинки"]


def _wheel(view, up, state=0, at=None):
    canvas = view.editor.canvas
    x, y = at or (canvas.winfo_width() // 2, canvas.winfo_height() // 2)
    canvas.event_generate(
        "<MouseWheel>", delta=120 if up else -120, x=x, y=y, state=state,
        rootx=canvas.winfo_rootx() + x, rooty=canvas.winfo_rooty() + y,
    )


def test_wheel_zooms_scrolls_and_flips(placed):
    _, view = placed
    editor = view.editor
    _wheel(view, up=False)
    assert editor.page == 1, "лист виден целиком – колёсико листает"
    fitted = editor.zoom
    for _ in range(6):
        _wheel(view, up=True, state=0x4)
    assert editor.zoom == pytest.approx(fitted * 1.2 ** 6)
    assert view.zoom_button.cget("text") == f"{editor.percent} %"
    x, y = editor.origin
    _wheel(view, up=False)
    assert editor.origin[1] < y and editor.page == 1
    _wheel(view, up=False, state=0x1)
    assert editor.origin[0] < x


def test_zoom_by_keys(placed):
    root, view = placed
    fitted = view.editor.zoom
    for keysym in ("plus", "equal", "KP_Add"):
        root.event_generate(f"<Control-KeyPress-{keysym}>")
    assert view.editor.zoom == pytest.approx(fitted * 1.2 ** 3)
    root.event_generate("<Control-KeyPress-minus>")
    assert view.editor.zoom == pytest.approx(fitted * 1.2 ** 2)
    root.event_generate("<Control-KeyPress-0>")
    assert view.editor.zoom == pytest.approx(fitted)
    root.event_generate("<Control-KeyPress-1>")
    assert view.editor.percent == 100


def test_alt_wheel_and_plain_plus_resize_the_picture(placed):
    root, view = placed
    width = view.editor.items[0].box.width
    _wheel(view, up=True, state=0x8)
    assert view.editor.items[0].box.width == pytest.approx(width * 1.05)
    root.event_generate("<KeyPress-minus>")
    assert view.editor.items[0].box.width == pytest.approx(width)


def _right_click(view, x, y):
    """What the right button brings up: a menu or nothing."""
    canvas = view.editor.canvas
    # Without a window manager a window under the mouse takes the focus: the mouse
    # goes to the far corner of the screen, away from every window.
    view.event_generate("<Motion>", warp=True,
                        x=view.winfo_screenwidth() - 1 - view.winfo_rootx(),
                        y=view.winfo_screenheight() - 1 - view.winfo_rooty())
    view.update()
    spot = dict(x=x, y=y, rootx=canvas.winfo_rootx() + x, rooty=canvas.winfo_rooty() + y)
    canvas.event_generate("<ButtonPress-3>", **spot)
    canvas.event_generate("<ButtonRelease-3>", **spot)
    view.update()
    return view.theme.menu


def _middle(editor, item):
    return [round(v) for v in editor._on_canvas(((item.box.x0 + item.box.x1) / 2,
                                                 (item.box.y0 + item.box.y1) / 2))]


def _labels(menu):
    """The rows as they stand, a line is None, a strip of icons a tuple."""
    from app.menu import LINE, Tools

    return [None if row is LINE else tuple(one.label for one in row.rows)
            if isinstance(row, Tools) else row.label for row in menu.rows]


def test_right_button_offers_everything_for_a_picture(placed):
    _, view = placed
    editor = view.editor
    item = editor.items[0]
    settle(editor)
    editor.select(None)
    menu = _right_click(view, *_middle(editor, item))
    assert menu is view.picture_menu and editor.selected is item
    assert _labels(menu) == [
        ("Повернуть влево на 90°", "Повернуть вправо на 90°", "Отразить слева направо",
         "Отразить сверху вниз"), None,
        "Обрезать", "Задать угол…", "Без фона", None,
        "По центру листа", "Вписать в лист", None,
        "Вырезать", "Копировать", "Вставить", "Дублировать", None,
        "Удалить",
    ]

    def choose(label):
        """With the mouse, in a menu opened anew."""
        shown = view.theme.menu or _right_click(view, *_middle(editor, editor.selected))
        canvas, (x0, y0, x1, y1) = shown.window.canvas, shown.box(label)
        x, y = (x0 + x1) // 2 - canvas.winfo_rootx(), (y0 + y1) // 2 - canvas.winfo_rooty()
        canvas.event_generate("<ButtonPress-1>", x=x, y=y)
        canvas.event_generate("<ButtonRelease-1>", x=x, y=y)
        view.update()

    choose("Повернуть вправо на 90°")
    assert item.angle == 90
    choose("Повернуть влево на 90°")
    choose("Отразить слева направо")
    assert (item.angle, item.flipped) == (0, True)
    choose("Отразить сверху вниз")
    assert (abs(item.angle), item.flipped) == (180, False)
    ticked = next(row for row in menu.rows if getattr(row, "label", "") == "Без фона").checked
    assert ticked()
    choose("Без фона")
    assert not item.background_dropped and not ticked()
    choose("Без фона")
    assert item.background_dropped and ticked()
    editor.nudge_selected(40, 60)
    choose("По центру листа")
    assert ((item.box.x0 + item.box.x1) / 2, (item.box.y0 + item.box.y1) / 2) == (297.5, 421)
    choose("Вписать в лист")
    assert item.box.width == pytest.approx(595)
    choose("Дублировать")
    assert len(editor.items) == 2
    choose("Удалить")
    assert editor.items == [item]
    editor.select(item)
    choose("Вырезать")
    assert not editor.items
    view.paste()
    choose("Копировать")
    choose("Вставить")
    assert len(editor.items) == 2
    choose("Задать угол…")
    assert view.angle_dialog.winfo_viewable()
    view.angle_dialog.cancel()


def test_right_button_beside_pictures_pastes_there(placed):
    _, view = placed
    editor = view.editor
    view.copy()
    spot = [round(v) for v in editor._on_canvas((150, 700))]
    menu = _right_click(view, *spot)
    assert menu is view.page_menu
    assert _labels(menu) == ["Вставить", "Добавить картинку…"]
    menu.invoke("Вставить")
    box = editor.selected.box
    assert (box.x0 + box.x1) / 2 == pytest.approx(150, abs=1)
    assert (box.y0 + box.y1) / 2 == pytest.approx(700, abs=1)


def test_typed_angle_is_shown_at_once_and_can_be_dropped(placed):
    _, view = placed
    item = view.editor.items[0]
    steps = len(view.editor._undo)
    view.ask_angle()
    view.angle_dialog.text.set("12,5")
    assert item.angle == 12.5
    view.angle_dialog.text.set("abc")
    assert str(view.angle_dialog.ok_button.cget("state")) == "disabled"
    view.angle_dialog.cancel()
    assert item.angle == 0 and len(view.editor._undo) == steps

    view.ask_angle()
    view.angle_dialog.text.set("-7")
    view.angle_dialog.accept()
    assert item.angle == -7
    view.editor.undo()
    assert view.editor.items[0].angle == 0


def test_text_mode_says_that_pictures_stay_behind(placed):
    root, view = placed
    view.export()
    dialog = view.export_dialog
    root.update()
    assert not dialog.lost_note.winfo_ismapped()
    dialog.mode.set("text")
    dialog._explain_mode()
    root.update()
    assert dialog.lost_note.winfo_ismapped()
    assert "Вставленных картинок: 1" in dialog.lost_note.cget("text")


def test_nothing_can_be_pasted_from_an_empty_clipboard(placed, monkeypatch):
    _, view = placed
    held = [False]
    monkeypatch.setattr("app.clipboard.may_hold_picture", lambda: held[0])

    def ready(spot):
        menu = _right_click(view, *spot)
        usable = next(cell for cell in menu._cells if cell.row.label == "Вставить").usable
        menu.close()
        return usable

    spots = _middle(view.editor, view.editor.items[0]), (30, 30)
    assert [ready(spot) for spot in spots] == [False, False]
    held[0] = True
    assert [ready(spot) for spot in spots] == [True, True]
    held[0] = False
    view.editor.select(view.editor.items[0])
    view.copy()
    assert [ready(spot) for spot in spots] == [True, True]


def test_zoom_menu_opens_over_its_button_and_ticks_the_current_level(placed):
    _, view = placed
    menu, button = view.zoom_menu, view.zoom_button

    def ticked():
        button.invoke()
        view.update()
        assert menu.shown
        assert menu.window.winfo_rooty() + menu.window.winfo_height() <= button.winfo_rooty()
        labels = [row.label for row in menu.rows if getattr(row, "checked", None)
                  and row.checked()]
        return labels

    assert _labels(menu) == ["Лист целиком", None, "50 %", "100 %", "150 %", "200 %", "300 %"]
    assert ticked() == ["Лист целиком"]
    menu.invoke("150 %")
    assert view.editor.percent == 150
    assert ticked() == ["150 %"]
    menu.invoke("Лист целиком")
    assert view.editor.fitting
    menu.close()


@pytest.mark.parametrize("name, words", [
    ("back_button", "Предыдущая страница"), ("forward_button", "Следующая страница"),
    ("zoom_out_button", "Уменьшить"), ("zoom_in_button", "Увеличить"),
    ("left_button", "Повернуть лист влево"), ("right_button", "Повернуть лист вправо"),
])
def test_buttons_without_words_explain_themselves(placed, name, words):
    from app.menu import Floating

    root, view = placed
    button = getattr(view, name)
    button.event_generate("<Enter>")

    def hints():
        return [w.canvas.itemcget(item, "text") for w in root.winfo_children()
                if isinstance(w, Floating) and w.winfo_viewable()
                for item in w.canvas.find_all() if w.canvas.type(item) == "text"]

    wait(root, hints, seconds=20)
    assert hints() == [words]
    button.event_generate("<Leave>")
    assert not hints()


def test_page_fields_of_the_export_have_their_menu(convert):
    convert.all_pages.set(False)
    convert._toggle_range()
    for entry in (convert.first_entry, convert.last_entry):
        entry.event_generate("<ButtonRelease-3>", x=5, y=5, rootx=200, rooty=200)
        convert.update()
        menu = convert.nametowidget(".")._pdftools_theme.menu
        assert menu is not None and "Выделить всё" in _labels(menu)
        menu.close()


def test_pages_in_the_wrong_order_are_named(convert):
    convert.all_pages.set(False)
    for first, last, said in (
        ("3", "2", "Первая страница больше последней"),
        ("1", "9", f"Диапазон должен быть в пределах 1…{convert.total}"),
    ):
        convert.first.set(first)
        convert.last.set(last)
        with pytest.raises(ValueError, match=said):
            convert._page_range()


@pytest.mark.parametrize("on", [False, True])
@pytest.mark.parametrize("kind", ["Checkbutton", "Radiobutton"])
def test_the_keyboard_is_seen_on_boxes_and_radio_buttons(convert, kind, on):
    from PIL import ImageGrab

    held = tk.IntVar(convert, value=int(on))
    options = {"value": 1} if kind == "Radiobutton" else {}
    button = getattr(tk.ttk, kind)(convert, text="", variable=held, **options)
    button.place(x=0, y=0)

    def seen():
        convert.lift()
        convert.update()
        x, y = button.winfo_rootx(), button.winfo_rooty()
        area = (x, y, x + button.winfo_width(), y + button.winfo_height())
        return ImageGrab.grab(area, xdisplay=os.environ["DISPLAY"]).tobytes()

    convert.focus_force()
    plain = seen()
    button.focus_force()
    assert seen() != plain


def test_export_stands_on_the_common_window(convert):
    from app.dialogs import Dialog

    assert isinstance(convert, Dialog)
    assert convert.run_button.winfo_toplevel() is convert
    convert.focus_force()  # keys go to whatever has the focus on a busy machine
    convert.update()
    convert.event_generate("<Return>")
    convert.update()
    assert convert.winfo_exists() and convert.job is None, "Enter ничего не начинает"
    convert.event_generate("<Escape>")
    assert not convert.winfo_exists()


def test_the_window_has_the_icon_of_the_program(monkeypatch):
    from app import main as program
    from app.theme import Theme

    dressed = []
    monkeypatch.setattr(Theme, "set_icon", lambda _theme, window: dressed.append(window))
    built = program.build_window()
    built.withdraw()
    assert dressed == [built]
    built.destroy()


# ---- leaving the document --------------------------------------------------------
# The dialogs here are the real ones.


def _on_screen(view):
    return [d for d in view.theme.dialogs if d.winfo_exists() and d.winfo_viewable()]


def _meanwhile(view, *acts):
    """Do `acts`, one for each dialog as it comes up after this. If one fails, its
    dialog is closed, or the test would wait for a click for ever."""
    left, there, seen = list(acts), _on_screen(view), []

    def look():
        fresh = [d for d in _on_screen(view) if d not in there + seen]
        if fresh:
            seen.append(fresh[-1])
            act = left.pop(0)
            try:
                act(fresh[-1])
            except BaseException:
                fresh[-1].destroy()
                raise
        if left and view.winfo_exists():
            view.after(10, look)

    view.after(10, look)
    return seen


def _texts(widget):
    own = [str(widget.cget("text"))] if widget.winfo_class() in ("TLabel", "TButton") else []
    return own + [text for child in widget.winfo_children() for text in _texts(child)]


def _press(text):
    def find(widget):
        if widget.winfo_class() == "TButton" and str(widget.cget("text")) == text:
            return widget
        return next(filter(None, map(find, widget.winfo_children())), None)

    return lambda dialog: find(dialog).invoke()


def _cross(widget):
    """What the cross of a window does; on Windows no grab holds it back."""
    top = widget.winfo_toplevel()
    top.tk.call(top.protocol("WM_DELETE_WINDOW"))


@pytest.fixture
def edited(tmp_path):
    """A document with a turned page; the cross of its window works."""
    window = tk.Toplevel(_session_root)
    window.geometry("1000x700+0+0")
    view = build_ui(window)
    window.protocol("WM_DELETE_WINDOW", view.close)
    view.open_pdf(_pdf(tmp_path, pages=2))
    view.rotate(1)
    window.update()
    window.focus_force()
    window.update()
    yield view
    if window.winfo_exists():
        window.destroy()


@pytest.fixture
def held_save(monkeypatch):
    """The writing process seems to work until let go."""
    import threading

    from app import jobs

    go = threading.Event()
    poll = jobs.SaveJob.poll
    monkeypatch.setattr(
        jobs.SaveJob, "poll", lambda job: poll(job) if go.is_set() else jobs.Update())
    yield go
    go.set()


def _choose(monkeypatch, target):
    monkeypatch.setattr("app.main.filedialog.asksaveasfilename", lambda **k: str(target))


def _turned(path):
    with pymupdf.open(path) as doc:
        return doc[0].rotation


def test_closing_with_save_waits_for_the_file(edited, tmp_path, monkeypatch, held_save):
    view, window, out = edited, edited.winfo_toplevel(), tmp_path / "out.pdf"
    _choose(monkeypatch, out)
    _meanwhile(view, _press("Сохранить"))
    _cross(view)
    for _ in range(20):
        view.update()
        time.sleep(0.01)
    assert view.winfo_exists() and view.saving
    assert view.notice.winfo_ismapped() and view.notice_text.cget("text") == "Сохраняю PDF…"
    held_save.set()
    wait(_session_root, lambda: not window.winfo_exists())
    assert _turned(out) == 90
    assert not list(tmp_path.glob("*.part"))


def _kept(view, monkeypatch, tmp_path):
    """The window is open, the work is there, and saving it now is only saving."""
    view.update()
    assert view.winfo_exists() and not view.saving
    assert view.editor.unsaved and view.editor.turns[0] == 1
    _choose(monkeypatch, tmp_path / "later.pdf")
    view.save()
    wait(view, lambda: not view.saving)
    for _ in range(30):  # longer than anything put off would wait
        view.update()
        time.sleep(0.01)
    assert view.winfo_exists() and not view.editor.unsaved
    assert view.editor.pages == 2 and _turned(tmp_path / "later.pdf") == 90


@pytest.mark.parametrize("leave", ["close", "open"])
@pytest.mark.parametrize("trouble", ["refusal", "source", "writing", "start"])
def test_a_save_that_did_not_happen_keeps_the_window(
        edited, tmp_path, monkeypatch, leave, trouble):
    from app import jobs

    view, source = edited, edited.editor.pdf_path
    target = {"refusal": "", "source": source}.get(trouble, tmp_path / "out.pdf")
    _choose(monkeypatch, target)
    seen = []
    acts = [_press("Сохранить"), lambda d: (seen.extend(_texts(d)), _press("Понятно")(d))]
    with monkeypatch.context() as patch:
        if trouble == "writing":
            patch.setattr(jobs.SaveJob, "poll",
                          lambda job: jobs.Update(finished=True, error="диск полон"))
        elif trouble == "start":
            def refuse(*_args):
                raise OSError("процесс не запустился")

            patch.setattr(jobs, "SaveJob", refuse)
        _meanwhile(view, *acts[:1 if trouble == "refusal" else 2])
        if leave == "close":
            _cross(view)
        else:
            assert view.open_pdf(_pdf(tmp_path, pages=5)) is False
        wait(view, lambda: not view.saving and not _on_screen(view)
             and (seen or trouble == "refusal"))
    said = {"refusal": None, "source": "Это исходный файл"}.get(trouble, "Не сохранилось")
    assert said is None or said in seen
    _kept(view, monkeypatch, tmp_path)


def test_a_change_made_while_writing_is_asked_about(edited, tmp_path, monkeypatch, held_save):
    view, out = edited, tmp_path / "out.pdf"
    _choose(monkeypatch, out)
    asked = []
    _meanwhile(view, _press("Сохранить"),
               lambda d: (asked.extend(_texts(d)), _press("Отмена")(d)))
    _cross(view)
    assert view.saving
    view.rotate(1)
    held_save.set()
    wait(view, lambda: asked)
    assert "Сохранить изменения?" in asked
    view.update()
    assert view.winfo_exists() and view.editor.unsaved and view.editor.turns[0] == 2
    assert _turned(out) == 90


def test_closing_without_saving(edited, tmp_path):
    window = edited.winfo_toplevel()
    _meanwhile(edited, _press("Не сохранять"))
    _cross(edited)
    assert not window.winfo_exists()
    assert [path.name for path in tmp_path.iterdir()] == ["doc2True.pdf"]


@pytest.mark.parametrize("answer", [
    _press("Отмена"), lambda d: d.event_generate("<Escape>"), _cross,
], ids=["button", "escape", "cross"])
def test_thinking_better_of_closing_changes_nothing(edited, tmp_path, answer):
    view = edited
    state, steps = view.editor.state(), len(view.editor._undo)

    def reply(dialog):
        dialog.focus_force()
        dialog.update()
        answer(dialog)

    _meanwhile(view, reply)
    _cross(view)
    assert view.winfo_exists() and view.editor.unsaved and not view.saving
    assert view.editor.state() == state and len(view.editor._undo) == steps
    view.update()
    assert view.grab_current() is None
    top = view.winfo_toplevel()
    assert (top.focus_lastfor() or top).winfo_toplevel() is top
    top.focus_force()
    top.update()
    top.event_generate("<Control-KeyPress-z>")
    assert not view.editor.edited, "клавиши окна снова работают"


def test_the_cross_pressed_twice_asks_once(edited, monkeypatch):
    view, counted = edited, []
    lifted = []

    def again(dialog):
        monkeypatch.setattr(dialog, "lift", lambda *_: lifted.append(dialog))
        _cross(view)
        _cross(view)
        view._dropped([view.editor.pdf_path])
        view.update()
        counted.append(len(_on_screen(view)))
        dialog.cancel()

    seen = _meanwhile(view, again)
    _cross(view)
    assert counted == [1] and lifted == seen * 3
    settle(view.editor)
    assert view.winfo_exists() and not _on_screen(view) and view.editor.unsaved


@pytest.mark.parametrize("opened", ["ask_angle", "export"])
def test_the_cross_does_not_pass_a_dialog_by(edited, tmp_path, opened):
    view = edited
    view.editor.add_image(_picture(tmp_path))
    getattr(view, opened)()
    dialog = _on_screen(view)[-1]
    _cross(view)
    assert _on_screen(view) == [dialog]
    dialog.cancel()
    _meanwhile(view, _press("Не сохранять"))
    _cross(view)
    assert not view.winfo_exists()


def test_another_pdf_is_opened_after_the_old_one_is_saved(
        edited, tmp_path, monkeypatch, held_save):
    view, out, other = edited, tmp_path / "out.pdf", _pdf(tmp_path, pages=5)
    _choose(monkeypatch, out)
    monkeypatch.setattr("app.main.filedialog.askopenfilename", lambda **k: str(other))
    _meanwhile(view, _press("Сохранить"))
    view.pick_pdf()
    assert view.saving and view.editor.pages == 2
    held_save.set()
    wait(view, lambda: view.editor.pages == 5)
    assert _turned(out) == 90 and not view.editor.edited


def test_a_pdf_dropped_with_pictures_waits_for_the_save(
        edited, tmp_path, monkeypatch, held_save):
    view, out, other = edited, tmp_path / "out.pdf", _pdf(tmp_path, pages=5)
    _choose(monkeypatch, out)
    _meanwhile(view, _press("Сохранить"))
    view._dropped([_picture(tmp_path), other], _FakeDrop())
    wait(view, lambda: view.saving)
    assert view.editor.pages == 2 and not view.editor.items
    held_save.set()
    wait(view, lambda: view.editor.pages == 5)
    settle(view.editor)
    assert [Path(item.image_path).name for item in view.editor.items] == ["pic.png"]
    assert _turned(out) == 90


def test_only_the_last_wish_is_kept(edited, tmp_path, monkeypatch, held_save):
    view = edited
    _choose(monkeypatch, tmp_path / "out.pdf")
    view.save()
    view.open_pdf(_pdf(tmp_path, pages=4))
    view.close()
    view.open_pdf(_pdf(tmp_path, pages=5))
    held_save.set()
    wait(view, lambda: view.editor.pages == 5)
    assert view.winfo_exists()


def test_a_message_is_read_before_the_window_closes(edited, tmp_path, monkeypatch, held_save):
    """The picture turns out to be broken while the PDF is being written."""
    view, window, out = edited, edited.winfo_toplevel(), tmp_path / "out.pdf"
    _choose(monkeypatch, out)
    seen = []

    def read(dialog):
        seen.extend(_texts(dialog))
        held_save.set()
        wait(view, lambda: not view.saving)
        for _ in range(40):
            view.update()
            time.sleep(0.01)
        assert window.winfo_exists() and dialog.winfo_viewable()
        _press("Понятно")(dialog)

    _meanwhile(view, _press("Сохранить"), read)
    _cross(view)
    view._report_unreadable(type("P", (), {"name": "печать.png"}), ValueError("файл обрезан"))
    assert "Не открылась картинка" in seen
    wait(_session_root, lambda: not window.winfo_exists())
    assert _turned(out) == 90


def test_a_file_dialog_holds_the_closing_back(edited, tmp_path, monkeypatch, held_save):
    """The PDF is written while the window for choosing another file is open."""
    view, window = edited, edited.winfo_toplevel()
    _choose(monkeypatch, tmp_path / "out.pdf")
    view.save()
    view.close()

    def look_around(**_options):
        held_save.set()
        wait(view, lambda: not view.saving)
        for _ in range(40):
            view.update()
            time.sleep(0.01)
        assert window.winfo_exists()
        _cross(view)
        assert window.winfo_exists()
        return ""

    monkeypatch.setattr("app.main.filedialog.askopenfilename", look_around)
    view.pick_pdf()
    wait(_session_root, lambda: not window.winfo_exists())


@pytest.mark.parametrize("dialog", ["question", "message", "angle", "export"])
def test_a_window_gone_from_under_a_dialog_breaks_nothing(
        edited, tmp_path, monkeypatch, dialog):
    view, window, errors = edited, edited.winfo_toplevel(), []
    monkeypatch.setattr(_session_root, "report_callback_exception",
                        lambda *error: errors.append(error))
    view.editor.add_image(_picture(tmp_path))
    _meanwhile(view, lambda _d: window.destroy())
    {"question": view.close, "angle": view.ask_angle, "export": view.export,
     "message": lambda: view._add_pictures([], "нет такого файла")}[dialog]()
    wait(_session_root, lambda: not window.winfo_exists())
    for _ in range(30):
        _session_root.update()
        time.sleep(0.01)
    assert not errors


def test_the_message_of_the_export_stands_over_it(edited):
    view = edited
    view.export()
    dialog = view.export_dialog
    dialog.all_pages.set(False)
    dialog.first.set("7")
    seen = []

    def read(message):
        seen.extend(_texts(message))
        assert str(message.transient()) == str(dialog)
        assert message.grab_current() is message
        _press("Понятно")(message)

    _meanwhile(view, read)
    dialog.run()
    assert "Страницы" in seen and dialog.winfo_exists()
    assert dialog.grab_current() is dialog
    dialog.cancel()


def test_a_message_that_comes_by_itself_stands_over_the_open_dialog(edited, tmp_path):
    view = edited
    view.export()
    dialog, over = view.export_dialog, []

    def read(message):
        over.append(str(message.transient()))
        _cross(dialog)  # the lower one waits as well
        assert dialog.winfo_exists() and message.winfo_exists()
        _press("Понятно")(message)

    _meanwhile(view, read)
    view._add_pictures([], "нет такого файла")
    assert over == [str(dialog)]
    dialog.cancel()
    assert view.grab_current() is None


# ---- cropping --------------------------------------------------------------------


@pytest.fixture
def cropping(edited, tmp_path):
    view = edited
    view.editor.add_image(_picture(tmp_path))
    settle(view.editor)
    assert view.editor.start_crop()
    view.update()
    return view


def test_the_strip_below_turns_into_that_of_cropping(cropping):
    view = cropping
    view.update()
    height, sheet = view.crop_tools.master.winfo_height(), view.editor.canvas.winfo_height()
    origin = view.editor.origin
    assert _texts(view.crop_tools) == ["Обрезка", "Сбросить", "Отмена", "Готово"]
    assert view.crop_tools.winfo_ismapped()
    assert view.back_button.winfo_ismapped() and view.zoom_button.winfo_ismapped()
    for gone in (view.picture_tools, view.turn_label, view.every_page_check):
        assert not gone.winfo_ismapped()
    view.crop_cancel_button.invoke()
    view.update()
    assert not view.editor.cropping and not view.crop_tools.winfo_ismapped()
    for back in (view.picture_tools, view.turn_label, view.every_page_check):
        assert back.winfo_ismapped()
    assert view.crop_tools.master.winfo_height() == height
    assert view.editor.canvas.winfo_height() == sheet and view.editor.origin == origin


def test_cropping_fits_at_the_narrowest_width(cropping):
    view, top = cropping, cropping.winfo_toplevel()
    top.geometry(f"{view.narrowest()}x520")
    top.update()
    done = view.crop_done_button
    assert done.winfo_width() >= done.winfo_reqwidth()
    assert done.winfo_rootx() + done.winfo_width() <= top.winfo_rootx() + top.winfo_width()
    assert (view.zoom_in_button.winfo_rootx() + view.zoom_in_button.winfo_width()
            <= view.crop_tools.winfo_rootx())


def test_the_buttons_of_cropping(cropping):
    view, editor = cropping, cropping.editor
    item = editor.selected
    _shrink(view)
    view.crop_reset_button.invoke()
    assert editor.cropping
    view.crop_done_button.invoke()
    assert not editor.cropping and item.crop is None
    editor.start_crop()
    _shrink(view)
    view.crop_done_button.invoke()
    assert not editor.cropping and item.crop is not None
    editor.start_crop()
    view.crop_reset_button.invoke()
    view.crop_cancel_button.invoke()
    assert not editor.cropping and item.crop is not None


def _shrink(view):
    """Pull the right lower corner of the frame inwards with the mouse."""
    editor, item = view.editor, view.editor.selected
    canvas = editor.canvas
    x, y = (round(v) for v in editor._on_canvas((item.box.x1, item.box.y1)))
    canvas.event_generate("<ButtonPress-1>", x=x - 2, y=y - 2)
    for step in (10, 20, 30):
        canvas.event_generate("<B1-Motion>", x=x - step, y=y - step)
    canvas.event_generate("<ButtonRelease-1>", x=x - 30, y=y - 30)
    view.update()


def test_the_keys_of_cropping(cropping, monkeypatch):
    view, top, calls = cropping, cropping.winfo_toplevel(), []
    for name in ("finish_crop", "cancel_crop", "undo_crop", "undo", "redo", "escape"):
        monkeypatch.setattr(view.editor, name, lambda name=name: calls.append(name))
    for name in ("nudge_crop", "nudge_selected", "resize_selected", "step_page"):
        monkeypatch.setattr(view.editor, name, lambda *a, name=name: calls.append((name, *a)))

    def press(*keys):
        calls.clear()
        for key in keys:
            top.event_generate(f"<{key}>")
        return list(calls)

    assert press("KeyPress-Return", "KeyPress-KP_Enter") == ["finish_crop"] * 2
    assert press("KeyPress-Escape") == ["cancel_crop"]
    assert press("Control-KeyPress-z") == ["undo_crop"]
    assert press("Control-KeyPress-y", "Control-Shift-KeyPress-Z") == []
    assert press("KeyPress-Left", "Shift-KeyPress-Down") == [
        ("nudge_crop", -1, 0), ("nudge_crop", 0, 10)]
    assert press("KeyPress-plus", "KeyPress-minus") == []
    calls.clear()
    _wheel(view, up=False)
    _wheel(view, up=True, state=0x8)
    assert calls == [] and view.editor.whole_page_visible
    zoom = view.editor.zoom
    _wheel(view, up=True, state=0x4)
    assert view.editor.zoom > zoom


def test_enter_means_nothing_without_cropping(placed):
    root, view = placed
    state = view.editor.state()
    root.event_generate("<KeyPress-Return>")
    assert view.editor.state() == state and view.editor.selected is not None


def test_the_menu_starts_cropping_and_is_silent_during_it(edited, tmp_path):
    view, editor = edited, edited.editor
    item = editor.add_image(_picture(tmp_path))

    def crop_row(menu):
        return next(cell for cell in menu._cells if cell.row.label == "Обрезать")

    settle(editor)
    menu = _right_click(view, *_middle(editor, item))
    assert crop_row(menu).usable
    menu.invoke("Обрезать")
    view.update()
    assert editor.cropping
    assert _right_click(view, *_middle(editor, item)) is None
    assert _right_click(view, 5, 5) is None
    assert editor.cropping and editor.selected is item


def test_closing_applies_the_crop_and_asks(edited, tmp_path):
    view, editor = edited, edited.editor
    item = editor.add_image(_picture(tmp_path))
    settle(editor)
    save(editor, tmp_path / "out.pdf")
    assert not editor.unsaved
    editor.start_crop()
    _shrink(view)
    seen = []
    _meanwhile(view, lambda d: (seen.extend(_texts(d)), _press("Отмена")(d)))
    _cross(view)
    assert "Сохранить изменения?" in seen
    assert view.winfo_exists() and not editor.cropping and item.crop is not None


@pytest.mark.parametrize("act", ["ask_angle", "export"])
def test_dialogs_see_the_picture_already_cropped(cropping, act):
    view = cropping
    item = view.editor.selected
    _shrink(view)
    getattr(view, act)()
    assert not view.editor.cropping and item.crop is not None
    _on_screen(view)[-1].cancel()


# ---- a picture that comes while something else is being done ------------------------


@pytest.fixture
def late(edited, tmp_path):
    """The document with a picture of its own and `late()`, which sends another; it
    says how to wait for it."""
    view = edited
    first, second = tmp_path / "first.png", tmp_path / "second.png"
    Image.new("RGB", (300, 150), "red").save(first)
    Image.new("RGB", (100, 300), "blue").save(second)
    view.editor.add_image(first)
    settle(view.editor)

    def send():
        view._dropped([second])
        for _ in range(30):
            view.update()
            time.sleep(0.01)
        assert len(view.editor.items) == 1, "пришла под руку"

    view.arrived = lambda: wait(view, lambda: len(view.editor.items) == 2)
    view.send, view.second = send, second
    return view


def _shape(item):
    return round(item.box.width / item.box.height, 3)


def test_a_drag_goes_on_with_its_own_picture(late):
    editor = late.editor
    first = editor.selected
    x, y = editor.handles(first)["se"]
    editor.on_press(x, y)
    editor.on_motion(x + 20, y + 10)
    late.send()
    editor.on_motion(x + 40, y + 20)
    wide = first.box.width
    editor.on_release()
    late.arrived()
    assert first.box.width == wide and _shape(first) == 2
    assert editor.selected is editor.items[1] and _shape(editor.selected) == 0.333


def test_a_copy_pasted_in_the_middle_of_a_drag_keeps_its_shape(late):
    editor = late.editor
    first = editor.selected
    editor.copy_selected()
    x, y = editor.handles(first)["se"]
    editor.on_press(x, y)
    editor.on_motion(x + 40, y + 20)
    wide = first.box.width
    editor.paste_copy()
    editor.on_motion(x + 90, y + 45)
    editor.escape()
    assert [_shape(item) for item in editor.items] == [2, 2]
    editor.undo()  # the copy; the drag before it stays
    assert [round(item.box.width) for item in editor.items] == [round(wide)]


def test_the_typed_angle_belongs_to_the_picture_it_was_asked_for(late):
    import threading

    from app.main import _looked_into

    def held(paths):  # pasted before the dialog, read after
        opened.wait(30)
        return _looked_into(paths)

    first, opened = late.editor.selected, threading.Event()
    late._look_up(lambda found: late._add_pictures(*found), held, [late.second])
    late.ask_angle()
    opened.set()
    for _ in range(30):
        late.update()
        time.sleep(0.01)
    assert len(late.editor.items) == 1
    late.angle_dialog.text.set("30")
    late.angle_dialog.cancel()
    late.arrived()
    assert first.angle == 0 and late.editor.items[1].angle == 0


def test_the_menu_deletes_the_picture_it_was_opened_for(late):
    first = late.editor.selected
    x, y = late.editor._on_canvas(((first.box.x0 + first.box.x1) / 2,
                                   (first.box.y0 + first.box.y1) / 2))
    canvas = late.editor.canvas
    late.picture_menu.popup(int(canvas.winfo_rootx() + x), int(canvas.winfo_rooty() + y))
    late.send()
    late.picture_menu.invoke("Удалить")
    wait(late, lambda: late.editor.items)
    assert first not in late.editor.items


def test_the_box_of_the_background_tells_of_the_selected_picture(late, monkeypatch):
    monkeypatch.setattr("app.main.tell", lambda *_a, **_k: None)
    late.drop_background.set(False)
    late._report_no_background()  # about another one
    assert late.drop_background.get() == late.editor.selected.background_dropped


# ---- the rest of what the independent check has found ---------------------------------


def test_a_crop_beyond_the_edge_can_still_be_reached(late):
    editor = late.editor
    editor.nudge_selected(-editor.selected.box.x1 + 60, 0)  # its right end is on the sheet
    editor.crop_selected((0, 0, 40, 150))
    assert editor.selected.box.x1 > 0


def test_a_closing_given_up_does_not_come_back_with_the_next_save(
        edited, tmp_path, monkeypatch, held_save):
    view = edited
    _choose(monkeypatch, tmp_path / "one.pdf")
    view.save()
    _cross(view)  # put off until the file is there
    view.rotate(1)
    _meanwhile(view, _press("Отмена"))
    held_save.set()
    wait(view, lambda: not view.saving and view._next is None and view._waiting is None)
    _choose(monkeypatch, tmp_path / "two.pdf")
    view.save()
    wait(view, lambda: not view.saving)
    for _ in range(30):
        view.update()
        time.sleep(0.01)
    assert view.winfo_exists() and view.editor.pages == 2


def test_pictures_dropped_with_a_broken_pdf_stay_out_of_the_old_document(
        edited, tmp_path, monkeypatch):
    told = []
    monkeypatch.setattr("app.main.tell", lambda _over, title, *_a: told.append(title))
    monkeypatch.setattr("app.main.ask_save", lambda *_a: "discard")
    broken, picture = tmp_path / "broken.pdf", tmp_path / "p.png"
    broken.write_bytes(b"%PDF-1.7\n" + bytes(300))
    Image.new("RGB", (30, 30), "red").save(picture)
    edited._dropped([broken, picture])
    wait(edited, lambda: told)
    assert told == ["Не открылся PDF"] and not edited.editor.items


@pytest.mark.parametrize("keysym, does", [
    ("Cyrillic_em", "<<Paste>>"), ("Cyrillic_es", "<<Copy>>"), ("Cyrillic_CHE", "<<Cut>>"),
    ("Cyrillic_ef", "<<SelectAll>>"), ("Cyrillic_ya", None), ("v", None), ("Delete", None)])
def test_the_field_knows_the_keys_of_the_russian_layout(keysym, does):
    from types import SimpleNamespace

    from app.dialogs import editing

    assert editing(SimpleNamespace(keysym=keysym, keycode=0)) == does


def test_the_field_does_what_the_key_means(late, monkeypatch):
    monkeypatch.setattr("app.dialogs.editing", lambda _event: "<<Paste>>")
    late.ask_angle()
    entry = late.angle_dialog.entry
    entry.clipboard_clear()
    entry.clipboard_append("77")
    entry.focus_force()
    late.update()
    entry.event_generate("<Control-KeyPress-F5>")
    typed = entry.get()
    late.angle_dialog.cancel()
    assert typed == "77"
