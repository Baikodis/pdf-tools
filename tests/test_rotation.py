"""Turning pages: the saved file has to look exactly like the page on screen.

Everything is compared by rendering. Coordinates alone are not enough: on a page
with /Rotate PyMuPDF reports the rectangle it was given while the picture itself
lies sideways somewhere else.
"""
import io
import sys
from pathlib import Path

import pymupdf
import pytest
from PIL import Image, ImageChops

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import cli  # noqa: E402
from app.geometry import Box  # noqa: E402
from app.pdfops import (  # noqa: E402
    Placement, apply_placements, draw_picture, make_upright, page_size, quarter_of, render_page,
    turned,
)
from conftest import write_pdf  # noqa: E402

W, H = 400, 600


def _pdf(path, rotation=0, crop=None, pages=2):
    doc = pymupdf.open()
    for number in range(pages):
        page = doc.new_page(width=W, height=H)
        page.insert_text((60, 90), f"page {number}", fontsize=20)
        page.draw_rect(pymupdf.Rect(60, 120, 160, 150), fill=(0, 0.6, 0))
        if crop:
            page.set_cropbox(pymupdf.Rect(*crop))
        if rotation:
            page.set_rotation(rotation)
    doc.save(path)
    doc.close()
    return path


def _picture():
    """Red with a blue left end, so a wrong turn shows."""
    image = Image.new("RGB", (120, 60), (255, 0, 0))
    image.paste((0, 0, 255), (0, 0, 40, 60))
    return image


def _shot(path, page=0, turns=0):
    return Image.open(io.BytesIO(render_page(path, page, 1.0, turns)[0])).convert("RGB")


def _difference(a, b):
    """Share of clearly different pixels; antialiased edges are not a difference."""
    assert a.size == b.size
    grey = ImageChops.difference(a, b).convert("L")
    return sum(grey.histogram()[60:]) / (a.width * a.height)


@pytest.mark.parametrize("own", [0, 90, 180, 270])
@pytest.mark.parametrize("turns", [1, 2, 3])
def test_a_turn_is_shown_and_saved(tmp_path, own, turns):
    source = _pdf(tmp_path / "a.pdf", own)
    before = _shot(source)
    assert _difference(_shot(source, turns=turns), turned(before, turns)) < 0.01

    out = tmp_path / "out.pdf"
    apply_placements(source, out, [], {0: turns})
    assert _difference(_shot(out), turned(before, turns)) < 0.01
    assert _difference(_shot(out, 1), _shot(source, 1)) == 0, "соседняя страница"
    with pymupdf.open(out) as doc:
        assert doc[0].rotation == (own + 90 * turns) % 360


def test_four_turns_leave_the_page_as_it_was(tmp_path):
    source = _pdf(tmp_path / "a.pdf", 90)
    out = tmp_path / "out.pdf"
    apply_placements(source, out, [], {0: 4})
    assert _difference(_shot(out), _shot(source)) == 0
    assert page_size(source, 0, 4) == page_size(source, 0)
    assert page_size(source, 0, 1) == (W, H)


@pytest.mark.parametrize("crop", [None, (30, 50, 350, 520)])
@pytest.mark.parametrize("own", [0, 90, 180, 270])
@pytest.mark.parametrize("turns", [0, 1, 3])
def test_picture_lands_upright_where_it_was_put(tmp_path, own, turns, crop):
    source = _pdf(tmp_path / "a.pdf", own, crop)
    expected = _shot(source, turns=turns)
    expected.paste(_picture(), (150, 200))

    out = tmp_path / "out.pdf"
    apply_placements(
        source, out, [Placement(0, "", 150, 200, 270, 260, image=_picture())], {0: turns}
    )
    assert _difference(_shot(out), expected) < 0.01


def test_picture_file_is_turned_too(tmp_path):
    source = _pdf(tmp_path / "a.pdf", 90)
    _picture().save(tmp_path / "pic.png")
    expected = _shot(source)
    expected.paste(_picture(), (150, 200))
    out = tmp_path / "out.pdf"
    apply_placements(source, out, [Placement(0, str(tmp_path / "pic.png"), 150, 200, 270, 260)])
    assert _difference(_shot(out), expected) < 0.01


