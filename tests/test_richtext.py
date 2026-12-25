"""The «text with formatting» route: a readable document, not a scaffold of tables."""
import sys
from pathlib import Path

import pymupdf
import pytest
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.convert import kept_share  # noqa: E402
from app.richtext import convert_rich_text  # noqa: E402


def build(path, font, entries, width=595, height=842):
    """entries: (x, y, text, size, bold) laid out on one page."""
    doc = pymupdf.open()
    page = doc.new_page(width=width, height=height)
    for x, y, text, size, bold in entries:
        page.insert_text(
            (x, y), text, fontsize=size, fontfile=font,
            fontname="b" if bold else "r", render_mode=0,
        )
    doc.save(path)
    doc.close()
    return Path(path)


@pytest.fixture
def bold_font():
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    found = next((c for c in candidates if Path(c).exists()), None)
    if not found:
        pytest.skip("нет жирного шрифта")
    return found


def paragraphs(path):
    return [p for p in Document(path).paragraphs if p.text.strip()]


def test_reading_order_and_no_scaffolding(tmp_path, cyrillic_font):
    pdf = build(tmp_path / "a.pdf", cyrillic_font, [
        (60, 300, "второй абзац", 11, False),
        (60, 120, "первый абзац", 11, False),
        (60, 500, "третий абзац", 11, False),
    ])
    out = convert_rich_text(pdf, tmp_path / "a.docx")
    document = Document(out)
    assert [p.text for p in paragraphs(out)] == [
        "первый абзац", "второй абзац", "третий абзац"
    ]
    assert not document.tables, "таблиц-распорок быть не должно"
    assert "framePr" not in document.element.xml, "плавающих рамок быть не должно"


def test_nothing_is_lost(tmp_path, cyrillic_font):
    pdf = build(tmp_path / "b.pdf", cyrillic_font, [
        (60, 100 + i * 24, f"строка договора номер {i}", 11, False) for i in range(20)
    ])
    out = convert_rich_text(pdf, tmp_path / "b.docx")
    assert kept_share(pdf, out) > 0.99


def test_heading_size_is_carried_over(tmp_path, cyrillic_font):
    pdf = build(tmp_path / "c.pdf", cyrillic_font, [
        (60, 100, "СОГЛАСИЕ", 18, False),
        *[(60, 160 + i * 22, f"обычная строка {i}", 11, False) for i in range(8)],
    ])
    out = convert_rich_text(pdf, tmp_path / "c.docx")
    head, body = paragraphs(out)[0], paragraphs(out)[1]
    assert head.text == "СОГЛАСИЕ"
    assert head.runs[0].font.size.pt > body.runs[0].font.size.pt
    assert head.runs[0].bold, "заголовок крупнее основного текста — выделяем жирным"
    assert not body.runs[0].bold


def test_bold_text_stays_bold(tmp_path, cyrillic_font, bold_font):
    path = tmp_path / "d.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((60, 100), "обычный текст", fontsize=11, fontfile=cyrillic_font, fontname="r")
    page.insert_text((60, 200), "важное условие", fontsize=11, fontfile=bold_font, fontname="bd")
    doc.save(path)
    doc.close()

    out = convert_rich_text(path, tmp_path / "d.docx")
    found = {p.text: p.runs[0].bold for p in paragraphs(out)}
    assert found["важное условие"] is True
    assert not found["обычный текст"]


def _centre_x(font, text, size, page_width=595):
    width = pymupdf.Font(fontfile=font).text_length(text, fontsize=size)
    return (page_width - width) / 2


def test_centred_title_is_centred(tmp_path, cyrillic_font):
    title_x = _centre_x(cyrillic_font, "СОГЛАСИЕ", 12)
    pdf = build(tmp_path / "e.pdf", cyrillic_font, [
        (title_x, 100, "СОГЛАСИЕ", 12, False),
        (60, 200, "строка основного текста, растянутая почти во всю ширину листа "
                  "документа, как в настоящем бланке", 11, False),
    ])
    out = convert_rich_text(pdf, tmp_path / "e.docx")
    title, body = paragraphs(out)[0], paragraphs(out)[1]
    assert title.alignment == WD_ALIGN_PARAGRAPH.CENTER
    assert body.alignment != WD_ALIGN_PARAGRAPH.CENTER


