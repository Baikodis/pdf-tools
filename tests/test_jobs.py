"""Conversion runs in a child process. These tests check that contract.

Threads were the previous design and they crashed the program: the garbage
collector fired inside the worker, called a tkinter object's __del__, and that
touched Tcl from the wrong thread.
"""
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.cli import main as cli_main  # noqa: E402
from app.jobs import ConversionJob, interpreter  # noqa: E402
from conftest import write_pdf  # noqa: E402

PAGES = ["Согласие на обработку персональных данных", "Вторая страница", "Третья"]


def drain(job, seconds=120):
    """Poll the way the window does, and return the final update."""
    deadline = time.monotonic() + seconds
    seen = []
    while time.monotonic() < deadline:
        update = job.poll()
        if update.total:
            seen.append((update.done, update.total))
        if update.finished:
            return update, seen
        time.sleep(0.05)
    job.stop()
    pytest.fail("конвертация не завершилась вовремя")


@pytest.fixture
def pdf(tmp_path, cyrillic_font):
    return write_pdf(tmp_path / "doc.pdf", PAGES, cyrillic_font)


@pytest.mark.parametrize("mode", ["rich", "text"])
def test_every_mode_produces_a_file(pdf, tmp_path, mode):
    out = tmp_path / f"{mode}.docx"
    update, seen = drain(ConversionJob(pdf, out, mode))
    assert update.ok, update.error
    assert out.exists() and out.stat().st_size > 0
    assert update.kept is not None and update.kept > 0.9
    assert seen, "прогресс не приходил"
    assert seen[-1][0] == seen[-1][1], "последний шаг должен быть последней страницей"


def test_page_range_reaches_the_child(pdf, tmp_path):
    from docx import Document

    out = tmp_path / "range.docx"
    update, _ = drain(ConversionJob(pdf, out, "rich", first=1, last=2))
    assert update.ok, update.error
    body = "\n".join(p.text for p in Document(out).paragraphs)
    assert "Вторая страница" in body
    assert "Согласие" not in body


def test_a_broken_pdf_is_reported_not_silently_swallowed(tmp_path):
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4 this is not really a pdf")
    update, _ = drain(ConversionJob(broken, tmp_path / "out.docx", "rich"), seconds=60)
    assert update.finished and not update.ok
    assert update.error.strip(), "ошибка обязана быть объяснена"


def test_missing_file_is_reported(tmp_path):
    update, _ = drain(
        ConversionJob(tmp_path / "ghost.pdf", tmp_path / "out.docx", "rich"), seconds=60
    )
    assert not update.ok
    assert update.error.strip()


def test_stop_kills_the_child(pdf, tmp_path):
    job = ConversionJob(pdf, tmp_path / "killed.docx", "rich")
    job.stop()
    assert job.process.poll() is not None


def test_interpreter_prefers_the_console_python(monkeypatch, tmp_path):
    """pythonw has no stdout, so the child must be started with python.exe."""
    fake_dir = tmp_path / "runtime"
    fake_dir.mkdir()
    (fake_dir / "python.exe").write_text("")
    monkeypatch.setattr("app.jobs.sys.executable", str(fake_dir / "pythonw.exe"))
    assert interpreter() == str(fake_dir / "python.exe")


def test_cli_speaks_the_expected_protocol(pdf, tmp_path, capsys):
    out = tmp_path / "cli.docx"
    code = cli_main(["--pdf", str(pdf), "--out", str(out), "--mode", "rich"])
    printed = capsys.readouterr().out
    assert code == 0
    assert "PROGRESS 1 3" in printed
    assert "KEPT " in printed
    assert printed.strip().endswith("DONE")


def test_cli_returns_failure_on_a_bad_file(tmp_path, capsys):
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"not a pdf at all")
    code = cli_main(["--pdf", str(broken), "--out", str(tmp_path / "x.docx")])
    assert code == 1
    assert "Traceback" in capsys.readouterr().err
