"""Putting a new PDF-Tools.exe in the place of the running one.

Windows does not let a running .exe be overwritten or deleted, but does let it be
renamed. So the old one steps aside, the new one takes its name and is started,
and the old program stays alive, document and all, until the new one says that
its window is up and shows the same document. No word from it - the old file gets
its name back and the old window goes on as if nothing had happened.

The old file is kept beside even then, until the new program, started once more,
has drawn a document (`drop_old`): whatever breaks later, there is one that works.
If the new one is updated before that, it has proved nothing, and the oldest file
is kept as well: that one did work (`drop_unproven`).

Between the two renames there is a moment without PDF-Tools.exe. If the power
fails just then, the old program lies beside under its other name; started from
there, it puts itself back (`heal`).

PyInstaller reads modules out of the .exe by its path, whenever one is imported
for the first time. Hence no first imports between `swap` and the end, and no
update while another copy of the program is open.
"""
from __future__ import annotations

import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import suppress
from hashlib import sha256
from pathlib import Path
from typing import Callable

AFTER_UPDATE = "--after-update"

PATIENCE = 15  # seconds an antivirus may hold a file
LAST_BREATH = 3  # seconds a program that has been stopped may hold its file
START_LIMIT = 120  # seconds the new program has to show its window
SPARE_ROOM = 50 * 1024 * 1024
ABANDONED = 24 * 60 * 60  # a downloaded file nobody has put in for so long

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_OLD = re.compile(r"(.+)\.old-(\d+)\.(\d+)\.(\d+)\.exe", re.IGNORECASE)


class Refused(Exception):
    """Nothing has changed; its text is for the person at the window."""


class Stranded(Refused):
    """The old program is whole, but still under its other name."""

    def __init__(self, old: Path) -> None:
        super().__init__(
            f"Новая версия не встала, а вернуть имя прежней мешает другая программа. "
            f"Прежняя лежит рядом: {old.name}. Она работает, запустите её.")
        self.old = old


def running_exe() -> Path | None:
    """The file that an update replaces; None when running from the sources."""
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        return Path(sys.executable)
    return None


# ---- the files -------------------------------------------------------------

def fresh_name(exe: Path) -> Path:
    return exe.with_name(f"{exe.stem}.{secrets.token_hex(4)}.update")


def old_name(exe: Path, version: str) -> Path:
    return exe.with_name(f"{exe.stem}.old-{version}.exe")


def set_aside(exe: Path) -> bool:
    """Whether this is an old program under its other name. It is not updated:
    the one to be updated lies beside it."""
    return _OLD.fullmatch(exe.name) is not None


def _old_programs(exe: Path) -> list[Path]:
    """The lowest version first."""
    found = ((_OLD.fullmatch(file.name), file) for file in exe.parent.iterdir())
    return [file for _version, file in sorted(
        (tuple(map(int, name.group(2, 3, 4))), file) for name, file in found
        if name and name[1].lower() == exe.stem.lower())]


def drop_old(exe: Path) -> None:
    """`exe` works, the previous programs are not needed any more."""
    if not exe.exists():
        return
    with suppress(OSError):
        for file in _old_programs(exe):
            with suppress(OSError):
                file.unlink()


def drop_unproven(exe: Path, last: Path) -> None:
    """After an update from `last`: of all the old programs two are enough."""
    with suppress(OSError):
        for file in _old_programs(exe)[1:]:
            if file != last:
                with suppress(OSError):
                    file.unlink()


def tidy(exe: Path) -> None:
    """Delete abandoned downloads. A recent one may belong to this very window or
    to another one."""
    fresh = re.compile(rf"{re.escape(exe.stem)}\.[0-9a-f]{{8}}\.update", re.IGNORECASE)
    with suppress(OSError):
        for file in list(exe.parent.iterdir()):
            with suppress(OSError):
                if (fresh.fullmatch(file.name)
                        and abs(time.time() - file.stat().st_mtime) > ABANDONED):
                    file.unlink()


def _copy(source: Path, target: Path) -> None:
    """`target` appears complete, whatever happens to the power, or not at all."""
    fresh = fresh_name(target)
    try:
        with source.open("rb") as whence, fresh.open("xb") as file:
            shutil.copyfileobj(whence, file, 1024 * 1024)
            file.flush()
            os.fsync(file.fileno())
        os.rename(fresh, target)
    except OSError:
        with suppress(OSError):
            fresh.unlink(missing_ok=True)
        raise


def heal(exe: Path) -> None:
    """Started under the name of the old program, with nothing under the proper one."""
    name = _OLD.fullmatch(exe.name)
    if name is None:
        return
    proper = exe.with_name(f"{name[1]}.exe")
    if proper.exists():
        return
    with suppress(OSError):
        _copy(exe, proper)


def check_room(exe: Path, size: int) -> None:
    probe = fresh_name(exe)
    try:
        probe.touch(exist_ok=False)
        probe.unlink()
    except OSError:
        raise Refused(
            "В папку с программой нельзя записать. Перенесите PDF-Tools.exe в свою папку, "
            "например в «Документы», или скачайте новую версию вручную.") from None
    if shutil.disk_usage(exe.parent).free < size + SPARE_ROOM:
        raise Refused("На диске с программой не хватает места для новой версии.")