def test_roughly_centred_heading_still_counts(tmp_path, cyrillic_font):
    """Titles are often centred by hand, so the margins do not match exactly."""
    title_x = _centre_x(cyrillic_font, "СОГЛАСИЕ", 12) - 12
    pdf = build(tmp_path / "e2.pdf", cyrillic_font, [
        (title_x, 100, "СОГЛАСИЕ", 12, False),
        (60, 200, "строка основного текста, растянутая почти во всю ширину листа "
                  "документа, как в настоящем бланке", 11, False),
    ])
    out = convert_rich_text(pdf, tmp_path / "e2.docx")
    assert paragraphs(out)[0].alignment == WD_ALIGN_PARAGRAPH.CENTER


def test_body_text_with_equal_margins_is_not_centred(tmp_path, cyrillic_font):
    """Every line of a normal document sits between equal margins - that alone
    must not mark it centred, or the whole file arrives centre-aligned."""
    pdf = build(tmp_path / "e4.pdf", cyrillic_font, [
        (85, 100 + i * 24, "строка обычного текста документа примерно во всю ширину", 11, False)
        for i in range(6)
    ])
    out = convert_rich_text(pdf, tmp_path / "e4.docx")
    assert all(p.alignment != WD_ALIGN_PARAGRAPH.CENTER for p in paragraphs(out))


def test_indented_paragraph_is_not_mistaken_for_a_title(tmp_path, cyrillic_font):
    pdf = build(tmp_path / "e3.pdf", cyrillic_font, [
        (100, 100, "отступ слева, но до правого края далеко", 11, False),
    ])
    out = convert_rich_text(pdf, tmp_path / "e3.docx")
    assert paragraphs(out)[0].alignment != WD_ALIGN_PARAGRAPH.CENTER


def test_bullets_become_a_list(tmp_path, cyrillic_font):
    pdf = build(tmp_path / "f.pdf", cyrillic_font, [
        (60, 100, "Согласие дается на обработку:", 11, False),
        (70, 130, "•  фамилия, имя, отчество", 11, False),
        (70, 160, "•  дата рождения", 11, False),
    ])
    out = convert_rich_text(pdf, tmp_path / "f.docx")
    items = [p for p in paragraphs(out) if "фамилия" in p.text or "рождения" in p.text]
    assert len(items) == 2
    for item in items:
        assert item.style.name.startswith("List") or item.text.startswith("•")
        assert "•" not in item.text or item.text.startswith("•")


def test_hyphenated_word_break_is_repaired(tmp_path, cyrillic_font):
    path = tmp_path / "g.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    # two lines of one block, the word split across them
    page.insert_text((60, 100), "персональ-", fontsize=11, fontfile=cyrillic_font, fontname="r")
    page.insert_text((60, 113), "ных данных", fontsize=11, fontfile=cyrillic_font, fontname="r")
    doc.save(path)
    doc.close()

    out = convert_rich_text(path, tmp_path / "g.docx")
    body = " ".join(p.text for p in paragraphs(out))
    assert "персональных данных" in body


def test_pages_are_separated(tmp_path, cyrillic_font):
    path = tmp_path / "h.pdf"
    doc = pymupdf.open()
    for text in ("страница один", "страница два"):
        page = doc.new_page(width=595, height=842)
        page.insert_text((60, 100), text, fontsize=11, fontfile=cyrillic_font, fontname="r")
    doc.save(path)
    doc.close()

    out = convert_rich_text(path, tmp_path / "h.docx")
    first, second = Document(out).paragraphs
    assert not first.paragraph_format.page_break_before
    assert second.paragraph_format.page_break_before, "между страницами нужен разрыв"


def test_picture_travels_with_the_text(tmp_path, cyrillic_font):
    path = tmp_path / "i.pdf"
    picture = tmp_path / "stamp.png"
    Image.new("RGB", (200, 100), (30, 60, 180)).save(picture)
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((60, 100), "подпись сторон", fontsize=11, fontfile=cyrillic_font, fontname="r")
    page.insert_image(pymupdf.Rect(60, 150, 260, 250), filename=str(picture))
    doc.save(path)
    doc.close()

    out = convert_rich_text(path, tmp_path / "i.docx")
    assert len(Document(out).inline_shapes) == 1, "картинка со страницы потерялась"


