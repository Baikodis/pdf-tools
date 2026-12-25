"""The real program started by its previous version: when it says that all is well.

In the place of PDF-Tools.exe is a script that runs this very code, some of it
spoiled on purpose.
"""
import sys
import time
import tkinter as tk
from pathlib import Path

import pytest

from app import install
from conftest import write_pdf

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="скрипт вместо .exe")

try:
    tk.Tk().destroy()
except tk.TclError:  # pragma: no cover
    pytest.skip("нет дисплея для Tk", allow_module_level=True)

PROGRAM = """#!{python}
import os, sys
sys.path.insert(0, {root!r})
import run
from app import editor, install, main

def claim(answer, real=install.claim):
    import tkinter
    view = tkinter._default_root.view
    with open({seen!r}, "w") as file:
        file.write(repr((view.winfo_toplevel().title(), view.editor._page_view is not None)))
    view.after({stay}, view.winfo_toplevel().destroy)
    return real(answer)

install.claim = claim
{spoiled}
sys.exit(run.main(sys.argv[1:]))
"""


@pytest.fixture
def update(tmp_path):
    folder = tmp_path / "program"
    folder.mkdir()
    exe, seen = folder / "PDF-Tools.exe", tmp_path / "seen"
    exe.write_bytes(b"old program")

    def replace(document, spoiled="", limit=60, stay=300):
        fresh = install.fresh_name(exe)
        fresh.write_text(PROGRAM.format(
            python=sys.executable, root=str(Path(__file__).resolve().parents[1]),
            seen=str(seen), spoiled=spoiled, stay=stay))
        fresh.chmod(0o755)
        install.replace_and_start(exe, fresh, "1.0.0", str(document), limit=limit)
        return eval(seen.read_text())

    replace.exe, replace.seen = exe, seen
    return replace


def _names(exe):
    return sorted(file.name for file in exe.parent.iterdir())


def test_it_answers_with_the_document_on_the_screen(update, tmp_path):
    title, drawn = update(write_pdf(tmp_path / "Договор.pdf", ["Договор"]))
    assert title == "Договор.pdf – PDF Tools" and drawn
    assert _names(update.exe) == ["PDF-Tools.exe", "PDF-Tools.old-1.0.0.exe"]


@pytest.mark.parametrize("document", ["", "/нет/такого.pdf"])
def test_without_a_document_the_window_is_enough(update, document):
    assert update(document) == ("PDF Tools", False)


@pytest.mark.parametrize("spoiled", [
    pytest.param("editor.page_count = lambda _path: 1 / 0", id="не читает документ"),
    pytest.param("editor.page_image = lambda *_args: 1 / 0", id="не рисует страницу"),
    pytest.param("editor.page_image = lambda *_args: os._exit(3)", id="падает без слов"),
])
def test_a_version_that_cannot_show_the_document_is_undone(update, tmp_path, spoiled):
    document = write_pdf(tmp_path / "doc.pdf", ["Договор"])
    with pytest.raises(install.Refused, match="Возвращена прежняя"):
        update(document, spoiled)
    assert update.exe.read_bytes() == b"old program" and not update.seen.exists()
    assert _names(update.exe) == ["PDF-Tools.exe"]


def test_a_version_that_hangs_on_the_document_is_undone(update, tmp_path):
    document = write_pdf(tmp_path / "doc.pdf", ["Договор"])
    with pytest.raises(install.Refused, match="Возвращена прежняя"):
        update(document, "import time; editor.page_image = lambda *_args: time.sleep(60)", 15)
    assert update.exe.read_bytes() == b"old program" and not update.seen.exists()


def test_the_document_it_was_started_with_does_not_drop_the_previous_program(update, tmp_path):
    document = write_pdf(tmp_path / "doc.pdf", ["Договор"])
    update(document, """
from app import updates
updates.TIDY_AFTER = (10,)

def built(exe, real=main.build_window):
    root = real(exe)
    root.view.updates.exe = install.Path({exe!r})
    return root

main.build_window = built
""".replace("{exe!r}", repr(str(update.exe))), stay=1500)
    time.sleep(2.5)
    assert _names(update.exe) == ["PDF-Tools.exe", "PDF-Tools.old-1.0.0.exe"]
