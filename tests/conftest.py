"""Shared helpers. Documents here are in Russian on purpose: the base-14 PDF
fonts silently replace Cyrillic with dots, so tests written in Latin would pass
on text that a real document would have lost."""
import os
import sys
import tempfile
from pathlib import Path

import pymupdf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# The settings of whoever runs the tests are neither read nor touched.
os.environ["APPDATA"] = os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="pdftools-test-")

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "C:/Windows/Fonts/arial.ttf",
]


def find_cyrillic_font() -> str | None:
    return next((f for f in FONT_CANDIDATES if Path(f).exists()), None)


@pytest.fixture(scope="session")
def cyrillic_font() -> str:
    font = find_cyrillic_font()
    if not font:
        pytest.skip("в системе нет шрифта с кириллицей")
    return font


def write_pdf(path, pages: list[str | None], font: str | None = None) -> Path:
    """Build a PDF where each entry is a page's text (None = deliberately blank)."""
    font = font or find_cyrillic_font()
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page(width=595, height=842)
        if not text:
            continue
        y = 80
        for line in text.splitlines():
            if font:
                page.insert_text((60, y), line, fontsize=12, fontfile=font, fontname="doc")
            else:
                page.insert_text((60, y), line, fontsize=12)
            y += 24
    doc.save(path)
    doc.close()
    return Path(path)