def test_page_range_is_respected(tmp_path, cyrillic_font):
    path = tmp_path / "j.pdf"
    doc = pymupdf.open()
    for text in ("первая страница", "вторая страница", "третья страница"):
        page = doc.new_page(width=595, height=842)
        page.insert_text((60, 100), text, fontsize=11, fontfile=cyrillic_font, fontname="r")
    doc.save(path)
    doc.close()

    out = convert_rich_text(path, tmp_path / "j.docx", first_page=1, last_page=2)
    body = " ".join(p.text for p in paragraphs(out))
    assert body.strip() == "вторая страница"


def test_progress_is_reported_per_page(tmp_path, cyrillic_font):
    path = tmp_path / "k.pdf"
    doc = pymupdf.open()
    for i in range(3):
        page = doc.new_page(width=595, height=842)
        page.insert_text((60, 100), f"страница {i}", fontsize=11, fontfile=cyrillic_font, fontname="r")
    doc.save(path)
    doc.close()

    seen = []
    convert_rich_text(path, tmp_path / "k.docx", progress=lambda d, t: seen.append((d, t)))
    assert seen == [(1, 3), (2, 3), (3, 3)]


# --- real formatting, not just text --------------------------------------


def test_font_family_is_carried_over(tmp_path, cyrillic_font):
    pdf = build(tmp_path / "font.pdf", cyrillic_font, [
        (72, 100, "текст документа", 12, False),
    ])
    out = convert_rich_text(pdf, tmp_path / "font.docx")
    name = paragraphs(out)[0].runs[0].font.name
    assert name, "шрифт не перенесён — документ приедет в шрифте по умолчанию"
    assert " " in name or name.isalpha()


def test_page_size_and_margins_follow_the_page(tmp_path, cyrillic_font):
    pdf = build(tmp_path / "page.pdf", cyrillic_font, [
        (85, 90, "строка документа во всю ширину набора текста на листе", 12, False),
        (85, 700, "последняя строка листа", 12, False),
    ])
    out = convert_rich_text(pdf, tmp_path / "page.docx")
    section = Document(out).sections[0]
    assert abs(section.page_width.pt - 595) < 2
    assert abs(section.page_height.pt - 842) < 2
    assert abs(section.left_margin.pt - 85) < 8, "левое поле должно совпасть с листом"


def test_full_width_paragraph_is_justified(tmp_path, cyrillic_font):
    """The body of a form is set justified; left-aligned text looks wrong."""
    path = tmp_path / "just.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    filler = "текст соглашения об обработке персональных данных субъекта "
    for i in range(4):
        page.insert_text(
            (72, 100 + i * 14),
            pymupdf.Font(fontfile=cyrillic_font) and (filler * 2)[:70],
            fontsize=11, fontfile=cyrillic_font, fontname="r",
        )
    doc.save(path)
    doc.close()
    out = convert_rich_text(path, tmp_path / "just.docx")
    body = paragraphs(out)[0]
    assert body.alignment == WD_ALIGN_PARAGRAPH.JUSTIFY


def test_wide_heading_between_equal_margins_is_centred(tmp_path, cyrillic_font):
    """The real form's title fills 93% of the text area and is still centred:
    a width limit alone left it hanging on the left."""
    path = tmp_path / "wide.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    title = "СОГЛАСИЕ НА ПОРУЧЕНИЕ ПЕРСОНАЛЬНЫХ ДАННЫХ НА ОБРАБОТКУ"
    width = pymupdf.Font(fontfile=cyrillic_font).text_length(title, fontsize=12)
    page.insert_text(((595 - width) / 2, 60), title, fontsize=12,
                     fontfile=cyrillic_font, fontname="r")
    for i in range(6):
        page.insert_text((72, 110 + i * 14),
                         "обычная строка текста этого документа доходящая до края",
                         fontsize=11, fontfile=cyrillic_font, fontname="r")
    doc.save(path)
    doc.close()

    out = convert_rich_text(path, tmp_path / "wide.docx")
    assert paragraphs(out)[0].alignment == WD_ALIGN_PARAGRAPH.CENTER


