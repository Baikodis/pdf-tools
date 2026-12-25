"""What one picture knows about itself, and what it costs to ask."""
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.images import load_normalised, shown_size  # noqa: E402
from app.picture import Picture  # noqa: E402

ORIENTATION = 0x0112


def _signature(path, transparent=False):
    fill = (0, 160, 0, 0) if transparent else (0, 160, 0)
    image = Image.new("RGBA" if transparent else "RGB", (200, 120), fill)
    image.paste((20, 20, 120, 255)[:len(fill)], (40, 50, 160, 70))
    image.save(path)
    return path


def test_a_flat_background_is_found(tmp_path):
    picture = Picture(_signature(tmp_path / "sig.png"))
    assert picture.size == (200, 120), "размер известен до чтения"
    assert picture.image is None and picture.has_background
    picture.clear()
    assert picture.mask.getpixel((5, 5)) == 0 and picture.mask.getpixel((100, 60)) == 255
    assert picture.image.mode == "RGB", "оригинал остаётся как был"


def test_a_transparent_picture_says_so(tmp_path):
    picture = Picture(_signature(tmp_path / "sig.png", transparent=True))
    picture.clear()
    assert picture.transparent


def test_a_photo_has_no_background_to_clear(tmp_path):
    noise = np.random.default_rng(1).integers(0, 255, (120, 200, 3), dtype=np.uint8)
    picture = Picture(Image.fromarray(noise, "RGB"))
    picture.clear()
    assert picture.mask is None and not picture.has_background


def test_the_second_asking_is_free(tmp_path):
    picture = Picture(_signature(tmp_path / "sig.png"))
    picture.clear()
    image, mask = picture.image, picture.mask
    (tmp_path / "sig.png").unlink()
    picture.load()
    picture.clear()
    assert picture.image is image and picture.mask is mask


def test_a_file_cut_short_fails_the_same_way_every_time(tmp_path):
    path = tmp_path / "cut.jpg"
    Image.effect_noise((600, 400), 80).convert("RGB").save(path)
    path.write_bytes(path.read_bytes()[:4000])
    picture = Picture(path)
    assert picture.size == (600, 400)
    for _ in range(2):
        with pytest.raises(OSError):
            picture.load()
    assert picture.broken


@pytest.mark.parametrize("scale,side", [(1.5, 1600), (0.9, 1600), (0.5, 800), (0.3, 800), (0.01, 200)])
def test_a_smaller_copy_serves_a_smaller_scale(scale, side):
    picture = Picture(Image.new("RGB", (1600, 800), "white"))
    picture.clear()
    image, _mask, times = picture.at_scale(False, scale)
    assert image.width == side and image.width * times == 1600
    assert image.width >= 1600 * min(scale, 1)


@pytest.mark.parametrize("suffix", ["jpg", "png", "tif", "webp"])
@pytest.mark.parametrize("orientation", range(1, 9))
def test_the_size_told_at_once_is_the_size_after_reading(tmp_path, suffix, orientation):
    exif = Image.Exif()
    exif[ORIENTATION] = orientation
    path = tmp_path / f"photo.{suffix}"
    Image.new("RGB", (90, 50), (200, 30, 30)).save(path, exif=exif)
    assert shown_size(str(path)) == load_normalised(str(path)).size
