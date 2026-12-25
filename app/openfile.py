"""Opening a finished file in whatever the system uses for it."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def open_file(path: str | Path) -> None:
    """Hand the file to the desktop. Raises OSError if that is not possible."""
    target = Path(path)
    if not target.exists():
        raise OSError(f"Файла больше нет: {target}")
    if sys.platform == "win32":
        os.startfile(str(target))  # noqa: S606 - the whole point of this module
    elif sys.platform == "darwin":
        subprocess.run(["open", str(target)], check=True)
    else:
        subprocess.run(["xdg-open", str(target)], check=True)


def open_page(address: str) -> None:
    """In the browser."""
    if not address.startswith("https://"):
        raise OSError(f"Это не страница в интернете: {address}")
    if sys.platform == "win32":
        os.startfile(address)  # noqa: S606
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", address])


def show_in_folder(path: str | Path) -> None:
    """Open the containing folder with the file selected where possible."""
    target = Path(path)
    folder = target.parent
    if sys.platform == "win32" and target.exists():
        # Not waiting: Explorer may live on for as long as its window is open.
        # The quotes are for names with spaces and commas.
        subprocess.Popen(f'explorer /select,"{target}"')
        return
    open_file(folder)
