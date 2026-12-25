"""The strip about a new version, from the first word to the new program.

GitHub is a server on this computer and the two .exe are small scripts, all the
rest is what the program does by itself.
"""
import sys
import time
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace

import pymupdf
import pytest

from app import dnd, editor, install, net, release, updates
from app.version import REPOSITORY, VERSION
from fake_github import STORE, Key, Site, manifest
from waiting import wait

try:
    _session_root, _DROPS = dnd.make_root()
    _session_root.withdraw()
except tk.TclError:  # pragma: no cover
    pytest.skip("нет дисплея для Tk", allow_module_level=True)

from app.dialogs import Dialog, _Message  # noqa: E402
from app.main import build_ui  # noqa: E402
from app.settings import Settings  # noqa: E402

COMES_UP = f"#!{sys.executable}\nimport sys\nopen(sys.argv[2], 'x').close()\n".encode()
CRASHES = f"#!{sys.executable}\nimport sys\nsys.exit(1)\n".encode()


@pytest.fixture(scope="module")
def key(tmp_path_factory):
    return Key(tmp_path_factory.mktemp("key"))


@pytest.fixture(scope="module")
def shared_site(tmp_path_factory):
    site = Site(tmp_path_factory.mktemp("site"))
    yield site
    site.close()


@pytest.fixture
def site(shared_site, key, monkeypatch):
    shared_site.files.clear()
    shared_site.asked.clear()
    shared_site.cut = None
    shared_site.slow.clear()
    monkeypatch.setattr(net, "_ask_windows", shared_site.ask)
    monkeypatch.setattr(updates, "UPDATE_KEYS", (key.public,))
    monkeypatch.setattr(release.understand, "__defaults__", ((key.public,),))
    monkeypatch.setattr(updates, "FIRST_LOOK", 20)
    monkeypatch.setattr(install, "START_LIMIT", 10)

    def start(exe, *args, real=install._start):
        exe.chmod(0o755)
        return real(exe, *args)

    monkeypatch.setattr(install, "_start", start)
    return shared_site


@pytest.fixture
def program(tmp_path):
    """Makes the window of a program that lies in a folder of its own."""
    frames = []
    folder = tmp_path / "program"
    folder.mkdir()
    exe = folder / "PDF-Tools.exe"
    exe.write_bytes(b"old program")

    def start(copies=None, settings=None):
        frame = tk.Toplevel(_session_root)
        frame.geometry("1040x760")
        view = build_ui(frame, settings or Settings(tmp_path / "settings.json"), exe, copies)
        frame.update()
        frames.append(frame)
        view.updates.start()
        return SimpleNamespace(view=view, frame=frame, updates=view.updates, exe=exe)

    yield start
    for frame in frames:
        frame.winfo_exists() and frame.destroy()


def _publish(site, key, version="1.1.0", content=COMES_UP, **changes):
    site.publish(version, content, manifest(key, version, content, **changes), REPOSITORY)


def _names(exe):
    return sorted(file.name for file in exe.parent.iterdir())


def _shown(it):
    return it.updates.text.cget("text") if it.updates.bar.winfo_ismapped() else ""


def _press(it, text):
    next(b for b in it.updates.buttons if b.cget("text") == text).invoke()


def _until(it, words):
    wait(it.view, lambda: words in _shown(it), 20, f"нет слов «{words}»: «{_shown(it)}»")


def _rest(it, seconds=0.4):
    end = time.monotonic() + seconds
    wait(it.view, lambda: time.monotonic() > end)


def _all(widget, kind):
    found = [widget] if isinstance(widget, kind) else []
    for child in widget.winfo_children():
        found += _all(child, kind)
    return found


def _answering(it, button, texts):
    """Press `button` in the next question and note what the question says."""
    def look():
        questions = [d for d in _all(it.frame, _Message) if d.winfo_viewable()]
        if not questions:
            it.frame.after(20, look)
            return
        texts.append(" ".join(label.cget("text") for label in _all(questions[-1], ttk.Label)))
        next(b for b in _all(questions[-1], ttk.Button) if b.cget("text") == button).invoke()

    it.frame.after(20, look)


