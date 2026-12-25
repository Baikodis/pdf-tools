"""Pictures are read and documents written away from the window. These helpers
turn the main loop the way mainloop() does until that is over."""
import time

import pytest


def wait(widget, over, seconds=60, what="дождаться не удалось"):
    deadline = time.monotonic() + seconds
    while True:
        widget.update()
        if over():
            return
        if time.monotonic() > deadline:
            pytest.fail(what)
        time.sleep(0.002)


def settle(editor):
    """Until every picture is read, cleared and properly drawn."""
    wait(editor, lambda: not editor.busy)
    editor.update()


def save(editor, out):
    """Write the document and return the path."""
    over = []
    editor.save_as(out, lambda: over.append(None), over.append)
    wait(editor, lambda: over)
    if over[0] is not None:
        raise over[0]
    return out


def corner_alpha(item):
    """0 if the corner of the picture lets the page through, 255 if it does not."""
    look = item.look()
    return look.getpixel((2, 2))[3]
