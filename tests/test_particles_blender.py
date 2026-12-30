from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


@pytest.mark.blender
def test_particles_in_blender(blender_run):
    result = blender_run(HERE / "blender" / "test_particles.py", timeout=900)
    assert result.returncode == 0, result.stdout + result.stderr
    for name in (
        "test_a_frame_reached_by_jumping_equals_it_reached_in_order",
        "test_no_drop_below_the_ground_or_under_a_blocker_and_splashes_start_on_top",
        "test_no_visible_instance_jumps_and_every_jump_is_hidden_two_frames_each_side",
        "test_real_sizes_hold_in_centimetre_scenes_and_scaled_models",
        "test_bad_arguments_say_what_and_build_nothing",
    ):
        assert f"PASS {name}" in result.stdout
