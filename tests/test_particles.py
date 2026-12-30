"""The pure parts of bsa.blender.particles: argument checks, counts, speeds. No Blender needed."""

import math

import pytest

from bsa.blender import particles as p


def test_counts_follow_density_and_box():
    assert p.dust_count((1.6, 1.0, 1.2), 1500) == 2880
    assert p.dust_count((3.2, 1.0, 1.2), 1500) == 5760
    with pytest.raises(ValueError, match="density"):
        p.dust_count((0.01, 0.01, 0.01), 1)


def test_instance_limit_says_how_to_lower():
    with pytest.raises(ValueError, match="200,000.*lower density"):
        p.dust_count((10, 10, 10), 1500)
    with pytest.raises(ValueError, match="200,000.*rate"):
        p.rain_count(100, 3.6, 5.0, 30, splashes=True)
    assert p.rain_count(1, 3.6, 1.0, 30, splashes=True) > 0


def test_rain_count_keeps_the_trials_drops_in_the_air():
    n = p.rain_count(22.0, 3.6, 1.0, 30, splashes=True)
    assert abs(n * p.air_fraction(3.6, 30) - 4200) <= 1
    assert p.rain_count(44.0, 3.6, 1.0, 30, True) == pytest.approx(2 * n, abs=1)
    assert p.rain_count(22.0, 3.6, 0.5, 30, True) == pytest.approx(n / 2, abs=1)
    assert 0 < p.air_fraction(0.5, 30) < p.air_fraction(3.6, 30) < 1


def test_drops_are_mostly_small_and_bigger_fall_faster():
    sizes = [p.drop_diameter(i / 100) for i in range(101)]
    assert sizes[0] == pytest.approx(0.9) and sizes[-1] == pytest.approx(3.2)
    assert sizes[50] < 1.3
    assert p.fall_speed(0.9) == pytest.approx(9.65 - 10.3 * math.exp(-0.54))
    assert p.fall_speed(3.2) > p.fall_speed(1.0) > 0


def test_real_sizes_hold_across_units():
    assert p.units_per_metre(1.0, 0.01) == pytest.approx(100.0)
    assert p.units_per_metre(10.0, 1.0) == pytest.approx(10.0)


@pytest.mark.parametrize("bad", [None, "1", True, float("nan"), float("inf"), -1.0])
def test_bad_numbers_name_the_argument(bad):
    with pytest.raises(ValueError, match="density="):
        p._number("density", bad, 0.0)


def test_box_and_spans():
    assert p.check_box(((0, 0, 0), (1, 1, 1))) == ((0.0, 0.0, 0.0), (1.0, 1.0, 1.0))
    for bad in (None, 3, ((0, 0, 0),), ((0, 0, 0), (1, 1, 0)), ((0, 0), (1, 1)), ((0, 0, 0), (1, "a", 1))):
        with pytest.raises(ValueError, match="box"):
            p.check_box(bad)
    assert p.check_spans(None) is None
    assert p.check_spans([(1, None), [5, 9]]) == [(1.0, None), (5.0, 9.0)]
    for bad in ([], 5, "ab", [(5, 4)], [(None, 4)], [(1, 2, 3)], [(float("nan"), None)]):
        with pytest.raises(ValueError, match="spans"):
            p.check_spans(bad)
