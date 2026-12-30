"""bsa.motionblur: which frames of a range blur on one side only, and when a shot boundary is a camera cut."""

import math

from bsa.motionblur import blur_segments, boundaries, is_jump
from bsa.timeline import Span

SPANS = [Span("a", 1, 9), Span("b", 10, 18), Span("c", 19, 30)]
STILL = (0.0, 0.0, 0.0)


def test_no_cuts_is_one_segment():
    assert blur_segments(1, 18, []) == [(1, 18, None)]
    assert blur_segments(1, 18, [40]) == [(1, 18, None)]


def test_a_cut_inside_the_range():
    assert blur_segments(8, 11, [10]) == [(8, 8, None), (9, 9, "END"), (10, 10, "START"), (11, 11, None)]


def test_a_cut_at_the_ranges_own_ends():
    assert blur_segments(1, 9, [10]) == [(1, 8, None), (9, 9, "END")]
    assert blur_segments(10, 18, [10]) == [(10, 10, "START"), (11, 18, None)]
    assert blur_segments(9, 9, [10]) == [(9, 9, "END")]


def test_a_one_frame_shot_between_two_cuts_has_no_blur():
    assert blur_segments(8, 12, [10, 11]) == [(8, 8, None), (9, 9, "END"), (10, 10, "OFF"), (11, 11, "START"),
                                             (12, 12, None)]  # fmt: skip


def test_boundaries_need_both_shots_in_the_scene():
    scenes = {"a": "One", "b": "One", "c": "Two"}
    assert boundaries(SPANS, scenes, "One", 1, 9) == [(SPANS[0], SPANS[1])]
    assert boundaries(SPANS, scenes, "One", 10, 18) == [(SPANS[0], SPANS[1])]
    assert boundaries(SPANS, scenes, "Two", 19, 30) == []
    assert boundaries(SPANS, scenes, "One", 2, 8) == []
    assert boundaries(SPANS, scenes, "One", 11, 17) == []
    assert boundaries(SPANS, {}, "One", 1, 30) == []


def test_a_jump_between_still_cameras_is_a_cut():
    assert is_jump((2.0, 0.0, 0.0), STILL, STILL)
    assert is_jump((0.0, math.radians(20), 0.0), STILL, STILL)
    assert is_jump((0.0, 0.0, 0.3), STILL, STILL)


def test_a_jump_between_moving_cameras_is_a_cut():
    assert is_jump((3.0, 0.0, 0.0), (0.1, 0.0, 0.0), (0.2, 0.0, 0.0))


def test_a_camera_running_on_is_not_a_cut():
    assert not is_jump((0.3, 0.01, 0.0), (0.28, 0.01, 0.0), (0.31, 0.01, 0.0))
    assert not is_jump((0.2, 0.0, 0.0), STILL, (0.2, 0.0, 0.0))  # starts moving at the boundary
    assert not is_jump((0.2, 0.0, 0.0), (0.2, 0.0, 0.0), STILL)  # stops at it


def test_float_noise_is_not_a_cut():
    assert not is_jump((1e-5, 1e-5, 1e-5), STILL, STILL)
    assert not is_jump(STILL, None, None)


def test_a_one_frame_neighbour_has_no_step_to_compare():
    assert is_jump((2.0, 0.0, 0.0), STILL, None)
    assert is_jump((2.0, 0.0, 0.0), None, None)
