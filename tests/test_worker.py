"""Work in other threads, results in this one."""
import gc
import sys
import threading
import tkinter as tk
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    root = tk.Tk()
    root.withdraw()
except tk.TclError:  # pragma: no cover - only when no display is available
    pytest.skip("нет дисплея для Tk", allow_module_level=True)

from app.worker import CLIPBOARD, Worker  # noqa: E402
from waiting import wait  # noqa: E402


@pytest.fixture
def worker():
    built = Worker(root)
    yield built
    built.stop()


def test_the_task_runs_there_and_the_result_arrives_here(worker):
    seen = []
    worker.run(threading.get_ident,
               done=lambda there: seen.append((there, threading.get_ident())))
    assert worker.busy
    wait(root, lambda: not worker.busy)
    there, here = seen[0]
    assert here == threading.get_ident() != there


def test_order_is_kept_and_errors_do_not_stop_the_rest(worker):
    seen = []
    worker.run(lambda: 1, done=seen.append)
    worker.run(lambda: 1 / 0, done=seen.append, failed=lambda e: seen.append(type(e)))
    worker.run(lambda: 1 / 0)
    worker.run(lambda: 2, done=seen.append)
    wait(root, lambda: not worker.busy)
    assert seen == [1, ZeroDivisionError, 2]


def test_the_clipboard_does_not_wait_for_pictures(worker):
    hold, seen = threading.Event(), []
    worker.run(hold.wait, 30)
    worker.run(lambda: "here", done=seen.append, lane=CLIPBOARD)
    wait(root, lambda: seen)
    assert worker.busy
    hold.set()


def test_nothing_arrives_after_the_end(worker):
    hold = threading.Event()
    worker.run(hold.wait, 30, done=lambda _r: pytest.fail("окна уже нет"))
    worker.run(lambda: pytest.fail("до этого дойти не должно"))
    worker.stop()
    hold.set()
    root.after(100, root.quit)
    root.mainloop()
    assert not worker.busy


def test_a_message_opened_by_one_result_does_not_hold_the_next(worker):
    """A message box turns the main loop inside the handler."""
    seen = []
    worker.run(lambda: 1, done=lambda _r: wait(root, lambda: seen, 5))
    worker.run(lambda: 2, done=seen.append)
    wait(root, lambda: not worker.busy)
    assert seen == [2]


def test_the_threads_never_collect_garbage(worker):
    """They would finalise Tk objects, which kills the program without a word."""
    collected = []
    note = lambda phase, info: collected.append(threading.current_thread())  # noqa: E731
    gc.callbacks.append(note)
    try:
        worker.run(lambda: [[n] for n in range(200_000)] and None)
        wait(root, lambda: not worker.busy)
        gc.collect()
    finally:
        gc.callbacks.remove(note)
    assert set(collected) <= {threading.main_thread()}