def _pdf(path):
    doc = pymupdf.open()
    doc.new_page()
    doc.new_page()
    doc.save(path)
    doc.close()
    return path


def _downloaded(it):
    _until(it, "Вышла версия 1.1.0")
    _press(it, "Обновить")
    _until(it, "скачана и проверена")


def test_the_whole_way(site, key, program, tmp_path, monkeypatch):
    _publish(site, key, notes=["Стало быстрее", "И тише"])
    opened = []
    monkeypatch.setattr(install, "replace_and_start", lambda *args, real=install.replace_and_start:
                        (opened.append(args[3]), real(*args)))
    it = program()
    it.view.open_pdf(_pdf(tmp_path / "Договор.pdf"))
    _until(it, "Вышла версия 1.1.0: Стало быстрее")
    _rest(it)
    assert not [address for address in site.asked if "exe" in address], "скачалось без спроса"
    assert _names(it.exe) == ["PDF-Tools.exe"]
    _downloaded(it)
    assert it.exe.read_bytes() == b"old program", "до «Перезапустить» ничего не меняется"
    _press(it, "Перезапустить")
    wait(_session_root, lambda: not it.frame.winfo_exists(), 20)
    assert it.exe.read_bytes() == COMES_UP
    assert _names(it.exe) == ["PDF-Tools.exe", f"PDF-Tools.old-{VERSION}.exe"]
    assert opened == [str((tmp_path / "Договор.pdf").resolve())]


def test_a_new_version_that_crashes_leaves_everything_as_it_was(site, key, program, tmp_path):
    _publish(site, key, content=CRASHES)
    it = program()
    it.view.open_pdf(_pdf(tmp_path / "doc.pdf"))
    _downloaded(it)
    said = []
    _answering(it, "Понятно", said)
    _press(it, "Перезапустить")
    wait(it.view, lambda: said, 20)
    it.frame.update()
    assert "Возвращена прежняя, документ на месте" in said[0]
    assert it.exe.read_bytes() == b"old program" and _names(it.exe) == ["PDF-Tools.exe"]
    assert it.view.page_label.cget("text") == "1 из 2"
    assert "Вышла версия" in _shown(it), "можно попробовать ещё раз"
    assert not _all(it.frame, Dialog)


def test_unsaved_work_is_asked_about(site, key, program, tmp_path, monkeypatch):
    _publish(site, key)
    it = program()
    it.view.open_pdf(_pdf(tmp_path / "doc.pdf"))
    _downloaded(it)
    it.view.editor.rotate(90)
    assert it.view.editor.unsaved
    asked = []
    monkeypatch.setattr("app.main.ask_save", lambda *_a: asked.append(1))
    _press(it, "Перезапустить")
    _rest(it)
    assert asked and it.view.editor.unsaved and it.exe.read_bytes() == b"old program"
    saved = tmp_path / "saved.pdf"
    monkeypatch.setattr("app.main.ask_save", lambda *_a: "save")
    monkeypatch.setattr("app.main.filedialog.asksaveasfilename", lambda **_k: str(saved))
    _press(it, "Перезапустить")
    wait(_session_root, lambda: not it.frame.winfo_exists(), 30)
    assert saved.exists() and it.exe.read_bytes() == COMES_UP


def test_another_open_window_is_asked_to_be_closed(site, key, program):
    _publish(site, key)
    others = [True]
    it = program(copies=SimpleNamespace(others=lambda: others[0]))
    _downloaded(it)
    said = []
    _answering(it, "Понятно", said)
    _press(it, "Перезапустить")
    assert "Закройте другие окна" in said[0] and it.exe.read_bytes() == b"old program"
    others[0] = False
    _press(it, "Перезапустить")
    wait(_session_root, lambda: not it.frame.winfo_exists(), 20)
    assert it.exe.read_bytes() == COMES_UP


