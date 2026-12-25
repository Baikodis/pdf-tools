import sys
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.pdfops import Placement, apply_placements, page_size, render_page  # noqa: E402


@pytest.fixture
def sample_pdf(tmp_path):
    path = tmp_path / "sample.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)  # A4 portrait
    page.insert_text((72, 100), "Hello registry", fontsize=14)
    doc.new_page(width=595, height=842)
    doc.save(path)
    doc.close()
    return path


@pytest.fixture
def big_image(tmp_path):
    path = tmp_path / "big.png"
    Image.new("RGB", (4000, 3000), (200, 30, 30)).save(path)
    return path


def test_render_page_scales_with_zoom(sample_pdf):
    _, w1, h1 = render_page(sample_pdf, 0, 1.0)
    _, w2, h2 = render_page(sample_pdf, 0, 2.0)
    assert (w1, h1) == (595, 842)
    assert (w2, h2) == (1190, 1684)


def test_image_lands_on_the_requested_rectangle(sample_pdf, big_image, tmp_path):
    out = tmp_path / "out.pdf"
    apply_placements(
        sample_pdf, out, [Placement(1, str(big_image), 100, 200, 300, 350)]
    )
    with pymupdf.open(out) as doc:
        assert not doc[0].get_images()
        images = doc[1].get_images()
        assert len(images) == 1
        rect = doc[1].get_image_rects(images[0][0])[0]
        assert rect.x0 == pytest.approx(100, abs=1)
        assert rect.y0 == pytest.approx(200, abs=1)
        assert rect.x1 == pytest.approx(300, abs=1)
        assert rect.y1 == pytest.approx(350, abs=1)


def test_oversized_image_is_downscaled_before_embedding(sample_pdf, big_image, tmp_path):
    out = tmp_path / "out.pdf"
    apply_placements(
        sample_pdf, out, [Placement(0, str(big_image), 100, 200, 300, 350)]
    )
    with pymupdf.open(out) as doc:
        xref = doc[0].get_images()[0][0]
        embedded = doc.extract_image(xref)
    # 200 pt wide box at 200 dpi is ~555 px, nowhere near the original 4000 px.
    assert embedded["width"] < 700
    assert out.stat().st_size < big_image.stat().st_size


def test_rotated_page_uses_visible_coordinates(tmp_path, big_image):
    path = tmp_path / "rotated.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.set_rotation(90)
    doc.save(path)
    doc.close()

    assert page_size(path, 0) == (842, 595)
    out = tmp_path / "out.pdf"
    apply_placements(path, out, [Placement(0, str(big_image), 10, 10, 210, 110)])
    with pymupdf.open(out) as doc:
        page = doc[0]
        # PyMuPDF reports the unrotated rectangle; the reader sees the turned one.
        rect = page.get_image_rects(page.get_images()[0][0])[0] * page.rotation_matrix
    assert tuple(rect.normalize()) == pytest.approx((10, 10, 210, 110), abs=1)
