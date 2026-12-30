from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


@pytest.mark.blender
def test_particles_render_in_blender(blender_run):
    result = blender_run(HERE / "blender" / "test_particles_render.py", timeout=900)
    assert result.returncode == 0, result.stdout + result.stderr
    for name in (
        "test_six_frames_all_differ_in_eevee",
        "test_frame_40_alone_equals_frame_40_in_a_run_in_both_engines",
        "test_steam_before_its_span_is_the_same_as_no_steam",
    ):
        assert f"PASS {name}" in result.stdout
