"""What is remembered between runs."""
import sys

import pytest

from app.settings import Settings


def test_values_survive_a_restart(tmp_path):
    path = tmp_path / "new" / "settings.json"
    settings = Settings(path)
    settings.put(check=False, checked=5.5, offer="Да")
    again = Settings(path)
    assert (again.get("check", bool, True), again.get("checked", float, 0.0),
            again.get("offer", str, "")) == (False, 5.5, "Да")
    again.put(offer=None)
    assert Settings(path).get("offer", str, "нет") == "нет"
    assert [file.name for file in path.parent.iterdir()] == ["settings.json"]


@pytest.mark.parametrize("text", [
    b"", b"{", b"[]", b"\xff\xfe", b'{"check": "no", "checked": true}', b"[" * 100_000])
def test_a_damaged_file_means_the_usual_settings(tmp_path, text):
    path = tmp_path / "settings.json"
    path.write_bytes(text)
    settings = Settings(path)
    assert settings.get("check", bool, True) is True
    assert settings.get("checked", float, 0.0) == 0.0
    settings.put(check=False)
    assert Settings(path).get("check", bool, True) is False


@pytest.mark.skipif(sys.platform == "win32", reason="файл вместо папки")
def test_nowhere_to_write_is_no_trouble(tmp_path):
    (tmp_path / "file").write_bytes(b"")
    settings = Settings(tmp_path / "file" / "settings.json")
    settings.put(check=False)
    assert settings.get("check", bool, True) is False


def test_two_windows_do_not_undo_each_other(tmp_path):
    path = tmp_path / "settings.json"
    first, second = Settings(path), Settings(path)
    second.put(check=False)
    assert first.get("check", bool, True) is False
    first.put(checked=1.0)
    assert Settings(path).get("check", bool, True) is False


def test_a_choice_that_could_not_be_written_holds_and_is_written_later(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    settings = Settings(path)
    assert settings.put(check=True)

    def held(*_args):
        raise PermissionError(13, "held")

    with monkeypatch.context() as patch:
        patch.setattr("app.settings.os.replace", held)
        assert not settings.put(check=False)
    assert settings.get("check", bool, True) is False
    assert settings.put(checked=1.0)
    assert Settings(path).get("check", bool, True) is False


def test_a_file_held_by_another_program_is_not_taken_for_an_empty_one(tmp_path, monkeypatch):
    settings = Settings(tmp_path / "settings.json")
    settings.put(check=False)

    def held(*_args):
        raise PermissionError(13, "held")

    with monkeypatch.context() as patch:
        patch.setattr("pathlib.Path.read_text", held)
        assert settings.get("check", bool, True) is False
        settings.put(checked=1.0)
    assert settings.get("check", bool, True) is False


def test_half_a_character_in_the_file(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"offer": "\\ud800"}')
    assert Settings(path).put(check=False)
    assert Settings(path).get("check", bool, True) is False