@pytest.mark.parametrize("own", [0, 90, 270])
@pytest.mark.parametrize("turns", [0, 1])
@pytest.mark.parametrize("angle,flipped", [(0, True), (90, False), (-90, True), (30, False), (-17.5, True)])
def test_tilted_and_mirrored_picture_is_saved_as_drawn(
    tmp_path, own, turns, angle, flipped
):
    """The screen and the PDF go through different code and have to agree."""
    source = _pdf(tmp_path / "a.pdf", own, (30, 50, 350, 520))
    box = Box(120, 150, 240, 210)
    expected = _shot(source, turns=turns)
    window = Box(0, 0, expected.width, expected.height)
    drawn = draw_picture(_picture(), box, angle, flipped, 1.0, window)
    expected.paste(drawn, mask=drawn.getchannel("A"))

    out = tmp_path / "out.pdf"
    apply_placements(source, out, [
        Placement(0, "", 120, 150, 240, 210, image=_picture(), angle=angle, flipped=flipped)
    ], {0: turns})
    assert _difference(_shot(out), expected) < 0.01


def test_drawing_turns_clockwise_and_mirrors_first():
    # The blue end is on the left; mirrored it is on the right, a clockwise
    # quarter then sends it down.
    seen = draw_picture(_picture(), Box(0, 0, 120, 60), 90, True, 1.0, Box(30, -30, 90, 90))
    assert seen.size == (60, 120)
    assert seen.getpixel((30, 115)) == (0, 0, 255, 255)
    assert seen.getpixel((30, 5)) == (255, 0, 0, 255)


def test_picture_hanging_over_the_edge_is_cut_by_the_page(tmp_path):
    source = _pdf(tmp_path / "a.pdf")
    out = tmp_path / "out.pdf"
    apply_placements(source, out, [Placement(0, "", -100, 200, 500, 500, image=_picture())])
    shot = _shot(out)
    assert shot.size == (W, H)
    assert shot.getpixel((2, 300)) == pytest.approx((0, 0, 255), abs=3)
    assert shot.getpixel((W - 3, 300)) == pytest.approx((255, 0, 0), abs=3)


def test_leftover_transformation_does_not_shift_the_picture(tmp_path):
    """Some generators scale the page and never restore the state."""
    source = _pdf(tmp_path / "a.pdf", pages=1)
    with pymupdf.open(source) as doc:
        doc.update_stream(doc[0].get_contents()[0], b"0.5 0 0 0.5 0 0 cm\n")
        doc.save(tmp_path / "b.pdf")
    out = tmp_path / "out.pdf"
    apply_placements(
        tmp_path / "b.pdf", out, [Placement(0, "", 150, 200, 270, 260, image=_picture())]
    )
    assert _shot(out).getpixel((260, 230)) == pytest.approx((255, 0, 0), abs=3)


def test_quarters_are_counted_clockwise():
    assert [quarter_of(*d) for d in ((1, 0), (0, 1), (-1, 0), (0, -1))] == [0, 1, 2, 3]


# ---- Word ------------------------------------------------------------------

LINES = "\n".join(
    f"Строка номер {n}: согласие на обработку данных" for n in range(1, 13)
)


def _sideways(source, path, quarters):
    """The same page with its content physically lying on its side, no /Rotate."""
    with pymupdf.open(source) as src, pymupdf.open() as doc:
        rect = src[0].rect
        size = (rect.height, rect.width) if quarters % 2 else (rect.width, rect.height)
        page = doc.new_page(width=size[0], height=size[1])
        page.show_pdf_page(page.rect, src, 0, rotate=-90 * quarters)
        doc.save(path)
    return path


def _word(pdf, out, mode="rich"):
    from docx import Document

    assert cli.main(["--pdf", str(pdf), "--out", str(out), "--mode", mode]) == 0
    return Document(str(out))


