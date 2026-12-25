"""Replacing the program, with small scripts in the place of the two .exe."""
import os
import shutil
import sys
import time
from pathlib import Path

import pytest

from app import install

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="скрипт вместо .exe")

OLD = b"old program"
STARTS = 'open(sys.argv[2], "x").close()\nopen(HERE + "/seen", "w").write(repr(sys.argv[1:]))'
CRASHES = "sys.exit(1)"
HANGS = "import time; time.sleep(60)"


def _script(path: Path, body: str) -> Path:
    path.write_text(f"#!{sys.executable}\nimport os, sys\nHERE = os.getcwd()\n{body}\n")
    path.chmod(0o755)
    return path


@pytest.fixture
def exe(tmp_path):
    exe = tmp_path / "PDF-Tools.exe"
    exe.write_bytes(OLD)
    return exe


def _replace(exe, body, **options):
    fresh = _script(install.fresh_name(exe), body)
    install.replace_and_start(
        exe, fresh, "1.0.0", "C:\\Договор.pdf", **{"limit": 10, "patience": 0.3, **options})


def _names(exe):
    return sorted(file.name for file in exe.parent.iterdir())


def test_the_new_program_takes_the_place_and_gets_the_document(exe):
    _replace(exe, STARTS)
    old = install.old_name(exe, "1.0.0")
    assert old.name == "PDF-Tools.old-1.0.0.exe" and old.read_bytes() == OLD
    assert STARTS.splitlines()[0] in exe.read_text()
    deadline = time.monotonic() + 5
    while not (seen := exe.with_name("seen")).exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    time.sleep(0.1)
    said = eval(seen.read_text())
    assert said[0] == install.AFTER_UPDATE and said[2] == "C:\\Договор.pdf"
    seen.unlink()
    install.drop_old(exe)
    assert _names(exe) == ["PDF-Tools.exe"]


@pytest.mark.parametrize("body,limit", [(CRASHES, 10), (HANGS, 0.5)])
def test_a_new_program_that_does_not_come_up_is_undone(exe, body, limit):
    with pytest.raises(install.Refused, match="не запустилась"):
        _replace(exe, body, limit=limit)
    assert exe.read_bytes() == OLD
    assert _names(exe) == ["PDF-Tools.exe"]


def test_an_antivirus_that_removes_the_new_program(exe, monkeypatch):
    def start(exe, *_args):
        exe.unlink()
        raise FileNotFoundError(exe)

    monkeypatch.setattr(install, "_start", start)
    with pytest.raises(install.Refused, match="не запустилась"):
        _replace(exe, STARTS)
    assert exe.read_bytes() == OLD and _names(exe) == ["PDF-Tools.exe"]


def _held(monkeypatch, name, times):
    """`os.replace` and `os.rename` refuse to touch a file so many times."""
    left = {"times": times}
    for function in ("replace", "rename"):
        def tried(source, target, real=getattr(os, function)):
            if Path(source).name.endswith(name) and left["times"]:
                left["times"] -= 1
                raise PermissionError(13, "held", str(source))
            real(source, target)
        monkeypatch.setattr(install.os, function, tried)


@pytest.mark.parametrize("name", [".exe", ".update"])
def test_a_file_held_for_a_moment_is_waited_for(exe, monkeypatch, name):
    _held(monkeypatch, name, 2)
    _replace(exe, STARTS, patience=5)
    assert install.old_name(exe, "1.0.0").read_bytes() == OLD


@pytest.mark.parametrize("name", [".exe", ".update"])
def test_a_file_held_for_long_changes_nothing(exe, monkeypatch, name):
    fresh = _script(install.fresh_name(exe), STARTS)
    _held(monkeypatch, name, 4)  # until the patience of 0.3 s is over
    with pytest.raises(install.Refused, match="держит"):
        install.replace_and_start(exe, fresh, "1.0.0", limit=5, patience=0.3)
    assert exe.read_bytes() == OLD
    assert not install.old_name(exe, "1.0.0").exists()


def test_when_nothing_helps_the_old_program_is_named(exe, monkeypatch):
    _held(monkeypatch, ".update", 100)
    real = os.rename

    def never(source, target):
        if Path(target) == exe:
            raise PermissionError(13, "held")
        real(source, target)

    monkeypatch.setattr(install.os, "rename", never)
    fresh = _script(install.fresh_name(exe), STARTS)
    with pytest.raises(install.Refused, match=r"PDF-Tools\.old-1\.0\.0\.exe"):
        install.replace_and_start(exe, fresh, "1.0.0", limit=5, patience=0.3)
    assert install.old_name(exe, "1.0.0").read_bytes() == OLD


def test_an_antivirus_that_removes_the_new_program_while_it_is_put_aside(exe, monkeypatch):
    old = install.old_name(exe, "1.0.0")
    old.write_bytes(OLD)
    exe.write_bytes(b"new")

    def vanishes(source, target, real=os.replace):
        if Path(source) == exe and exe.exists():
            exe.unlink()
            raise PermissionError(13, "held")
        real(source, target)

    monkeypatch.setattr(install.os, "replace", vanishes)
    install.put_back(exe, old, 1)
    assert exe.read_bytes() == OLD and _names(exe) == ["PDF-Tools.exe"]