def test_paragraph_spacing_does_not_inflate_the_document(tmp_path, cyrillic_font):
    """Word's default style adds 8pt after every paragraph and 1.08 spacing -
    a one-page form then spills onto two."""
    pdf = build(tmp_path / "sp.pdf", cyrillic_font, [
        (72, 100 + i * 16, f"строка {i} документа", 12, False) for i in range(5)
    ])
    out = convert_rich_text(pdf, tmp_path / "sp.docx")
    for paragraph in paragraphs(out):
        assert paragraph.paragraph_format.space_after.pt == 0


def test_bold_part_of_a_line_stays_a_separate_run(tmp_path, cyrillic_font, bold_font):
    path = tmp_path / "mix.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 100), "Оператор: ", fontsize=12,
                     fontfile=cyrillic_font, fontname="r")
    page.insert_text((130, 100), "ООО РОМАШКА", fontsize=12,
                     fontfile=bold_font, fontname="bd")
    doc.save(path)
    doc.close()

    out = convert_rich_text(path, tmp_path / "mix.docx")
    paragraph = paragraphs(out)[0]
    assert len(paragraph.runs) >= 2, "жирная часть строки должна быть отдельным куском"
    assert any(r.bold and "РОМАШКА" in r.text for r in paragraph.runs)
    assert any(not r.bold and "Оператор" in r.text for r in paragraph.runs)


def test_indented_block_keeps_its_indent(tmp_path, cyrillic_font):
    pdf = build(tmp_path / "ind.pdf", cyrillic_font, [
        (72, 100, "обычный абзац у левого поля документа как обычно", 12, False),
        (140, 130, "абзац с отступом слева", 12, False),
    ])
    out = convert_rich_text(pdf, tmp_path / "ind.docx")
    shifted = [p for p in paragraphs(out) if "отступом" in p.text][0]
    assert shifted.paragraph_format.left_indent is not None
    assert shifted.paragraph_format.left_indent.pt > 30


def test_short_line_ends_the_paragraph_before_a_capital(tmp_path, cyrillic_font):
    """A line that stops well short of the edge has finished its thought; the
    next line starting with a capital is a new paragraph, not its continuation."""
    path = tmp_path / "cap.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    rows = [
        "Я, субъект персональных данных Иванов Иван Иванович, постоянно проживающий",
        "города Астрахань, улица Набережная реки Воложки, дом 115",
        "Паспорт гражданина",
    ]
    for i, row in enumerate(rows):
        page.insert_text((72, 100 + i * 14), row, fontsize=11,
                         fontfile=cyrillic_font, fontname="r")
    doc.save(path)
    doc.close()

    out = convert_rich_text(path, tmp_path / "cap.docx")
    assert any(p.text.strip() == "Паспорт гражданина" for p in paragraphs(out))


# --- the ruled lines a form leaves for a signature ------------------------


def _signature_page(path, font):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 780), "9 сентября 2026 г.", fontsize=12,
                     fontfile=font, fontname="r")
    page.insert_text((430, 780), "И. И. Иванов", fontsize=12,
                     fontfile=font, fontname="r")
    # the blank line to sign on, and one running under the printed name
    page.draw_line(pymupdf.Point(320, 783), pymupdf.Point(390, 783))
    page.draw_line(pymupdf.Point(425, 783), pymupdf.Point(540, 783))
    doc.save(path)
    doc.close()
    return Path(path)


def test_ruled_line_becomes_an_underline(tmp_path, cyrillic_font):
    """A form's signature line is drawn, not typed - carried over as nothing,
    the Word document has nowhere to sign."""
    pdf = _signature_page(tmp_path / "sig.pdf", cyrillic_font)
    out = convert_rich_text(pdf, tmp_path / "sig.docx")
    runs = [r for p in paragraphs(out) for r in p.runs]
    assert any(r.underline and not r.text.strip() for r in runs), (
        "пустая линия для подписи потерялась"
    )


