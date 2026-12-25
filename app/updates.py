"""Telling about a new version and putting it in: the strip under the toolbar and
the window «О программе».

Nothing is downloaded or replaced without a button being pressed. The network and
the files are handled in threads of their own, see net.py, release.py, install.py;
what they find is picked up here, by the main loop.
"""
from __future__ import annotations

import queue
import threading
import time
import tkinter as tk
from contextlib import suppress
from pathlib import Path
from tkinter import font as tkfont
from tkinter import ttk

from . import install, openfile, release
from .dialogs import Dialog, _Message, front_dialog, show_over, tell
from .net import Cancelled
from .pdfops import page_size
from .reasons import plain, sentence
from .theme import theme_for
from .version import HOME, UPDATE_KEYS, VERSION

DAY = 24 * 60 * 60
FIRST_LOOK = 3000  # milliseconds: the window comes first
LOOK_AGAIN = 60 * 60 * 1000  # whether a day has passed
LISTEN_EVERY = 100
TRY_AGAIN = 5_000
TIDY_AFTER = (5_000, 60_000)  # the old program may still be on its way out

NO_KEY = ("В этой сборке обновления выключены: в ней нет ключа, которым проверяется "
          "подпись новых версий.")
NOT_HERE = "Обновление работает только в готовом PDF-Tools.exe."


def megabytes(size: int) -> str:
    return f"{max(round(size / 1e6), 1)}"


def cut(text: str, width: int, measure) -> str:
    if measure(text) <= width:
        return text
    while text and measure(f"{text}…") > width:
        text = text[:-1]
    return f"{text.rstrip()}…"


