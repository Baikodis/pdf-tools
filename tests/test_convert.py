import sys
from pathlib import Path

import pymupdf
import pytest
from docx import Document

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.convert import (  # noqa: E402
    convert_plain_text, docx_text_size, kept_share, pages_without_text, pdf_text_size,
    text_page_ratio,
)
from conftest import write_pdf  # noqa: E402


@pytest.fixture
def text_pdf(tmp_path, cyrillic_font):
    return write_pdf(
        tmp_path / "text.pdf",
        ["Договор оказания услуг", "Вторая страница, отметка"],
        cyrillic_font,
    )


def test_text_ratio_separates_text_from_blank_scan(text_pdf, tmp_path):
    assert text_page_ratio(text_pdf) == 1.0

    scan = tmp_path / "scan.pdf"
    doc = pymupdf.open()
    doc.new_page(width=595, height=842)
    doc.save(scan)
    doc.close()
    assert text_page_ratio(scan) == 0.0


@pytest.fixture
def mixed_pdf(tmp_path, cyrillic_font):
    """Text, blank, text - the shape of a real consent form."""
    return write_pdf(
        tmp_path / "mixed.pdf",
        ["Согласие на обработку персональных данных", None, "Подпись и дата"],
        cyrillic_font,
    )


def test_empty_pages_are_named_not_just_counted(mixed_pdf):
    assert pages_without_text(mixed_pdf) == [2]


def test_text_size_ignores_spacing_differences(text_pdf):
    assert pdf_text_size(text_pdf) > 0
    assert pdf_text_size(text_pdf, first_page=1) < pdf_text_size(text_pdf)


def test_plain_text_conversion_keeps_everything(mixed_pdf, tmp_path):
    out = convert_plain_text(mixed_pdf, tmp_path / "plain.docx")
    body = "\n".join(p.text for p in Document(out).paragraphs)
    assert "Согласие на обработку персональных данных" in body
    assert "Подпись и дата" in body
    assert kept_share(mixed_pdf, out) == pytest.approx(1.0, abs=0.01)


def test_plain_text_keeps_reading_order(tmp_path, cyrillic_font):
    path = tmp_path / "order.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    for y, line in ((300, "второй"), (100, "первый"), (500, "третий")):
        page.insert_text((60, y), line, fontsize=12, fontfile=cyrillic_font, fontname="doc")
    doc.save(path)
    doc.close()

    out = convert_plain_text(path, tmp_path / "order.docx")
    lines = [p.text for p in Document(out).paragraphs if p.text.strip()]
    assert lines == ["первый", "второй", "третий"]


def test_plain_text_honours_the_page_range(mixed_pdf, tmp_path):
    out = convert_plain_text(mixed_pdf, tmp_path / "one.docx", first_page=2, last_page=3)
    body = "\n".join(p.text for p in Document(out).paragraphs)
    assert "Подпись и дата" in body
    assert "Согласие" not in body


def test_kept_share_notices_a_conversion_that_ate_the_text(mixed_pdf, tmp_path):
    empty = tmp_path / "empty.docx"
    Document().save(empty)
    assert kept_share(mixed_pdf, empty) == 0.0

    good = convert_plain_text(mixed_pdf, tmp_path / "good.docx")
    assert kept_share(mixed_pdf, good) > 0.95


def test_kept_share_is_scoped_to_the_converted_range(mixed_pdf, tmp_path):
    out = convert_plain_text(mixed_pdf, tmp_path / "one.docx", first_page=2, last_page=3)
    # Judged against the whole document it looks like a disaster...
    assert kept_share(mixed_pdf, out) < 0.6
    # ...but against the range actually asked for it is complete.
    assert kept_share(mixed_pdf, out, first_page=2, last_page=3) > 0.95


def test_docx_text_size_counts_tables_too(tmp_path):
    path = tmp_path / "table.docx"
    document = Document()
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "abc"
    table.rows[0].cells[1].text = "de"
    document.save(path)
    assert docx_text_size(path) == 5


def test_order_kept_is_one_when_text_follows_the_page(tmp_path, cyrillic_font):
    from app.convert import convert_plain_text, order_kept

    pdf = write_pdf(tmp_path / "o.pdf", ["\n".join(
        f"пункт номер {i} договора об оказании услуг" for i in range(12)
    )], cyrillic_font)
    out = convert_plain_text(pdf, tmp_path / "o.docx")
    assert order_kept(pdf, out) == 1.0


def test_order_kept_notices_shuffled_paragraphs(tmp_path, cyrillic_font):
    """kept_share sees 100% when every word is there but the halves are swapped -
    which is exactly what the reader calls «конвертация не работает»."""
    from docx import Document

    from app.convert import kept_share, order_kept

    lines = [f"пункт номер {i} договора об оказании услуг" for i in range(12)]
    pdf = write_pdf(tmp_path / "s.pdf", ["\n".join(lines)], cyrillic_font)
    document = Document()
    for line in lines[6:] + lines[:6]:
        document.add_paragraph(line)
    out = tmp_path / "s.docx"
    document.save(out)

    assert kept_share(pdf, out) > 0.99, "по объёму текста подмены не видно"
    assert order_kept(pdf, out) < 0.7
