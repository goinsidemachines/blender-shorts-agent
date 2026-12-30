from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


@pytest.mark.blender
def test_wear_renders_in_blender(blender_run):
    result = blender_run(HERE / "blender" / "test_wear_render.py", timeout=900)
    assert result.returncode == 0, result.stdout + result.stderr
    for name in (
        "test_worn_differs_from_clean_in_both_engines",
        "test_a_stain_darkens_under_its_source_and_not_above_it",
        "test_turning_the_object_with_camera_and_lights_gives_the_same_picture",
    ):
        assert f"PASS {name}" in result.stdout
