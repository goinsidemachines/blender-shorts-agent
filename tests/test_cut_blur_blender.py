from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


@pytest.mark.blender
def test_cut_blur_in_blender(blender_run):
    result = blender_run(HERE / "blender" / "test_cut_blur.py", timeout=900)
    assert result.returncode == 0, result.stdout + result.stderr
    for name in (
        "test_the_frames_beside_a_cut_are_as_sharp_as_still_frames",
        "test_the_scene_is_rendered_on_the_cpu_and_the_blur_is_real",
        "test_a_one_take_boundary_renders_in_one_call",
        "test_no_stamp_or_a_neighbour_in_another_scene_renders_in_one_call",
        "test_blur_off_renders_in_one_call",
        "test_a_one_frame_shot_between_cuts_has_no_blur",
        "test_the_users_blur_settings_come_back",
        "test_resume_keeps_frames_and_calls_on_start_once",
    ):
        assert f"PASS {name}" in result.stdout
