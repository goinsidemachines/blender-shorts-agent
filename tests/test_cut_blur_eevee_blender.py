from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


@pytest.mark.blender
def test_cut_blur_eevee_in_blender(blender_run):
    result = blender_run(HERE / "blender" / "test_cut_blur_eevee.py", timeout=900)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PASS test_eevee_frames_beside_a_cut_are_as_sharp_as_still_frames" in result.stdout
