"""Writing the edited PDF, run as a separate process: see jobs.py.

    python -m app.writer task.json
    python -m app.writer task.json <arguments of app.cli>

The second form writes the copy Word is made from and goes on to convert it, so
that an export costs one process and not two. The task is written by `store`.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Mapping

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def store(folder: str | Path, source: str | Path, part: str | Path, out: str | Path,
          turns: Mapping[int, int], pictures: str | Path | None) -> Path:
    """`part` is where the document grows before it takes the place of `out`."""
    task = Path(folder) / "task.json"
    task.write_text(json.dumps({
        "source": str(source), "part": str(part), "out": str(out),
        "turns": list(turns.items()), "pictures": pictures and str(pictures),
    }), encoding="utf-8")
    return task


def write(task: str | Path) -> None:
    from app.overlay import load
    from app.pdfops import apply_placements

    job = json.loads(Path(task).read_text(encoding="utf-8"))
    pictures = load(job["pictures"]) if job["pictures"] else []
    try:
        apply_placements(job["source"], job["part"], pictures, dict(job["turns"]))
        os.replace(job["part"], job["out"])
    except BaseException:
        Path(job["part"]).unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None) -> int:
    task, *rest = sys.argv[1:] if argv is None else argv
    try:
        write(task)
    except Exception as error:
        print(error, flush=True)
        return 1
    if rest:
        from app.cli import main as convert

        return convert(rest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
