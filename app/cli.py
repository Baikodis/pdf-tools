"""Command line face of the converter, run as a separate process.

Conversion used to happen in a worker thread. That kills the program: the
garbage collector fires inside the worker, calls a tkinter object's __del__,
and that touches Tcl from the wrong thread - segfault, and under pythonw the
window vanishes without a word. A child process cannot do that, and if the PDF
crashes the converter outright the window survives and reports it.

Protocol on stdout, one item per line:
    PROGRESS <done> <total>
    KEPT <share as float>
    ORDER <share as float>
    DONE
Anything else is diagnostics. Exit code 0 means the file was written.
"""
from __future__ import annotations

import argparse
import sys
import tempfile
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

MODES = ("rich", "text")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PDF -> DOCX")
    parser.add_argument("--pdf", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--mode", choices=MODES, default="rich")
    parser.add_argument("--first", type=int, default=0)
    parser.add_argument("--last", type=int, default=-1)
    parser.add_argument("--pictures", help="listing made by app.overlay")
    args = parser.parse_args(argv)

    last = None if args.last < 0 else args.last

    def report(done: int, total: int) -> None:
        print(f"PROGRESS {done} {total}", flush=True)

    try:
        # ignore_cleanup_errors: on Windows a file still held open by a library
        # must not turn a finished conversion into a failed one.
        with tempfile.TemporaryDirectory(
            prefix="pdftools-", ignore_cleanup_errors=True
        ) as folder:
            _convert(args, last, Path(folder), report)
        print("DONE", flush=True)
        return 0
    except BaseException:
        traceback.print_exc()
        return 1


def _convert(args, last: int | None, folder: Path, report) -> None:
    from app.convert import kept_share, order_kept
    from app.pdfops import make_upright, page_size

    if args.mode == "text":
        from app.convert import convert_plain_text as run
    else:
        from app.richtext import convert_rich_text as run

    source = args.pdf
    upright = folder / "upright.pdf"
    turned = make_upright(source, upright)
    extra = {}
    if args.pictures and args.mode == "rich":
        from app.overlay import load, turned_with_page

        extra["pictures"] = [
            turned_with_page(p, *page_size(source, p.page), turned.get(p.page, 0))
            for p in load(args.pictures)
        ]
    if turned:
        source = upright

    run(source, args.out, args.first, last, progress=report, **extra)
    print(f"KEPT {kept_share(source, args.out, args.first, last):.4f}", flush=True)
    print(f"ORDER {order_kept(source, args.out, args.first, last):.4f}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
