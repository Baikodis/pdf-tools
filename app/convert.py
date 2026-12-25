"""PDF -> DOCX: the plain text route and the check that the text survived."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

import pymupdf

ProgressFn = Callable[[int, int], None]


def text_page_ratio(pdf_path: str | Path) -> float:
    """Share of pages that carry a real text layer (0.0 for pure scans)."""
    with pymupdf.open(pdf_path) as doc:
        if not doc.page_count:
            return 0.0
        with_text = sum(1 for page in doc if page.get_text("text").strip())
        return with_text / doc.page_count


def pages_without_text(pdf_path: str | Path) -> list[int]:
    """1-based numbers of the pages that hold no text at all."""
    with pymupdf.open(pdf_path) as doc:
        return [i + 1 for i, page in enumerate(doc) if not page.get_text("text").strip()]


def _letters(text: str) -> int:
    """Count letters and digits only - spacing differs between the two formats."""
    return sum(1 for ch in text if ch.isalnum())


def pdf_text_size(pdf_path: str | Path, first_page: int = 0, last_page: int | None = None) -> int:
    with pymupdf.open(pdf_path) as doc:
        end = doc.page_count if last_page is None else min(last_page, doc.page_count)
        return sum(_letters(doc[i].get_text("text")) for i in range(first_page, end))


def docx_text_size(docx_path: str | Path) -> int:
    from docx import Document

    document = Document(str(docx_path))
    total = sum(_letters(p.text) for p in document.paragraphs)
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                total += _letters(cell.text)
    return total


def kept_share(pdf_path: str | Path, docx_path: str | Path,
               first_page: int = 0, last_page: int | None = None) -> float:
    """How much of the PDF's text actually reached the .docx (1.0 = all of it)."""
    source = pdf_text_size(pdf_path, first_page, last_page)
    if source == 0:
        return 1.0
    return min(docx_text_size(docx_path) / source, 1.0)


def _dense(text: str) -> str:
    """Letters and digits only, lower case.

    Whitespace and hyphens differ between the two formats by design - a line
    break inside a word is a hyphen in the PDF and nothing in the .docx - so a
    comparison that keeps them measures the converter's line breaking, not the
    order of the text.
    """
    return re.sub(r"[^0-9a-zA-Zа-яёА-ЯЁ]+", "", text).lower()


def _fragments(text: str, count: int = 12, length: int = 40) -> list[str]:
    """A handful of distinctive pieces of the text, spread over the whole of it."""
    flat = _dense(text)
    if len(flat) < length * 2:
        return [flat] if flat else []
    step = max((len(flat) - length) // max(count - 1, 1), 1)
    seen: list[str] = []
    for start in range(0, len(flat) - length + 1, step):
        piece = flat[start:start + length]
        if piece not in seen:
            seen.append(piece)
        if len(seen) >= count:
            break
    return seen


def order_kept(pdf_path: str | Path, docx_path: str | Path,
               first_page: int = 0, last_page: int | None = None) -> float:
    """Whether the .docx reads in the same order as the PDF (1.0 = it does).

    A converter can carry every letter across and still hand back a document
    whose halves are swapped - the check on text size then reports 100% and the
    reader opens a file that makes no sense.
    """
    from docx import Document

    with pymupdf.open(pdf_path) as doc:
        end = doc.page_count if last_page is None else min(last_page, doc.page_count)
        # sort=True gives the reading order; the plain call returns the order the
        # page happens to be drawn in, where a header can come last.
        source = " ".join(
            doc[i].get_text("text", sort=True) for i in range(first_page, end)
        )

    document = Document(str(docx_path))
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        parts.extend(c.text for row in table.rows for c in row.cells)
    target = _dense(" ".join(parts))

    # A form repeats its wording - the same block of fields for the candidate and
    # for their representative. A piece that occurs twice cannot say anything
    # about order, so only unambiguous anchors are counted.
    found = [
        target.find(piece)
        for piece in _fragments(source)
        if target.count(piece) == 1
    ]
    if len(found) < 2:
        return 1.0
    pairs = [(a, b) for i, a in enumerate(found) for b in found[i + 1:]]
    forward = sum(1 for a, b in pairs if b > a)
    return forward / len(pairs)


def convert_plain_text(
    pdf_path: str | Path,
    out_path: str | Path,
    first_page: int = 0,
    last_page: int | None = None,
    progress: ProgressFn | None = None,
) -> Path:
    """Fallback conversion: the text in reading order, no layout reconstruction.

    This route cannot lose anything: it walks the text blocks and writes them
    out as ordinary paragraphs.
    """
    from docx import Document

    document = Document()
    with pymupdf.open(pdf_path) as doc:
        end = doc.page_count if last_page is None else min(last_page, doc.page_count)
        total = max(end - first_page, 1)
        for offset, index in enumerate(range(first_page, end), start=1):
            page = doc[index]
            blocks = [b for b in page.get_text("blocks") if b[6] == 0 and b[4].strip()]
            blocks.sort(key=lambda b: (round(b[1], 1), round(b[0], 1)))
            for block in blocks:
                for line in block[4].splitlines():
                    if line.strip():
                        document.add_paragraph(line.strip())
            if progress:
                progress(offset, total)
            if index < end - 1:
                document.add_page_break()
    document.save(str(out_path))
    return Path(out_path)
