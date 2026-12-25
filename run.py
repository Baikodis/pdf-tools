"""Entry point for the desktop app and the processes it runs for heavy work."""
import sys
import traceback
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


AFTER_UPDATE = "--after-update"  # as in app/install.py
CPP_RUNTIME = "https://aka.ms/vs/17/release/vc_redist.x64.exe"


def _has_cpp_runtime() -> bool:
    """PyMuPDF needs Microsoft's msvcp140.dll. Not every build carries it, and
    not every Windows has it. Offers Microsoft's page if it is nowhere.

    Loaded here it is found again by name. System32 is searched and not the
    folder of the .exe, where a file of that name may be anybody's.
    """
    import ctypes

    unpacked = Path(getattr(sys, "_MEIPASS", sys.prefix), "msvcp140.dll")
    for name, where in ((str(unpacked), 0x1100), ("msvcp140.dll", 0x800)):
        try:
            ctypes.WinDLL(name, winmode=where)
            return True
        except OSError:
            pass
    if sys.argv[1:2] != [AFTER_UPDATE]:
        text = ("Для работы с PDF нужна библиотека Microsoft Visual C++, а на этом "
                "компьютере её нет.\n\nСкачать установщик с сайта Microsoft? После "
                "установки запустите PDF Tools ещё раз.")
        yes_no, warning, yes = 0x4, 0x30, 6
        if ctypes.windll.user32.MessageBoxW(None, text, "PDF Tools", yes_no | warning) == yes:
            import os

            os.startfile(CPP_RUNTIME)
    return False


def _report(error: BaseException) -> None:
    """A crash before the window exists would otherwise be silent under pythonw."""
    text = "".join(traceback.format_exception(error))
    entry = Path(sys.executable) if getattr(sys, "frozen", False) else Path(__file__)
    log = entry.resolve().parent / "ошибка.txt"
    try:
        log.write_text(text, encoding="utf-8")
    except OSError:
        log = None
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        tail = f"\n\nПодробности: {log}" if log else ""
        messagebox.showerror("PDF Tools не запустился", f"{error}{tail}")
        root.destroy()
    except Exception:
        print(text, file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] in (["--conversion-worker"], ["--pdf-writer"]):
        # A windowed Windows executable has no Python stdout or stderr.
        with Path(argv[1]).open("a", encoding="utf-8", errors="replace") as log:
            with redirect_stdout(log), redirect_stderr(log):
                if argv[0] == "--pdf-writer":
                    from app.writer import main as work
                else:
                    from app.cli import main as work

                return work(argv[2:])

    try:
        if sys.platform == "win32" and not _has_cpp_runtime():
            return 1
        from app.main import main as run_app

        run_app(argv)
    except BaseException as error:  # noqa: BLE001 - last line before the OS
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            raise
        if argv[:1] == [AFTER_UPDATE]:
            return 1  # the old version sees that and says so itself
        _report(error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