def test_a_file_spoiled_after_the_download(site, key, program):
    _publish(site, key)
    it = program()
    _downloaded(it)
    next(it.exe.parent.glob("*.update")).write_bytes(CRASHES)
    said = []
    _answering(it, "Понятно", said)
    _press(it, "Перезапустить")
    wait(it.view, lambda: said, 20)
    assert "пропал или изменился" in said[0] and _names(it.exe) == ["PDF-Tools.exe"]


@pytest.mark.parametrize("trouble,words", [("cut", "оборвалась"), ("swapped", "не совпал")])
def test_a_bad_download(site, key, program, trouble, words):
    content = COMES_UP + b"#" * 300_000
    _publish(site, key, content=content)
    it = program()
    _until(it, "Вышла версия")
    if trouble == "cut":
        site.cut = 100_000
    else:
        site.files[f"{STORE}/1.1.0/exe"] = CRASHES + b"#" * (len(content) - len(CRASHES))
    said = []
    _answering(it, "Понятно", said)
    _press(it, "Обновить")
    wait(it.view, lambda: said, 20)
    it.frame.update()
    assert words in said[0] and _names(it.exe) == ["PDF-Tools.exe"]
    assert "Вышла версия" in _shown(it)


def test_cancelling_a_download(site, key, program):
    _publish(site, key, content=COMES_UP + b"#" * 20_000_000)
    it = program()
    _until(it, "Вышла версия")
    site.slow.set()
    _press(it, "Обновить")
    _until(it, "Скачиваю версию 1.1.0: 1 из 20")
    _press(it, "Отмена")
    assert "Вышла версия" in _shown(it)
    wait(it.view, lambda: _names(it.exe) == ["PDF-Tools.exe"], 5)
    _rest(it)
    assert "Вышла версия" in _shown(it) and not it.updates.busy
    site.slow.clear()
    _press(it, "Обновить")
    _until(it, "скачана и проверена")


def test_closing_the_window_during_a_download(site, key, program):
    _publish(site, key, content=COMES_UP + b"#" * 20_000_000)
    it = program()
    _until(it, "Вышла версия")
    site.slow.set()
    _press(it, "Обновить")
    _until(it, "Скачиваю версию 1.1.0: 1 из 20")
    it.view.close()
    assert not it.frame.winfo_exists()
    wait(_session_root, lambda: _names(it.exe) == ["PDF-Tools.exe"], 5)


def test_a_folder_closed_for_writing_is_told_before_the_download(
        site, key, program, monkeypatch):
    _publish(site, key)
    it = program()
    _until(it, "Вышла версия")

    def closed(*_args):
        raise install.Refused("В папку с программой нельзя записать.")

    monkeypatch.setattr(install, "check_room", closed)
    pages, said = [], []
    monkeypatch.setattr(updates.openfile, "open_page", pages.append)
    _answering(it, "Скачать вручную", said)
    _press(it, "Обновить")
    assert "нельзя записать" in said[0]
    assert pages == [f"https://github.com/{REPOSITORY}/releases/tag/v1.1.0"]
    assert not [address for address in site.asked if "exe" in address]


# ---- when it asks ----------------------------------------------------------

@pytest.mark.parametrize("version", [VERSION, "0.9.9"])
def test_an_old_or_equal_version_is_not_offered(site, key, program, version):
    _publish(site, key, version)
    it = program()
    wait(it.view, lambda: len(site.asked) == 3, 20)
    _rest(it)
    assert _shown(it) == ""


@pytest.mark.parametrize("trouble", ["nothing", "limit", "broken", "stranger", "silence"])
def test_trouble_in_the_background_is_silent(
        site, key, program, tmp_path, monkeypatch, trouble):
    _publish(site, key)
    address = f"github.com/{REPOSITORY}/releases/latest/download/update.json"
    if trouble == "stranger":
        text = manifest(Key(tmp_path, "other"), "1.1.0", COMES_UP)
        site.files[f"{STORE}/1.1.0/json"] = text.encode()
    elif trouble == "silence":
        def silent(_url):
            raise net.Offline("нет связи с GitHub. Проверьте интернет.")
        monkeypatch.setattr(net, "_ask_windows", silent)
    else:
        site.files[address] = {"nothing": 404, "limit": 429, "broken": b"<html>"}[trouble]
    it = program()
    wait(it.view, lambda: it.updates.settings.get("checked", float, 0.0) > 0, 20)
    wait(it.view, lambda: not it.updates.busy, 20)
    _rest(it)
    assert _shown(it) == "" and not _all(it.frame, Dialog)


