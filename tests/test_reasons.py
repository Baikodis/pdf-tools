import errno
import sys
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.editor import page_count, page_size  # noqa: E402
from app.picture import Picture  # noqa: E402
from app.reasons import plain, sentence  # noqa: E402


def _error(act):
    with pytest.raises(Exception) as caught:
        act()
    return caught.value


def test_real_errors_of_the_libraries(tmp_path, monkeypatch):
    broken = tmp_path / "договор.pdf"
    broken.write_bytes(b"%PDF-1.7\n" + bytes(300))
    assert "повреждён" in plain(_error(lambda: page_size(broken, 0)))
    locked = tmp_path / "locked.pdf"
    with pymupdf.open() as doc:
        doc.new_page()
        doc.save(locked, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="1", owner_pw="2")
    assert "паролем" in plain(_error(lambda: (page_count(locked), page_size(locked, 0))))
    assert "не нашлись" in plain(_error(lambda: page_count(tmp_path / "нет.pdf")))
    assert "не нашлись" in plain(_error(lambda: Picture(tmp_path / "нет.png")))
    Image.new("1", (400, 400)).save(tmp_path / "big.png")
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
    assert "слишком большая" in plain(_error(lambda: Picture(tmp_path / "big.png")))


@pytest.mark.parametrize("said, reason", [
    ("code=2: cannot open file 'C:\\Папка\\x.pdf.1a.part': Permission denied", "нет доступа"),
    ("PermissionError: [Errno 13] Permission denied: 'D:\\Отчёт.docx'", "нет доступа"),
    ("[WinError 32] Процесс не может получить доступ к файлу", "нет доступа"),
    ("[Errno 21] Is a directory: 'a.part' -> 'a.pdf'", "уже есть папка"),
    (str(OSError(errno.ENOSPC, "No space left on device")), "на диске не осталось места"),
    ("unrecognized data stream contents when reading image file", "повреждён"),
])
def test_known_reasons_come_without_paths(said, reason):
    assert reason in plain(said) and "part" not in plain(said)


def test_our_own_words_stay_and_the_unknown_is_named():
    assert plain(ValueError("В этом PDF нет страниц")) == "В этом PDF нет страниц"
    assert sentence("диск полон") == "Диск полон"
    assert plain("Traceback…\nKeyError: 'ключ'") == (
        "неожиданный сбой. Подробности: KeyError: 'ключ'")
