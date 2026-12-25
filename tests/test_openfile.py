"""Handing files over to the system: only what can be checked without Windows."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import openfile  # noqa: E402


def test_showing_the_folder_does_not_wait_for_explorer(tmp_path, monkeypatch):
    """The window froze until the Explorer window was closed."""
    target = tmp_path / "договор, подписан.pdf"
    target.write_bytes(b"%PDF")
    started = []
    monkeypatch.setattr(openfile.sys, "platform", "win32")
    monkeypatch.setattr(openfile.subprocess, "Popen", started.append)
    monkeypatch.setattr(
        openfile.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError)
    )
    openfile.show_in_folder(target)
    assert started == [f'explorer /select,"{target}"']