def test_once_a_day_and_the_offer_is_kept_until_then(site, key, program):
    _publish(site, key)
    first = program()
    _until(first, "Вышла версия")
    asked = len(site.asked)
    first.view.close()
    second = program()  # the same day
    _until(second, "Вышла версия")
    assert len(site.asked) == asked
    _press(second, "Позже")
    assert _shown(second) == ""
    second.view.close()
    third = program()
    _rest(third)
    assert _shown(third) == "" and len(site.asked) == asked
    third.updates.settings.put(checked=time.time() - updates.DAY - 1)
    third.view.close()
    _until(program(), "Вышла версия")
    assert len(site.asked) > asked


def test_a_clock_that_went_back_does_not_stop_the_checks(site, key, program, tmp_path):
    _publish(site, key)
    settings = Settings(tmp_path / "settings.json")
    settings.put(checked=time.time() + 100 * updates.DAY)
    _until(program(settings=settings), "Вышла версия")


def test_switched_off_it_does_not_ask(site, key, program):
    _publish(site, key)
    it = program(settings=_off())
    _rest(it)
    assert site.asked == [] and _shown(it) == ""


def test_without_a_key_it_never_asks(site, key, program, monkeypatch):
    monkeypatch.setattr(updates, "UPDATE_KEYS", ())
    _publish(site, key)
    it = program()
    _rest(it)
    it.view.about()
    it.view.about_dialog.look()
    said = it.view.about_dialog.note.cget("text")
    assert "В этой сборке обновления выключены" in said and "выпуск" not in said
    assert site.asked == []


# ---- «О программе» ---------------------------------------------------------

def _about(it):
    it.view.version_button.invoke()
    return it.view.about_dialog


def test_checking_by_hand_finds_a_version(site, key, program):
    it = program(settings=_off())
    about = _about(it)
    _publish(site, key)
    about.look_button.invoke()
    _until(it, "Вышла версия 1.1.0")
    assert not about.winfo_exists()


def _off():
    settings = Settings()
    settings.put(check=False, checked=None, offer=None)
    return settings


def test_checking_by_hand_says_there_is_nothing_new(site, key, program):
    it = program(settings=_off())
    _publish(site, key, VERSION)
    about = _about(it)
    about.look_button.invoke()
    wait(it.view, lambda: "последняя версия" in about.note.cget("text"), 20)
    assert about.look_button.instate(["!disabled"])


@pytest.mark.parametrize("answer,words", [(404, "нет ни одного выпуска"), (429, "ограничил")])
def test_checking_by_hand_tells_of_trouble(site, key, program, answer, words):
    it = program(settings=_off())
    site.files[f"github.com/{REPOSITORY}/releases/latest/download/update.json"] = answer
    about = _about(it)
    about.look_button.invoke()
    wait(it.view, lambda: words in about.note.cget("text"), 20)
    about.look_button.invoke()  # and may be tried again
    about.destroy()  # without waiting for the answer
    _rest(it)


def test_the_switch_is_remembered(site, program, tmp_path):
    path = tmp_path / "mine.json"
    it = program(settings=Settings(path))
    about = _about(it)
    assert about.automatic.get()
    about.check.invoke()
    assert Settings(path).get("check", bool, True) is False


def test_the_strip_fits_a_narrow_window(site, key, program):
    _publish(site, key, notes=["Очень длинное предложение " * 11])
    it = program()
    it.frame.geometry("600x500")
    _until(it, "Вышла версия")
    it.frame.update()
    assert _shown(it).endswith("…")
    right = it.frame.winfo_rootx() + it.frame.winfo_width()
    for button in it.updates.buttons:
        assert button.winfo_ismapped()
        assert button.winfo_rootx() + button.winfo_width() <= right


