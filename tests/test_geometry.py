import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.geometry import (  # noqa: E402
    Box, bounds, centre, corners, fitted, grown, hit_test, keep_reachable, mirrored,
    neat_angle, quarter_turned, resize, scaled,
)


@pytest.fixture
def box():
    return Box(100, 100, 300, 200)


def test_corners_win_over_the_body(box):
    assert hit_test(box, 100, 100) == "nw"
    assert hit_test(box, 300, 200) == "se"
    assert hit_test(box, 200, 150) == "body"
    assert hit_test(box, 400, 150) is None


def test_corner_reach_extends_slightly_outside(box):
    assert hit_test(box, 95, 95) == "nw"
    assert hit_test(box, 80, 80) is None


@pytest.mark.parametrize("angle", [0, 30, 90, 200])
@pytest.mark.parametrize("handle,opposite", [("se", "nw"), ("nw", "se"), ("ne", "sw")])
def test_resize_pins_the_opposite_corner(box, angle, handle, opposite):
    x, y = corners(box, angle)[handle]
    middle = centre(box)
    pull = (x + (x - middle[0]) * 0.8, y + (y - middle[1]) * 0.8)
    new = resize(box, handle, *pull, angle)
    assert corners(new, angle)[opposite] == pytest.approx(corners(box, angle)[opposite])
    assert corners(new, angle)[handle] == pytest.approx(pull)
    assert new.width / new.height == pytest.approx(2.0)


def test_resize_follows_the_furthest_axis(box):
    # Box is 2:1. Pulling far right must raise the height to match.
    assert resize(box, "se", 500, 210).width == pytest.approx(400)
    # Pulling far down must widen instead.
    assert resize(box, "se", 310, 500).height == pytest.approx(400)


def test_dragging_a_corner_past_the_anchor_never_inverts(box):
    small = resize(box, "se", 20, 20)
    assert small.width >= 12 and small.height >= 12
    assert (small.x0, small.y0) == (100, 100)
    tiny = grown(box, 0.001)
    assert tiny.height == pytest.approx(12) and centre(tiny) == centre(box)


def test_a_picture_wider_than_the_page_moves_freely_both_ways():
    """A complaint: «прижал её к одному из краёв, могу просто вверх-вниз»."""
    wide = Box(-80, 300, 680, 540)  # 760 across a page of 600
    assert keep_reachable(wide, 0, 600, 800, 20) == wide
    for shift in (-300, -1, 1, 300):
        moved = wide.moved(shift, 0)
        assert keep_reachable(moved, 0, 600, 800, 20) == moved


@pytest.mark.parametrize("angle", [0, 45, 90])
def test_a_picture_cannot_leave_the_page_entirely(angle):
    for dx, dy in ((-5000, 0), (5000, 0), (0, -5000), (0, 5000)):
        kept = bounds(keep_reachable(
            Box(100, 100, 300, 200).moved(dx, dy), angle, 600, 800, 20), angle)
        assert min(kept.x1, 600) - max(kept.x0, 0) >= 20 - 1e-6
        assert min(kept.y1, 800) - max(kept.y0, 0) >= 20 - 1e-6


def test_tilted_box_is_grabbed_where_it_is_seen(box):
    # Turned a quarter, the 200x100 box stands upright around (200, 150).
    assert bounds(box, 90) == Box(150, 50, 250, 250)
    assert hit_test(box, 200, 60, 90) == "body"
    assert hit_test(box, 110, 150, 90) is None
    assert hit_test(box, 250, 50, 90) == "nw", "верхний левый угол ушёл вправо"


def test_angles_read_like_a_person_writes_them():
    assert [neat_angle(a) for a in (0, 270, 180, -180, 375)] == [0, -90, 180, 180, 15]
    assert mirrored(30) == -30
    assert mirrored(30, vertically=True) == 150


def test_new_image_is_centred_and_keeps_its_shape():
    box = fitted(4000, 2000, 600, 800)
    assert box.width / box.height == pytest.approx(2.0)
    assert box.width <= 300 and box.height <= 400
    assert (box.x0 + box.x1) / 2 == pytest.approx(300)
    assert (box.y0 + box.y1) / 2 == pytest.approx(400)


def test_small_image_is_not_blown_up():
    box = fitted(50, 40, 600, 800)
    assert (box.width, box.height) == (50, 40)


def test_scaled_converts_between_screen_and_page(box):
    assert scaled(box, 0.5) == Box(50, 50, 150, 100)




def test_quarter_turn_moves_the_box_with_its_page():
    # Near the top left corner of a 600x800 page goes near the top right one.
    turned = quarter_turned(Box(10, 20, 110, 70), 600, 800, 1)
    assert bounds(turned, 90) == Box(730, 10, 780, 110)


def test_four_quarters_and_there_and_back_change_nothing():
    box = Box(10, 20, 110, 70)
    assert quarter_turned(box, 600, 800, 4) == box
    once = quarter_turned(box, 600, 800, 1)
    assert quarter_turned(once, 800, 600, -1) == box
