import sys
import tkinter as tk
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.dnd import (  # noqa: E402
    looks_like_image, looks_like_pdf, parse_drop, sort_dropped,
)
from conftest import write_pdf  # noqa: E402

try:
    _probe = tk.Tk()
    _probe.withdraw()
except tk.TclError:  # pragma: no cover
    pytest.skip("нет дисплея для Tk", allow_module_level=True)


@pytest.fixture
def picture(tmp_path):
    path = tmp_path / "подпись.png"
    Image.new("RGB", (60, 40), (0, 160, 0)).save(path)
    return path


def as_windows(path: Path) -> str:
    return str(path).replace("/", "\\")


def windows_exists(path: Path) -> bool:
    """Stands in for Path.exists on Windows, where the separator is a backslash."""
    return Path(str(path).replace("\\", "/")).exists()


def test_backslash_path_is_not_eaten_by_tcl_escapes(picture):
    """The reported bug: a dropped .png answered «Не тот файл».

    Tcl reads \\a, \\v, \\U in a Windows path as escape sequences, so the
    interpreter's own split returns a name that no longer exists.
    """
    payload = as_windows(picture)
    mangled = str(_probe.tk.splitlist(payload)[0])
    assert not windows_exists(Path(mangled)), (
        "если Tcl перестал портить путь, этот тест больше не про то"
    )

    dropped = parse_drop(_probe, payload, exists=windows_exists)
    assert [str(p).replace("\\", "/") for p in dropped] == [str(picture)]


def test_two_backslash_paths(tmp_path, picture):
    pdf = write_pdf(tmp_path / "акт.pdf", ["Согласие"])
    data = f"{as_windows(pdf)} {as_windows(picture)}"
    dropped = parse_drop(_probe, data, exists=windows_exists)
    assert {str(p).replace("\\", "/") for p in dropped} == {str(pdf), str(picture)}


def test_path_with_spaces_in_braces(tmp_path):
    path = tmp_path / "моя подпись.png"
    Image.new("RGB", (10, 10), (1, 2, 3)).save(path)
    assert parse_drop(_probe, "{%s}" % path) == [path]

    braced_windows = "{%s}" % as_windows(path)
    dropped = parse_drop(_probe, braced_windows, exists=windows_exists)
    assert [str(p).replace("\\", "/") for p in dropped] == [str(path)]


def test_unbraced_path_with_spaces(tmp_path):
    path = tmp_path / "моя подпись.png"
    Image.new("RGB", (10, 10), (1, 2, 3)).save(path)
    assert parse_drop(_probe, str(path)) == [path]


def test_forward_slash_path_still_works(picture):
    assert parse_drop(_probe, str(picture)) == [picture]


def test_missing_file_is_returned_for_the_error_message():
    dropped = parse_drop(_probe, "C:/nowhere/ghost.png")
    assert dropped == [Path("C:/nowhere/ghost.png")]


def test_empty_drop_is_not_a_crash():
    assert parse_drop(_probe, "") == []
    assert parse_drop(_probe, "   ") == []


def test_image_is_recognised_by_content_not_extension(tmp_path):
    odd = tmp_path / "снимок.jfif"  # browsers save JPEG under this name
    Image.new("RGB", (30, 20), (200, 10, 10)).save(odd, format="JPEG")
    assert looks_like_image(odd)
    _pdf, images = sort_dropped([odd])
    assert images == [odd], "картинку нельзя отвергать из-за незнакомого расширения"


def test_pdf_is_recognised_by_content(tmp_path):
    disguised = tmp_path / "договор.bin"
    write_pdf(disguised, ["Согласие"])
    assert looks_like_pdf(disguised)
    pdf, _images = sort_dropped([disguised])
    assert pdf == disguised


def test_text_file_is_neither(tmp_path):
    junk = tmp_path / "notes.txt"
    junk.write_text("hello", encoding="utf-8")
    assert sort_dropped([junk]) == (None, [])


def test_pdf_and_images_are_told_apart(tmp_path, picture):
    pdf = write_pdf(tmp_path / "акт.pdf", ["Согласие"])
    second = tmp_path / "вторая.png"
    Image.new("RGB", (20, 20), (5, 5, 5)).save(second)
    found_pdf, images = sort_dropped([picture, pdf, second])
    assert found_pdf == pdf
    assert images == [picture, second]


def test_a_directory_is_ignored(tmp_path):
    assert sort_dropped([tmp_path]) == (None, [])
