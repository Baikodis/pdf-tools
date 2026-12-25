import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.images import (  # noqa: E402
    border_colour, drop_flat_background, has_transparency, load_normalised,
)


def _signature(background, alpha_background=None, size=(200, 120)):
    """A blue stroke on a background, optionally transparent."""
    mode = "RGBA" if alpha_background is not None else "RGB"
    fill = (*background, alpha_background) if alpha_background is not None else background
    image = Image.new(mode, size, fill)
    for x in range(40, 160):
        for y in range(50, 70):
            image.putpixel((x, y), (20, 20, 120, 255) if mode == "RGBA" else (20, 20, 120))
    return image


def test_palette_png_keeps_its_transparency(tmp_path):
    path = tmp_path / "sig.png"
    _signature((0, 160, 0), alpha_background=0).convert(
        "P", palette=Image.ADAPTIVE
    ).save(path)

    image = load_normalised(str(path))
    assert image.mode == "RGBA"
    assert has_transparency(image), "прозрачность потеряна при загрузке палитрового PNG"


def test_plain_rgb_photo_is_left_as_rgb(tmp_path):
    path = tmp_path / "photo.png"
    Image.new("RGB", (60, 40), (180, 90, 30)).save(path)
    assert load_normalised(str(path)).mode == "RGB"


def test_flat_background_is_detected_and_ignored_when_busy():
    assert border_colour(_signature((0, 160, 0))) == (0, 160, 0)

    noisy = Image.fromarray(
        np.random.randint(0, 255, (120, 200, 3), dtype=np.uint8), "RGB"
    )
    assert border_colour(noisy) is None


def test_green_background_becomes_transparent_and_the_stroke_survives():
    image = _signature((0, 160, 0))
    cleaned = drop_flat_background(image, (0, 160, 0))
    alpha = np.asarray(cleaned.getchannel("A"))

    assert alpha[5, 5] == 0, "угол должен стать прозрачным"
    assert alpha[60, 100] == 255, "сама подпись должна остаться непрозрачной"


def _ring(size, hole, background=(0, 160, 0), stroke=(20, 20, 120)):
    """A closed loop of stroke colour with background trapped inside it."""
    image = Image.new("RGB", (size, size), background)
    start, end = (size - hole) // 2, (size + hole) // 2
    for x in range(start - 3, end + 3):
        for y in range(start - 3, end + 3):
            inside = start <= x < end and start <= y < end
            if not inside:
                image.putpixel((x, y), stroke)
    return image


def test_loop_inside_a_signature_becomes_transparent():
    """The hole in a «в» or «о» is background too - this is what one sees as a
    green patch left in the middle of a signature."""
    image = _ring(300, 40)
    alpha = np.asarray(drop_flat_background(image, (0, 160, 0)).getchannel("A"))
    assert alpha[5, 5] == 0, "внешний фон убирается"
    assert alpha[150, 150] == 0, "петля внутри штриха тоже фон"


def test_large_enclosed_area_is_left_alone():
    """A big field of the same colour inside the drawing is probably meant."""
    image = _ring(120, 100)
    alpha = np.asarray(drop_flat_background(image, (0, 160, 0)).getchannel("A"))
    assert alpha[5, 5] == 0
    assert alpha[60, 60] == 255, "крупную внутреннюю заливку не выбиваем"