def test_line_under_printed_text_underlines_it(tmp_path, cyrillic_font):
    pdf = _signature_page(tmp_path / "sig2.pdf", cyrillic_font)
    out = convert_rich_text(pdf, tmp_path / "sig2.docx")
    named = [
        r for p in paragraphs(out) for r in p.runs if "Иванов" in r.text
    ]
    assert named and all(r.underline for r in named)


def test_page_frame_is_not_mistaken_for_a_rule(tmp_path, cyrillic_font):
    """Many forms are drawn inside a border - it must not underline the text."""
    path = tmp_path / "frame.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.draw_rect(pymupdf.Rect(28, 29, 558, 809))
    page.insert_text((72, 100), "обычная строка документа", fontsize=12,
                     fontfile=cyrillic_font, fontname="r")
    doc.save(path)
    doc.close()

    out = convert_rich_text(path, tmp_path / "frame.docx")
    assert not any(r.underline for p in paragraphs(out) for r in p.runs)


# ---- pictures over the text ----------------------------------------------------


def _contract(path, font, rows=12, size=(595, 842), pages=1):
    doc = pymupdf.open()
    for number in range(pages):
        page = doc.new_page(width=size[0], height=size[1])
        for row in range(rows):
            page.insert_text((60, 100 + row * 40), f"2.{row}. Пункт {number}-{row} договора",
                             fontsize=11, fontfile=font, fontname="r")
    doc.save(path)
    doc.close()
    return path


def _stamp(page, box, colour=(255, 0, 0), **more):
    from PIL import Image

    from app.pdfops import Placement

    return Placement(page, "", *box, image=Image.new("RGB", (200, 100), colour), **more)


WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"


def _anchors(document):
    """(paragraph text, left, top, width, height, measured from, behind) in points."""
    found = []
    for paragraph in document.paragraphs:
        for anchor in paragraph._p.iter(WP + "anchor"):
            across, down = anchor.find(WP + "positionH"), anchor.find(WP + "positionV")
            extent = anchor.find(WP + "extent")
            assert across.get("relativeFrom") == "page"
            assert anchor.find(WP + "wrapNone") is not None
            found.append((
                paragraph.text, int(across[0].text) / 12700, int(down[0].text) / 12700,
                int(extent.get("cx")) / 12700, int(extent.get("cy")) / 12700,
                down.get("relativeFrom"), anchor.get("behindDoc") == "1",
            ))
    return found


def _flow(document):
    """Everything that decides where the text stands. The air between two
    paragraphs may belong to either."""
    air, rows = 0, []
    for p in document.paragraphs:
        fmt = p.paragraph_format
        rows.append((p.text, air + (fmt.space_before or 0), fmt.left_indent,
                     bool(fmt.page_break_before)))
        air = fmt.space_after or 0
    return rows


def test_pasted_picture_floats_and_leaves_the_text_alone(tmp_path, cyrillic_font):
    """A complaint: «Word вставляет картинку как есть, и рушится вся вёрстка»."""
    source = _contract(tmp_path / "a.pdf", cyrillic_font, pages=2)
    plain = Document(convert_rich_text(source, tmp_path / "plain.docx"))
    signed = Document(convert_rich_text(
        source, tmp_path / "signed.docx",
        pictures=[_stamp(0, (200, 210, 300, 260)), _stamp(1, (90, 405, 190, 455))],
    ))
    assert _flow(signed) == _flow(plain)
    assert not signed.inline_shapes
    first, second = _anchors(signed)
    assert first[0] == "2.3. Пункт 0-3 договора", "висит на строке, рядом с которой лежит"
    assert second[0] == "2.8. Пункт 1-8 договора"
    assert first[1] == pytest.approx(200, abs=0.1)
    assert first[3:6] == (pytest.approx(100, abs=0.1), pytest.approx(50, abs=0.1), "paragraph")
    # The line starts at about 209, the baseline being at 220.
    assert first[2] == pytest.approx(1, abs=3)


def test_tilted_picture_takes_its_outline_in_word(tmp_path, cyrillic_font):
    source = _contract(tmp_path / "a.pdf", cyrillic_font)
    document = Document(convert_rich_text(
        source, tmp_path / "a.docx", pictures=[_stamp(0, (200, 200, 300, 250), angle=90)]
    ))
    (_, left, _, width, height, *_), = _anchors(document)
    assert (left, width, height) == pytest.approx((225, 50, 100), abs=0.1)