class Updates:
    """`view` is the main window's contents; `exe` is the file to be replaced."""

    def __init__(self, view, settings, exe: Path | None = None, copies=None) -> None:
        self.view, self.settings, self.exe, self.copies = view, settings, exe, copies
        self.offer: release.Offer | None = None
        self.busy = ""  # "looking", "loading" or "installing"
        self._file: Path | None = None  # downloaded and checked
        self._got = 0
        self._asked = 0  # answers to all the earlier questions are too late
        self._stop = threading.Event()
        self._results: queue.SimpleQueue = queue.SimpleQueue()
        self._waiting: dict[int, tuple] = {}
        self._number = 0
        self._timers: dict[str, str] = {}
        self.just_updated = False  # started by the previous version, not by a person
        self._drawn = False
        self._nameless = False  # this very program is still under its other name
        self._words = ""
        self._build_bar()

    # ---- when to look ------------------------------------------------

    @property
    def obstacle(self) -> str:
        """Why this program cannot be updated at all, or nothing."""
        if not UPDATE_KEYS:
            return NO_KEY
        return "" if self.exe is not None else NOT_HERE

    @property
    def automatic(self) -> bool:
        return self.settings.get("check", bool, True)

    @automatic.setter
    def automatic(self, on: bool) -> None:
        self.settings.put(check=on)

    @property
    def downloaded(self) -> bool:
        return self._file is not None

    def start(self) -> None:
        if self.exe is not None:
            for delay in TIDY_AFTER:
                self._later(f"tidy{delay}", delay, lambda: install.tidy(self.exe))
        self._later("look", FIRST_LOOK, self._look_if_time)

    def document_drawn(self) -> None:
        """This version works, and not only right after the update: the previous
        programs are not needed any more."""
        if self._drawn or self.just_updated or self.exe is None:
            return
        self._drawn = True
        for delay in TIDY_AFTER:
            self._later(f"old{delay}", delay, lambda name=f"old{delay}": self._drop_old(name))

    def _drop_old(self, timer: str) -> None:
        """Not while an update goes on: one of the old programs may be this one."""
        if self.busy == "installing" or self._nameless:
            self._later(timer, TRY_AGAIN, lambda: self._drop_old(timer))
        else:
            install.drop_old(self.exe)

    def _look_if_time(self) -> None:
        self._later("look", LOOK_AGAIN, self._look_if_time)
        if self.obstacle or not self.automatic or self.busy or self.offer:
            return
        ago = time.time() - self.settings.get("checked", float, 0.0)
        if not 0 <= ago < DAY:
            self.look()
        elif known := self.settings.get("offer", str, ""):
            self._run(release.understand, known, done=self._found, failed=self._forget)

    def _forget(self, _error=None) -> None:
        self.settings.put(offer=None)

    def look(self, done=None, failed=None) -> None:
        """Ask GitHub now. By itself, without `failed`, it keeps silent about trouble."""
        self._asked += 1
        number = self._asked

        def late() -> bool:
            if number != self._asked or self.busy != "looking":
                return True
            self.busy = ""
            return False

        def found(offer: release.Offer) -> None:
            if late():
                return
            fresh = self._found(offer)
            if done is not None:
                done(offer if fresh else None)

        def trouble(error: Exception) -> None:
            if not late() and failed is not None:
                failed(error)

        self.busy = "looking"
        # Before asking: a check that has failed is a check too.
        self.settings.put(checked=time.time())
        self._run(release.latest, done=found, failed=trouble)

    def _found(self, offer: release.Offer) -> bool:
        if not release.newer(offer):
            self._forget()
            return False
        self.settings.put(offer=offer.text)
        self.offer = offer
        self._show_offer()
        return True

    # ---- the strip ---------------------------------------------------

    def _build_bar(self) -> None:
        px = theme_for(self.view).px
        self.bar = ttk.Frame(self.view, style="Notice.TFrame", padding=(px(16), px(4)))
        self.text = ttk.Label(self.bar, style="Notice.TLabel", width=1)
        self.text.bind("<Configure>", lambda _e: self._fit())
        self.buttons: list[ttk.Button] = []

    def _show(self, words: str, *buttons) -> None:
        for button in self.buttons:
            button.destroy()
        self.text.pack_forget()
        self.buttons = [
            ttk.Button(self.bar, text=text, style="Notice.TButton", command=command,
                       takefocus=False)
            for text, command in buttons
        ]
        for button in reversed(self.buttons):
            button.pack(side="right")
        self.text.pack(side="left", fill="x", expand=True)
        self._say(words)
        if not self.bar.winfo_manager():
            self.bar.pack(side="top", fill="x", after=self.view.top_line)

    def _say(self, words: str) -> None:
        self._words = words
        self._fit()

    def _fit(self) -> None:
        font = tkfont.nametofont("TkDefaultFont", root=self.bar)
        text = cut(self._words, max(self.text.winfo_width(), 1), font.measure)
        if text != self.text.cget("text"):
            self.text.configure(text=text)

    def hide(self) -> None:
        self.bar.pack_forget()

    def _show_offer(self) -> None:
        notes = self.offer.notes
        words = f"Вышла версия {self.offer.version}"
        self._show(f"{words}: {notes[0]}" if notes else words,
                   ("Что нового", self.show_news), ("Обновить", self.load),
                   ("Позже", self.postpone))

    def show_news(self) -> None:
        news = "\n".join(f"– {note}" for note in self.offer.notes) or "Список изменений пуст."
        tell(self.view, f"Версия {self.offer.version}",
             f"{news}\n\nУ вас {VERSION}. Скачать нужно {megabytes(self.offer.size)} МБ.")

    def postpone(self) -> None:
        """Until the next check, a day later at the earliest."""
        self._drop_file()
        self._forget()
        self.offer = None
        self.hide()

    # ---- downloading -------------------------------------------------

    def load(self) -> None:
        offer, exe = self.offer, self.exe
        try:
            install.check_room(exe, offer.size)
        except (install.Refused, OSError) as error:
            self._refuse(error)
            return
        self.busy, self._got = "loading", 0
        self._stop = stop = threading.Event()
        target = install.fresh_name(exe)

        def progress(got: int) -> None:
            self._got = got

        def finished(_nothing) -> None:
            if stop.is_set():  # the last bytes were quicker than the button
                with suppress(OSError):
                    target.unlink(missing_ok=True)
                return
            self.busy, self._file = "", target
            self._show_ready()

        def failed(error: Exception) -> None:
            if isinstance(error, Cancelled) or stop.is_set():
                return
            self.busy = ""
            self._show_offer()
            tell(self.view, "Обновление не скачалось", sentence(error), "error")

        self._show("", ("Отмена", self.cancel))
        self._show_progress()
        self._run(release.download, offer, target, progress, stop.is_set,
                  done=finished, failed=failed)

    def _show_progress(self) -> None:
        if self.busy != "loading":
            return
        self._say(f"Скачиваю версию {self.offer.version}: "
                  f"{round(self._got / 1e6)} из {megabytes(self.offer.size)} МБ")
        self._later("progress", 200, self._show_progress)

    def cancel(self) -> None:
        self._stop.set()
        self.busy = ""
        self._show_offer()

    def _show_ready(self) -> None:
        self._show(f"Версия {self.offer.version} скачана и проверена. "
                   "Чтобы поставить её, программа перезапустится",
                   ("Перезапустить", self.ask_to_install), ("Позже", self.postpone))

    def _drop_file(self) -> None:
        if self._file is not None:
            with suppress(OSError):
                self._file.unlink(missing_ok=True)
            self._file = None

    # ---- installing --------------------------------------------------

    def ask_to_install(self) -> None:
        """What is not saved is asked about first, as when closing the window."""
        if self.busy:
            return
        if self._alone():
            self.view.part_with_document(self._install)

    def _alone(self) -> bool:
        if self.copies is None or not self.copies.others():
            return True
        tell(self.view, "Открыто ещё одно окно",
             "Закройте другие окна PDF Tools и нажмите «Перезапустить» ещё раз.")
        return False

    def _install(self) -> bool:
        offer, file = self.offer, self._file
        if self.busy or file is None or not self._alone():  # opened while saving
            return False
        document = self.view.document_to_reopen()
        if document and Path(document).is_file():
            try:
                page_size(document, 0)
            except Exception:
                self._refuse(install.Refused(
                    f"Файл «{Path(document).name}» на диске больше не читается, и новая версия "
                    "не сможет открыть его снова. Откройте другой документ и повторите."))
                return False
        self.busy = "installing"
        waiting = _Wait(self.view, f"Ставлю версию {offer.version}…",
                        "Программа перезапустится сама. Это занимает до минуты.")

        def task() -> None:
            if not file.exists() or not release.intact(offer, file):
                raise install.Refused("Скачанный файл пропал или изменился. "
                                      "Возможно, его убрал антивирус. Программа прежняя.")
            install.replace_and_start(self.exe, file, VERSION, document)

        def done(_nothing) -> None:
            self.view.winfo_toplevel().destroy()

        def failed(error: Exception) -> None:
            self.busy = ""
            waiting.finish()
            self._drop_file()
            self._show_offer()
            if isinstance(error, install.Stranded):
                self._give_name_back(error.old)
            self._refuse(error)

        self._run(task, done=done, failed=failed)
        return True

    def _give_name_back(self, old: Path) -> None:
        """Until it works: without PDF-Tools.exe this window cannot save."""
        self._nameless = True

        def done(_nothing=None) -> None:
            self._nameless = False

        def again(_error) -> None:
            if old.exists():
                self._later("name", TRY_AGAIN, lambda: self._give_name_back(old))
            else:
                done()

        self._run(install.put_back, self.exe, old, 0, done=done, failed=again)

    def _refuse(self, error: Exception) -> None:
        parent = front_dialog(self.view) or self.view
        message = _Message(parent, "Обновление не поставлено", sentence(error), icon="error")
        message.offer("Понятно", None, primary=True)
        message.offer("Скачать вручную", "page")
        if message.ask(parent) == "page":
            self.open_page(self.offer.page if self.offer else HOME)

    def open_page(self, address: str = HOME) -> None:
        try:
            openfile.open_page(address)
        except Exception as error:
            tell(self.view, "Не открылась страница", f"{address}: {plain(error)}", "error")

    # ---- after a restart ---------------------------------------------

    def welcome_back(self) -> None:
        self._forget()
        self._show(f"Программа обновлена до версии {VERSION}", ("Понятно", self.hide))

    # ---- threads -----------------------------------------------------

    def _run(self, task, *args, done, failed) -> None:
        self._number += 1
        number, results = self._number, self._results

        def work() -> None:
            try:
                results.put((number, task(*args), None))
            except Exception as error:  # reported by the window
                results.put((number, None, error.with_traceback(None)))

        self._waiting[number] = done, failed
        # Not waited for when the program closes: a network may be silent for long.
        threading.Thread(target=work, daemon=True).start()
        self._later("listen", LISTEN_EVERY, self._listen)

    def _listen(self) -> None:
        try:
            number, result, error = self._results.get_nowait()
        except queue.Empty:
            number = None
        found = self._waiting.pop(number, None)
        if self._waiting:
            self._later("listen", LISTEN_EVERY, self._listen)
        if found is not None:
            done, failed = found
            failed(error) if error is not None else done(result)

    def _later(self, name: str, delay: int, action) -> None:
        """One timer of each name."""
        if name in self._timers:
            self.view.after_cancel(self._timers[name])

        def run() -> None:
            self._timers.pop(name, None)
            action()

        self._timers[name] = self.view.after(delay, run)

    def stop(self) -> None:
        self._stop.set()
        self._waiting.clear()
        for timer in self._timers.values():
            self.view.after_cancel(timer)
        self._timers.clear()
        if self.busy != "installing":
            self._drop_file()