def test_after_the_update_the_new_program_says_so(site, program):
    it = program()
    it.updates.welcome_back()
    it.frame.update()
    assert _shown(it) == f"Программа обновлена до версии {VERSION}"
    _press(it, "Понятно")
    it.frame.update()
    assert _shown(it) == ""


def test_the_licences_are_at_hand(site, program, monkeypatch):
    opened = []
    monkeypatch.setattr(updates.openfile, "open_file", opened.append)
    about = _about(program())
    next(b for b in _all(about, ttk.Button) if b.cget("text") == "Лицензии").invoke()
    assert [file.name for file in opened] == ["THIRD-PARTY-NOTICES.txt", "LICENSE.txt"]
    assert all(file.is_file() for file in opened)


def test_tidying_does_not_take_away_what_was_just_downloaded(site, key, program, monkeypatch):
    monkeypatch.setattr(updates, "TIDY_AFTER", (900,))
    _publish(site, key)
    it = program()
    _downloaded(it)
    _rest(it, 1.2)
    _press(it, "Перезапустить")
    wait(it.view, lambda: not it.frame.winfo_exists(), 20, "окно не закрылось")
    assert it.exe.read_bytes() == COMES_UP


def test_an_answer_that_comes_during_the_download_is_too_late(site, key, program):
    _publish(site, key, content=COMES_UP + b"#" * 300_000)
    it = program()
    _until(it, "Вышла версия")
    asked = []
    it.updates._run = lambda task, *args, done, failed: asked.append((done, failed))
    it.updates.look()
    it.updates.load()
    offer = it.updates.offer
    asked[0][0](offer)
    asked[0][1](OSError("поздно"))
    assert it.updates.busy == "loading" and "Скачиваю" in _shown(it)


def test_a_check_switched_off_in_another_window_is_off_here(site, key, program, tmp_path):
    it = program(settings=Settings(tmp_path / "settings.json"))
    Settings(tmp_path / "settings.json").put(check=False)
    _rest(it)
    assert site.asked == []


def test_an_old_program_left_without_its_name_gets_it_back_later(
        site, key, program, monkeypatch):
    monkeypatch.setattr(updates, "TRY_AGAIN", 100)
    _publish(site, key, content=CRASHES)
    it = program()
    _downloaded(it)
    real, left = install.put_back, [2]

    def held(*args):
        if left[0]:
            left[0] -= 1
            raise PermissionError(13, "held")
        real(*args)

    monkeypatch.setattr(install, "put_back", held)
    texts = []
    _answering(it, "Понятно", texts)
    _press(it, "Перезапустить")
    wait(it.view, lambda: texts, 20)
    assert "PDF-Tools.old-1.0.0.exe" in texts[0]
    wait(it.view, lambda: _names(it.exe) == ["PDF-Tools.exe"], 20,
         "прежняя программа не вернулась")
    assert it.exe.read_bytes() == b"old program"


def test_a_window_opened_at_the_last_moment_is_noticed(site, key, program):
    _publish(site, key)
    seen = iter([False, True])  # when the button is pressed and before the replacing
    it = program(copies=SimpleNamespace(others=lambda: next(seen)))
    _downloaded(it)
    texts = []
    _answering(it, "Понятно", texts)
    _press(it, "Перезапустить")
    assert "Закройте другие окна" in texts[0]
    assert it.exe.read_bytes() == b"old program" and it.updates.downloaded


def _left_behind(it, *versions):
    for version in versions:
        install.old_name(it.exe, version).write_bytes(b"older")


def _drawing_fails(monkeypatch):
    """Tk itself only prints such errors."""
    monkeypatch.setattr(_session_root, "report_callback_exception",
                        lambda *_args: None, raising=False)
    monkeypatch.setattr(editor, "page_image", lambda *_args: 1 / 0)