def test_picture_wider_than_the_page_is_cut_to_the_sheet(tmp_path, cyrillic_font):
    source = _contract(tmp_path / "a.pdf", cyrillic_font)
    document = Document(convert_rich_text(
        source, tmp_path / "a.docx", pictures=[_stamp(0, (-80, 300, 680, 500))]
    ))
    (_, left, _, width, *_), = _anchors(document)
    assert (left, width) == pytest.approx((0, 595), abs=0.1)


def test_picture_on_an_empty_page_is_placed_on_the_sheet(tmp_path, cyrillic_font):
    path = tmp_path / "a.pdf"
    _contract(path, cyrillic_font)
    with pymupdf.open(path) as doc:
        doc.new_page(width=595, height=842)
        doc.save(tmp_path / "b.pdf")
    document = Document(convert_rich_text(
        tmp_path / "b.pdf", tmp_path / "b.docx", pictures=[_stamp(1, (200, 300, 300, 350))]
    ))
    (text, left, top, *_, measured, _), = _anchors(document)
    assert (text, measured) == ("", "page")
    assert (left, top) == pytest.approx((200, 300), abs=0.1)
    assert document.paragraphs[-1].paragraph_format.page_break_before


def test_documents_own_stamp_floats_and_a_lone_picture_stays_in_the_text(
    tmp_path, cyrillic_font
):
    from app.pdfops import apply_placements

    source = _contract(tmp_path / "a.pdf", cyrillic_font, rows=5)
    saved = tmp_path / "b.pdf"
    apply_placements(source, saved, [
        _stamp(0, (150, 170, 250, 220)),          # on the lines
        _stamp(0, (200, 500, 300, 550), (0, 0, 255)),  # nothing beside it
        _stamp(0, (500, 210, 700, 310), (0, 90, 0)),   # hangs over the edge
    ])
    document = Document(convert_rich_text(saved, tmp_path / "b.docx"))
    assert len(document.inline_shapes) == 1
    stamp, hanging = sorted(_anchors(document), key=lambda row: row[1])
    assert stamp[1] == pytest.approx(150, abs=1) and not stamp[-1]
    assert (hanging[1], hanging[3]) == pytest.approx((500, 95), abs=1)


def test_picture_drawn_under_the_text_stays_under_it(tmp_path, cyrillic_font):
    import io

    from PIL import Image

    data = io.BytesIO()
    Image.new("RGB", (100, 50), (200, 220, 255)).save(data, format="PNG")
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(pymupdf.Rect(50, 80, 250, 130), stream=data.getvalue(),
                      keep_proportion=False)
    page.insert_text((60, 110), "Поверх подложки", fontsize=11, fontfile=cyrillic_font,
                     fontname="r")
    doc.save(tmp_path / "a.pdf")
    doc.close()
    document = Document(convert_rich_text(tmp_path / "a.pdf", tmp_path / "a.docx"))
    assert [row[-1] for row in _anchors(document)] == [True]


def test_landscape_page_gets_a_sheet_of_its_own(tmp_path, cyrillic_font):
    doc = pymupdf.open()
    for size in ((595, 842), (842, 595), (595, 842)):
        page = doc.new_page(width=size[0], height=size[1])
        page.insert_text((60, 100), f"Лист {size[0]}", fontsize=11,
                         fontfile=cyrillic_font, fontname="r")
    doc.save(tmp_path / "a.pdf")
    doc.close()
    document = Document(convert_rich_text(tmp_path / "a.pdf", tmp_path / "a.docx"))
    assert [round(s.page_width.pt) for s in document.sections] == [595, 842, 595]
    assert [p.text for p in document.paragraphs] == ["Лист 595", "Лист 842", "Лист 595"]


def test_contract_clauses_start_their_own_paragraphs():
    from app.richtext import NUMBERED

    for text in ("3. Срок", "3) Срок", "2.1. Арендатор", "2.2.1. Содержать"):
        assert NUMBERED.match(text), text
    for text in ("12.05.2026 подписан", "3.5 процента", "2026 год"):
        assert not NUMBERED.match(text), text