def test_a_failed_program_still_on_its_way_out_leaves_no_file(exe, monkeypatch):
    left = [2]

    def held(self, *args, real=Path.unlink, **options):
        if self.suffix == ".update" and left[0]:
            left[0] -= 1
            raise PermissionError(13, "held")
        real(self, *args, **options)

    monkeypatch.setattr(Path, "unlink", held)
    with pytest.raises(install.Refused, match="не запустилась"):
        _replace(exe, CRASHES, patience=5)
    assert _names(exe) == ["PDF-Tools.exe"]


def test_an_old_program_that_cannot_be_renamed_is_copied_back(exe, monkeypatch):
    _held(monkeypatch, ".old-1.0.0.exe", 1000)
    with pytest.raises(install.Refused, match="не запустилась"):
        _replace(exe, CRASHES)
    assert exe.read_bytes() == OLD
    assert install.old_name(exe, "1.0.0").read_bytes() == OLD


def test_the_old_program_knows_that_it_is_one(exe):
    assert install.set_aside(install.old_name(exe, "1.0.0"))
    assert not install.set_aside(exe)


def test_power_lost_between_the_renames_heals_by_itself(exe):
    old = install.old_name(exe, "1.0.0")
    os.rename(exe, old)
    install.heal(old)
    assert exe.read_bytes() == OLD
    install.drop_old(exe)
    assert _names(exe) == ["PDF-Tools.exe"]


def test_healing_leaves_a_present_program_alone(exe):
    old = install.old_name(exe, "1.0.0")
    old.write_bytes(b"older")
    install.heal(old)
    install.heal(exe)
    assert exe.read_bytes() == OLD and old.read_bytes() == b"older"


def test_tidying_touches_only_our_leftovers(exe):
    kept = ["PDF-Tools.exe", "PDF-Tools.old.exe", "PDF-Tools.old-1.exe", "PDF-Tools (1).exe",
            "PDF-Tools.12345678.updates", "Договор.update", "Other.old-1.0.0.exe",
            "PDF-Tools.old-1.0.0.exe"]
    fresh = "PDF-Tools.0a1b2c3d.update"  # another window may be about to install it
    for name in kept + [fresh]:
        exe.with_name(name).write_bytes(b"x")
    install.tidy(exe)
    assert _names(exe) == sorted([*kept, fresh])
    yesterday = time.time() - 25 * 60 * 60
    os.utime(exe.with_name(fresh), (yesterday, yesterday))
    install.tidy(exe)
    assert _names(exe) == sorted(kept)


def test_only_the_old_programs_of_this_one_are_dropped(exe):
    kept = ["PDF-Tools.exe", "PDF-Tools.old-1.exe", "PDF-Tools.old-1.0.0.pdf",
            "Other.old-1.0.0.exe", "PDF-Tools.0a1b2c3d.update"]
    for name in kept + ["PDF-Tools.old-1.0.0.exe", "pdf-tools.OLD-1.10.0.exe"]:
        exe.with_name(name).write_bytes(b"x")
    install.drop_old(exe)
    assert _names(exe) == sorted(kept)


def test_the_only_program_is_not_dropped(exe):
    old = install.old_name(exe, "1.0.0")
    exe.rename(old)
    install.drop_old(exe)
    assert old.exists()


def test_updates_in_a_row_keep_the_oldest_and_the_last(exe):
    for version in ("1.9.0", "1.10.0", "1.11.0", "1.12.0"):
        fresh = _script(install.fresh_name(exe), STARTS)
        install.replace_and_start(exe, fresh, version, limit=10)
        kept = [name for name in _names(exe) if ".old" in name]
        assert "PDF-Tools.old-1.9.0.exe" in kept and f"PDF-Tools.old-{version}.exe" in kept
        assert len(kept) <= 2
    assert install.old_name(exe, "1.9.0").read_bytes() == OLD


def test_only_one_of_the_two_programs_has_the_last_word(tmp_path):
    answer = tmp_path / "answer"
    assert install.claim(answer) and not install.claim(answer)
    assert not install.claim(tmp_path / "gone" / "answer")  # tidied up already


def test_a_folder_closed_for_writing(exe, monkeypatch):
    def denied(*_args, **_options):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(Path, "touch", denied)
    with pytest.raises(install.Refused, match="нельзя записать"):
        install.check_room(exe, 10)


def test_a_full_disk(exe, monkeypatch):
    usage = shutil.disk_usage(exe.parent)
    monkeypatch.setattr(install.shutil, "disk_usage", lambda _path: usage._replace(free=10 ** 6))
    with pytest.raises(install.Refused, match="не хватает места"):
        install.check_room(exe, 10 ** 6)
    assert _names(exe) == ["PDF-Tools.exe"]


def test_an_exe_moved_while_running(exe):
    fresh = _script(install.fresh_name(exe), STARTS)
    exe.rename(exe.with_name("Мой PDF.exe"))
    with pytest.raises(install.Refused, match="перенесён"):
        install.replace_and_start(exe, fresh, "1.0.0")


def test_an_answer_at_the_very_last_moment_counts(tmp_path):
    """The new program answers just as the old one has lost its patience."""
    answer = tmp_path / "answer"

    class Process:
        def poll(self):
            assert install.claim(answer)
            return 0

    assert install._came_up(Process(), answer, 10)