@pytest.mark.parametrize("quarters", [0, 1, 2, 3])
@pytest.mark.parametrize("turns", [0, 1, 3])
@pytest.mark.parametrize("mode", ["rich", "text"])
def test_word_text_is_readable_however_the_page_lies(
    tmp_path, cyrillic_font, capsys, quarters, turns, mode
):
    source = write_pdf(tmp_path / "a.pdf", [LINES], cyrillic_font)
    lying = _sideways(source, tmp_path / "b.pdf", quarters)
    saved = tmp_path / "c.pdf"
    apply_placements(lying, saved, [], {0: turns})

    document = _word(saved, tmp_path / "out.docx", mode)
    text = "\n".join(p.text for p in document.paragraphs)
    places = [text.find(f"Строка номер {n}:") for n in range(1, 13)]
    assert -1 not in places and places == sorted(places)
    said = capsys.readouterr().out
    assert "KEPT 1.0000" in said and "ORDER 1.0000" in said
    if mode == "rich":
        section = document.sections[0]
        assert section.page_width < section.page_height, "лист должен остаться книжным"


@pytest.mark.parametrize("media", [(0, 0, W, H), (100, 50, 100 + W, 50 + H)])
def test_cropped_away_text_does_not_surface_in_word(tmp_path, media):
    doc = pymupdf.open()
    page = doc.new_page(width=W, height=H)
    page.set_mediabox(pymupdf.Rect(*media))
    page.insert_text((100, 200), "visible words going down the page", rotate=270)
    page.insert_text((10, 200), "cropped away", rotate=270)
    left = media[0]
    page.set_cropbox(pymupdf.Rect(left + 50, 100, left + 350, 550))
    doc.save(tmp_path / "a.pdf")
    doc.close()

    assert make_upright(tmp_path / "a.pdf", tmp_path / "b.pdf")
    with pymupdf.open(tmp_path / "b.pdf") as done:
        assert (done[0].rect.width, done[0].rect.height) == (450, 300)
        assert done[0].get_text().strip() == "visible words going down the page"
        line = done[0].get_text("dict")["blocks"][0]["lines"][0]
        assert line["dir"] == (1, 0)
        assert line["bbox"][0] == pytest.approx(100, abs=1)


def test_ordinary_document_goes_to_word_untouched(tmp_path, cyrillic_font):
    source = write_pdf(tmp_path / "a.pdf", [LINES, None], cyrillic_font)
    assert make_upright(source, tmp_path / "copy.pdf") == {}
    assert not (tmp_path / "copy.pdf").exists()


def _docx_pictures(document):
    return [
        Image.open(io.BytesIO(rel.target_part.blob))
        for rel in document.part.rels.values() if "image" in rel.reltype
    ]


def test_turned_scan_reaches_word_the_way_it_looks(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page(width=W, height=H)
    buffer = io.BytesIO()
    _picture().resize((400, 600)).save(buffer, format="PNG")
    page.insert_image(page.rect, stream=buffer.getvalue(), keep_proportion=False)
    page.insert_text((10, 590), "stamp 17", fontsize=8)
    doc.save(tmp_path / "scan.pdf")
    doc.close()
    turned_pdf = tmp_path / "turned.pdf"
    apply_placements(tmp_path / "scan.pdf", turned_pdf, [], {0: 1})

    picture, = _docx_pictures(_word(turned_pdf, tmp_path / "out.docx"))
    assert picture.width > picture.height
    # The blue end was on the left; a clockwise turn puts it on top.
    assert picture.convert("RGB").getpixel((picture.width // 2, 5)) == (0, 0, 255)


def test_cut_out_signature_stays_cut_out_in_word(tmp_path, cyrillic_font):
    source = write_pdf(tmp_path / "a.pdf", [LINES], cyrillic_font)
    signature = Image.new("RGBA", (120, 60), (0, 160, 0, 0))
    signature.paste((20, 20, 120, 255), (30, 20, 90, 40))
    signed = tmp_path / "signed.pdf"
    apply_placements(source, signed, [Placement(0, "", 100, 500, 220, 560, image=signature)])

    picture, = _docx_pictures(_word(signed, tmp_path / "out.docx"))
    assert picture.mode == "RGBA"
    assert picture.getpixel((2, 2))[3] == 0
    assert picture.getpixel((60, 30))[3] == 255