def test_the_previous_programs_stay_until_the_next_start_that_draws_a_document(
        site, program, tmp_path, monkeypatch):
    monkeypatch.setattr(updates, "TIDY_AFTER", (50,))
    document = _pdf(tmp_path / "doc.pdf")
    it = program()
    _left_behind(it, "0.9.0", "0.10.0")
    kept = _names(it.exe)
    _rest(it)
    assert _names(it.exe) == kept, "окно открылось, но документа ещё не было"
    with monkeypatch.context() as spoiled:
        spoiled.setattr(it.view.editor, "open_pdf", lambda _path: 1 / 0)
        _answering(it, "Понятно", [])
        assert not it.view.open_pdf(document)
        _rest(it)
        assert _names(it.exe) == kept, "документ не открылся"
    with monkeypatch.context() as spoiled:
        _drawing_fails(spoiled)
        assert it.view.open_pdf(document)
        _rest(it)
        assert _names(it.exe) == kept, "страница не нарисовалась"
    with monkeypatch.context() as spoiled:
        spoiled.setattr(it.view.editor, "_visible", lambda: (0, 0, 0, 0))
        assert it.view.open_pdf(document)
        _rest(it)
        assert _names(it.exe) == kept, "страница вся за краем окна"
    assert it.view.open_pdf(document)
    _rest(it)
    assert _names(it.exe) == ["PDF-Tools.exe"]


def test_two_broken_versions_do_not_push_out_the_one_that_works(
        site, program, tmp_path, monkeypatch):
    monkeypatch.setattr(updates, "TIDY_AFTER", (50,))
    it = program()
    _left_behind(it, "1.0.0", "1.1.0")
    it.updates.welcome_back()
    _rest(it)
    assert _names(it.exe) == ["PDF-Tools.exe", "PDF-Tools.old-1.0.0.exe",
                              "PDF-Tools.old-1.1.0.exe"]


def test_a_document_drawn_right_after_the_update_is_not_enough(
        site, program, tmp_path, monkeypatch):
    monkeypatch.setattr(updates, "TIDY_AFTER", (50,))
    it = program()
    _left_behind(it, "1.0.0")
    it.updates.just_updated = True
    it.view.open_pdf(_pdf(tmp_path / "doc.pdf"))
    _rest(it)
    assert _names(it.exe) == ["PDF-Tools.exe", "PDF-Tools.old-1.0.0.exe"]


def test_nothing_is_tidied_away_while_an_update_goes_on(
        site, key, program, tmp_path, monkeypatch):
    """Linux, unlike Windows, would let a running program delete its own file."""
    monkeypatch.setattr(updates, "TRY_AGAIN", 100)
    _publish(site, key, content=f"#!{sys.executable}\nimport time\ntime.sleep(2)\n".encode())
    it = program()
    _downloaded(it)
    monkeypatch.setattr(updates, "TIDY_AFTER", (300, 600))  # the new one is still starting
    it.view.open_pdf(_pdf(tmp_path / "doc.pdf"))
    it.frame.update()
    _left_behind(it, "0.9.0")
    real, left = install.put_back, [3]

    def held(*args):
        if left[0]:
            left[0] -= 1
            raise PermissionError(13, "held")
        real(*args)

    monkeypatch.setattr(install, "put_back", held)
    texts = []
    _answering(it, "Понятно", texts)
    _press(it, "Перезапустить")
    wait(it.view, lambda: texts, 20)
    wait(it.view, lambda: _names(it.exe) == ["PDF-Tools.exe"], 20,
         f"прежняя программа пропала: {_names(it.exe)}")
    assert it.exe.read_bytes() == b"old program"


def test_a_document_spoiled_meanwhile_is_named_and_nothing_is_replaced(
        site, key, program, tmp_path):
    _publish(site, key)
    it = program()
    document = _pdf(tmp_path / "Договор.pdf")
    it.view.open_pdf(document)
    _downloaded(it)
    document.write_bytes(b"not a pdf any more")
    texts = []
    _answering(it, "Понятно", texts)
    _press(it, "Перезапустить")
    wait(it.view, lambda: texts, 20)
    assert "«Договор.pdf» на диске больше не читается" in texts[0]
    assert it.exe.read_bytes() == b"old program" and it.updates.downloaded