class _Wait(Dialog):
    """Holds the input while files are being replaced; closes when that is over."""

    def __init__(self, view: tk.Misc, heading: str, text: str) -> None:
        super().__init__(view, "PDF Tools")
        self.without_buttons()
        width = theme_for(self).px(392)
        ttk.Label(self.body, text=heading, style="Heading.TLabel", wraplength=width
                  ).pack(anchor="w")
        ttk.Label(self.body, text=text, wraplength=width
                  ).pack(anchor="w", pady=(theme_for(self).px(8), 0))
        show_over(self, view.winfo_toplevel())

    def finish(self) -> None:
        self.destroy()

    def accept(self) -> None:
        pass

    def cancel(self) -> None:
        pass


class AboutDialog(Dialog):
    """The version, the licence and everything about updates that can be chosen."""

    def __init__(self, view: tk.Misc, updates: Updates) -> None:
        super().__init__(view, "О программе")
        self.updates = updates
        px = theme_for(self).px
        width = px(420)
        self.body.columnconfigure(0, minsize=width)
        ttk.Label(self.body, text=f"PDF Tools {VERSION}", style="Heading.TLabel"
                  ).grid(row=0, sticky="w")
        ttk.Label(self.body, wraplength=width, justify="left", text=(
            "Свободная программа по лицензии GNU AGPL 3.0, без гарантий. "
            "Документы остаются на этом компьютере.")).grid(row=1, sticky="w", pady=(px(8), 0))
        self.automatic = tk.BooleanVar(self, value=updates.automatic)
        self.check = ttk.Checkbutton(
            self.body, text="Проверять обновления раз в сутки", variable=self.automatic,
            command=self._switch)
        self.check.grid(row=2, sticky="w", pady=(px(16), 0))
        self.note = ttk.Label(self.body, style="Small.TLabel", wraplength=width, justify="left",
                              text="Программа только спрашивает у GitHub номер последней версии.")
        self.note.grid(row=3, sticky="w", pady=(px(6), 0))
        self.add_button("GitHub", updates.open_page, aside=True)
        self.add_button("Лицензии", self.show_licences, aside=True)
        self.look_button = self.add_button("Проверить обновления", self.look, primary=True)
        self.add_button("Закрыть", self.cancel)
        show_over(self, view.winfo_toplevel())

    def _switch(self) -> None:
        self.updates.automatic = self.automatic.get()
        if not self.updates.settings.saved:
            self._say("Настройка не записалась на диск и действует, пока открыто это окно.")

    def show_licences(self) -> None:
        """Ours and those of the libraries, two files within the .exe."""
        root = Path(__file__).resolve().parents[1]
        for name in ("THIRD-PARTY-NOTICES.txt", "LICENSE.txt"):
            try:
                openfile.open_file(root / name)
            except Exception as error:
                tell(self, "Не открылась лицензия", f"{name}: {plain(error)}", "error")
                return

    def accept(self) -> None:
        self.look()

    def look(self) -> None:
        updates = self.updates
        if updates.obstacle:
            self._say(updates.obstacle)
        elif updates.busy in ("loading", "installing") or updates.downloaded:
            self.destroy()  # the strip tells how far it is
        else:
            self._say("Проверяю…")
            self.look_button.configure(state="disabled")
            updates.look(self._found, self._failed)

    def _found(self, offer) -> None:
        if not self.winfo_exists():
            return
        if offer is not None:
            self.destroy()  # the strip under it says the rest
        else:
            self._answer(f"У вас последняя версия, {VERSION}.")

    def _failed(self, error: Exception) -> None:
        if self.winfo_exists():
            self._answer(f"Не проверилось: {plain(error)}")

    def _answer(self, text: str) -> None:
        self.look_button.configure(state="normal")
        self._say(text)

    def _say(self, text: str) -> None:
        self.note.configure(text=text)
