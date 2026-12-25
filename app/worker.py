"""Heavy work with pictures, away from the window's main loop.

Threads, not processes: a process would have to be sent a hundred megabytes of
pixels and back, while Pillow lets go of the interpreter as it decodes and
resizes. Two rules keep a thread safe next to Tk, which may only be touched from
the thread that owns it:

* a task gets plain data and never a widget; what to do with the window
  afterwards stays in the main thread, under the number of the task;
* Python's cycle collector is taken out of the threads' hands. Left alone it
  runs in whichever thread happens to allocate, and finalising a tkinter object
  there takes the program down without a word. So it is switched off, and the
  main loop does the collecting.

PyMuPDF does not allow several threads at all: everything that writes a document
runs in a process of its own, see jobs.py.

There are three lanes, a thread each. Pictures wait for one another; neither the
clipboard nor what is on screen must wait for a photo that is still being decoded.
"""
from __future__ import annotations

import atexit
import gc
import queue
import shutil
import tempfile
import threading
import tkinter as tk
from typing import Callable

PICTURES, CLIPBOARD, SCREEN = "pictures", "clipboard", "screen"

LISTEN_EVERY = 15  # milliseconds, while there is something to wait for
TIDY_EVERY = 5000
LAST_WORDS = 10  # seconds the program gives a task to end when it closes


class Worker:
    def __init__(self, widget: tk.Misc) -> None:
        self._widget = widget
        self._results: queue.SimpleQueue = queue.SimpleQueue()
        self._lanes = {name: queue.SimpleQueue() for name in (PICTURES, CLIPBOARD, SCREEN)}
        self._waiting: dict[int, tuple[Callable, Callable | None]] = {}
        self._number = 0
        self._listening: str | None = None
        self._folders: list[str] = []
        gc.disable()
        self._tidying: str | None = widget.after(TIDY_EVERY, self._tidy)
        threads = [
            threading.Thread(target=_work, args=(tasks, self._results), daemon=True)
            for tasks in self._lanes.values()
        ]
        for thread in threads:
            thread.start()
        atexit.register(_end, threads, list(self._lanes.values()), self._folders)

    @property
    def busy(self) -> bool:
        return bool(self._waiting)

    def run(self, task: Callable, *args, done: Callable | None = None,
            failed: Callable[[Exception], None] | None = None,
            lane: str = PICTURES) -> None:
        """Do `task(*args)` over there, then `done(result)` here."""
        self._number += 1
        self._waiting[self._number] = done or (lambda _result: None), failed
        self._lanes[lane].put((self._number, task, args))
        if self._listening is None:
            self._listening = self._widget.after(LISTEN_EVERY, self._listen)

    def new_folder(self) -> str:
        """For files on their way to another process; gone with the program."""
        self._folders.append(tempfile.mkdtemp(prefix="pdftools-"))
        return self._folders[-1]

    def _listen(self) -> None:
        self._listening = None
        try:
            number, result, error = self._results.get_nowait()
        except queue.Empty:
            number = None
        found = self._waiting.pop(number, None)
        # Before the result is handed over: that may open a message, and the
        # rest must not wait until somebody reads it.
        if self._waiting:
            self._listening = self._widget.after(LISTEN_EVERY, self._listen)
        if found is None:
            return
        done, failed = found
        if error is None:
            done(result)
        elif failed is not None:
            failed(error)

    def _tidy(self) -> None:
        self._tidying = self._widget.after(TIDY_EVERY, self._tidy)
        gc.collect()

    def stop(self) -> None:
        """Forget everything asked for; the threads end after their current task."""
        self._waiting.clear()
        for pending in (self._listening, self._tidying):
            if pending is not None:
                self._widget.after_cancel(pending)
        self._listening = self._tidying = None
        for tasks in self._lanes.values():
            _dismiss(tasks)


def _dismiss(tasks: queue.SimpleQueue) -> None:
    while not tasks.empty():
        try:
            tasks.get_nowait()
        except queue.Empty:
            break
    tasks.put(None)


def _end(threads: list, lanes: list, folders: list[str]) -> None:
    """The program is over: let the current tasks finish and clean up after them.

    A thread cut off in the middle of Pillow can take the process down with it.
    """
    for tasks in lanes:
        _dismiss(tasks)
    for thread in threads:
        thread.join(LAST_WORDS)
    for folder in folders:
        shutil.rmtree(folder, ignore_errors=True)


def _work(tasks: queue.SimpleQueue, results: queue.SimpleQueue) -> None:
    while (job := tasks.get()) is not None:
        number, task, args = job
        try:
            results.put((number, task(*args), None))
        except Exception as error:  # reported by the window
            results.put((number, None, error.with_traceback(None)))
        del job, task, args  # nothing is kept alive while waiting for the next
