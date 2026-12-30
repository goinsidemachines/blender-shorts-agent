"""The width test of test_cut_blur.py with EEVEE (needs the graphics card)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_cut_blur as cut  # the folder above is not a package


def test_eevee_frames_beside_a_cut_are_as_sharp_as_still_frames():
    cut.check_widths("eevee")