def _insist(action: Callable[[], object], seconds: float) -> None:
    """Antiviruses open every new .exe for a while."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            action()
            return
        except PermissionError:
            if time.monotonic() > deadline:
                raise
        time.sleep(0.2)


def swap(exe: Path, fresh: Path, old: Path, patience: float = PATIENCE) -> None:
    """Afterwards the new program is `exe` and the old one is `old`, or an error
    is raised and nothing has changed."""
    _insist(lambda: os.replace(exe, old), patience)
    try:
        _insist(lambda: os.rename(fresh, exe), patience)
    except BaseException:
        put_back(exe, old, patience)
        raise


def put_back(exe: Path, old: Path, patience: float = PATIENCE) -> None:
    """The old program is `exe` again."""
    if not old.exists():
        raise FileNotFoundError(old)
    if exe.exists():
        aside = fresh_name(exe)  # it may be running still, so it is not deleted
        with suppress(FileNotFoundError):  # an antivirus has just removed it
            _insist(lambda: os.replace(exe, aside), patience)
        with suppress(OSError):  # it may take a moment to end; else `tidy` will do that
            _insist(aside.unlink, min(patience, LAST_BREATH))
    try:
        _insist(lambda: os.rename(old, exe), patience)
    except PermissionError:
        _copy(old, exe)


# ---- the two programs ------------------------------------------------------

def claim(answer: Path) -> bool:
    """Both programs try to create this file; only one can. The new one does it
    with its window up and the document in it, the old one when it is tired of waiting."""
    try:
        os.close(os.open(answer, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        return True
    except OSError:
        return False


def _start(exe: Path, answer: Path, document: str) -> subprocess.Popen:
    # Without this PyInstaller takes it for a helper of ours and lets it use
    # the unpacked files of the old version.
    environment = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.AllowSetForegroundWindow(-1)
    return subprocess.Popen(
        [str(exe), AFTER_UPDATE, str(answer), document],
        cwd=str(exe.parent), env=environment, close_fds=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def _came_up(process: subprocess.Popen, answer: Path, limit: float) -> bool:
    deadline = time.monotonic() + limit
    while not answer.exists():
        if process.poll() is not None or time.monotonic() > deadline:
            return not claim(answer)  # it may have answered this very moment
        time.sleep(0.1)
    return True


def _stop(process: subprocess.Popen) -> None:
    """The new program is two processes, hence the tree."""
    if process.poll() is not None:
        return
    if sys.platform == "win32":
        taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "taskkill.exe")
        with suppress(OSError, subprocess.SubprocessError):
            subprocess.run([str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                           creationflags=_NO_WINDOW, timeout=15,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        process.kill()
    with suppress(subprocess.TimeoutExpired):
        process.wait(timeout=5)


def replace_and_start(exe: Path, fresh: Path, version: str, document: str = "",
                      limit: float = START_LIMIT, patience: float = PATIENCE) -> None:
    """Returns once the new program is up: this one may leave. Otherwise raises
    Refused, with the old program in its place."""
    if not exe.exists():
        raise Refused("PDF-Tools.exe переименован или перенесён, пока программа открыта. "
                      "Закройте её, откройте снова и повторите.")
    old = old_name(exe, version)
    folder = Path(tempfile.mkdtemp(prefix="pdftools-"))
    try:
        try:
            swap(exe, fresh, old, patience)
        except OSError:
            if not exe.exists():
                raise Stranded(old) from None
            raise Refused("Не получилось заменить PDF-Tools.exe: файл держит антивирус или "
                          "другая программа. Осталась прежняя версия.") from None
        process, up = None, False
        try:
            process = _start(exe, folder / "answer", document)
            up = _came_up(process, folder / "answer", limit)
        except OSError:
            pass  # an antivirus has blocked or removed it
        if up:
            drop_unproven(exe, old)
            return
        if process is not None:
            _stop(process)
        try:
            put_back(exe, old, patience)
        except OSError:
            raise Stranded(old) from None
        raise Refused("Новая версия не запустилась. Возвращена прежняя, документ на месте.")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


class Copies:
    """How many windows of this very .exe are open, in any session of Windows.

    Each holds a named mutex; the system lets go of it whatever happens to the
    program.
    """

    SLOTS = 32

    def __init__(self, exe: Path) -> None:
        import ctypes

        self._kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self._error = ctypes.get_last_error
        for name in ("CreateMutexW", "OpenMutexW"):
            getattr(self._kernel, name).restype = ctypes.c_void_p
        self._kernel.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
        self._kernel.OpenMutexW.argtypes = (ctypes.c_ulong, ctypes.c_int, ctypes.c_wchar_p)
        self._kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
        path = os.path.normcase(os.path.realpath(exe))
        self._name = f"Global\\PDF-Tools-{sha256(path.encode('utf-8', 'replace')).hexdigest()[:16]}-"
        self._mine = self._take()

    def _take(self) -> int | None:
        for slot in range(self.SLOTS):
            handle = self._kernel.CreateMutexW(None, 0, f"{self._name}{slot}")
            if handle and self._error() != 183:  # it did not exist
                return slot
            if handle:
                self._kernel.CloseHandle(handle)
        return None

    def others(self) -> bool:
        for slot in range(self.SLOTS):
            if slot == self._mine:
                continue
            handle = self._kernel.OpenMutexW(0x00100000, 0, f"{self._name}{slot}")
            if handle:
                self._kernel.CloseHandle(handle)
            if handle or self._error() == 5:  # another user's
                return True
        return False
