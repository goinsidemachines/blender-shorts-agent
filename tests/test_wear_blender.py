from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


@pytest.mark.blender
def test_wear_in_blender(blender_run):
    result = blender_run(HERE / "blender" / "test_wear.py", timeout=900)
    assert result.returncode == 0, result.stdout + result.stderr
    for name in (
        "test_amount_zero_changes_nothing_and_removes_earlier_wear",
        "test_add_and_remove_leave_the_same_nodes_links_and_values",
        "test_linked_roughness_texture_and_normal_map_are_kept",
        "test_scaled_objects_and_centimetre_scenes_keep_real_sizes",
        "test_up_and_down_follow_an_object_turned_90_degrees",
        "test_restyle_realistic_toon_realistic_brings_the_wear_back",
        "test_bad_arguments_raise_and_change_nothing",
    ):
        assert f"PASS {name}" in result.stdout
