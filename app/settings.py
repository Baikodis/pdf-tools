"""The few things remembered between runs. Losing them is no trouble.

Several windows share the file, so it is read anew every time and only what has
changed is changed.
"""
from __future__ import annotations

import json
import os
import sys
from contextlib import suppress
from pathlib import Path


def default_path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home())
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "PDF-Tools" / "settings.json"


class Settings:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path or default_path()
        self._known: dict = {}  # as read last
        self._unsaved: dict = {}

    def _read(self) -> dict:
        try:
            read = json.loads(self._path.read_text("utf-8"))
            self._known = read if isinstance(read, dict) else {}
        except (FileNotFoundError, NotADirectoryError, ValueError, RecursionError):
            self._known = {}
        except OSError:
            pass  # held by somebody: it is what it was
        return {**self._known, **self._unsaved}

    @property
    def saved(self) -> bool:
        return not self._unsaved

    def get(self, name: str, kind: type, default):
        value = self._read().get(name)
        return value if type(value) is kind else default

    def put(self, **values) -> bool:
        """None forgets a value. False: remembered only until the program closes."""
        self._unsaved.update(values)
        everything = {name: v for name, v in self._read().items() if v is not None}
        fresh = self._path.with_name(f"{self._path.name}.{os.getpid()}")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with fresh.open("w", encoding="ascii") as file:
                json.dump(everything, file)
                file.flush()
                os.fsync(file.fileno())
            os.replace(fresh, self._path)
        except OSError:
            with suppress(OSError):
                fresh.unlink(missing_ok=True)
            return False
        self._known, self._unsaved = everything, {}
        return True
