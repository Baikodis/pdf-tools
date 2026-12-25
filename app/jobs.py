"""Heavy work on documents as child processes, followed from the UI.

Output goes to a file rather than a pipe: the window can then poll it from the
main loop with `after()`, so no reader thread is needed and Tk is only ever
touched from the thread that owns it.
"""
from __future__ import annotations

import secrets
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from . import writer

# Keeps a console window from flashing up on Windows.
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass
class Update:
    done: int = 0
    total: int = 0
    finished: bool = False
    ok: bool = False
    kept: float | None = None
    order: float | None = None
    error: str = ""


def interpreter() -> str:
    """The python to run the child with - pythonw has no console, use python."""
    executable = Path(sys.executable)
    if executable.name.lower() == "pythonw.exe":
        console = executable.with_name("python.exe")
        if console.exists():
            return str(console)
    return str(executable)


class _Job:
    """One process of ours, running elsewhere until `out` is written."""

    def __init__(self, out: str | Path, switch: str, module: str, args: list[str]) -> None:
        self.out = str(out)
        self._read = 0
        self._kept: float | None = None
        self._order: float | None = None
        self._tail: list[str] = []
        with tempfile.NamedTemporaryFile(prefix="pdftools-", suffix=".log", delete=False) as log:
            self._log = Path(log.name)
        try:
            with self._log.open("w", encoding="utf-8") as log:
                if getattr(sys, "frozen", False):
                    command = [sys.executable, switch, str(self._log)]
                else:
                    command = [interpreter(), "-m", module]
                self.process = subprocess.Popen(
                    [*command, *args],
                    cwd=str(Path(__file__).resolve().parent.parent),
                    stdout=log, stderr=subprocess.STDOUT,
                    creationflags=_NO_WINDOW,
                )
        except OSError:
            self._close()
            raise

    def poll(self) -> Update:
        """Read whatever the child has said so far. Safe to call repeatedly."""
        update = Update(kept=self._kept, order=self._order)
        code = self.process.poll()  # first, or its last words could be missed
        for line in self._new_lines():
            if line.startswith("PROGRESS "):
                _, done, total = line.split()
                update.done, update.total = int(done), int(total)
            elif line.startswith("KEPT "):
                self._kept = update.kept = float(line.split()[1])
            elif line.startswith("ORDER "):
                self._order = update.order = float(line.split()[1])
            elif line != "DONE":
                self._tail.append(line)
                del self._tail[:-40]

        if code is None:
            return update

        self._close()
        update.finished = True
        update.ok = code == 0 and Path(self.out).exists()
        if not update.ok:
            update.error = self._explain(code)
        return update

    def stop(self) -> None:
        if self.process.poll() is None:
            self.process.kill()
            try:  # reap it, otherwise the child lingers as a zombie
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        self._close()

    def _new_lines(self) -> list[str]:
        try:
            with self._log.open("r", encoding="utf-8", errors="replace") as handle:
                handle.seek(self._read)
                chunk = handle.read()
                self._read = handle.tell()
        except OSError:
            return []
        return [line.strip() for line in chunk.splitlines() if line.strip()]

    def _explain(self, code: int) -> str:
        if self._tail:
            return self._tail[-1]  # of a traceback: what has happened
        if code < 0:
            return f"Конвертер аварийно завершился (сигнал {-code}). Файл, похоже, ему не по зубам."
        return f"Конвертер завершился с кодом {code}, причина не записана."

    def _close(self) -> None:
        try:
            self._log.unlink()
        except OSError:
            pass


class ConversionJob(_Job):
    """PDF to Word. With `task`, a copy of the PDF is written first: see writer.py."""

    def __init__(self, pdf: str | Path, out: str | Path, mode: str,
                 first: int = 0, last: int | None = None,
                 pictures: str | Path | None = None,
                 task: str | Path | None = None) -> None:
        args = [
            "--pdf", str(pdf), "--out", str(out), "--mode", mode,
            "--first", str(first), "--last", str(-1 if last is None else last),
        ]
        if pictures:
            args += ["--pictures", str(pictures)]
        if task:
            super().__init__(out, "--pdf-writer", "app.writer", [str(task), *args])
        else:
            super().__init__(out, "--conversion-worker", "app.cli", args)


class SaveJob(_Job):
    """Writing the edited PDF. It grows in a file of its own beside `out`, which
    is therefore either the old one or complete."""

    def __init__(self, folder: str | Path, source: str | Path, out: str | Path,
                 turns: Mapping[int, int], pictures: str | Path | None) -> None:
        self._part = Path(f"{out}.{secrets.token_hex(4)}.part")
        task = writer.store(folder, source, self._part, out, turns, pictures)
        super().__init__(out, "--pdf-writer", "app.writer", [str(task)])

    def _explain(self, code: int) -> str:
        return self._tail[-1] if self._tail else f"Запись PDF прервалась (код {code})."

    def _close(self) -> None:
        super()._close()
        try:  # left behind if the process was stopped or has crashed
            self._part.unlink(missing_ok=True)
        except OSError:
            pass
