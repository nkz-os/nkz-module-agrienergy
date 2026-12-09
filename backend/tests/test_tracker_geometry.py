"""Angle rule of the contract (§5c), checked against the owner's table of 1-12."""

import pytest

from app.services.tracker_geometry import panel_orientation, tracker_angle


@pytest.mark.parametrize("angle,axis,expected", [
    (-55, 90, (55, 180)),   # east-west axis: -55 = south
    (55, 90, (55, 0)),      # +55 = north
    (-55, 0, (55, 90)),     # north-south axis: -55 = east
    (55, 0, (55, 270)),     # +55 = west
    (0, 90, (0, 180)),
])
def test_panel_orientation_matches_owner_table(angle, axis, expected):
    assert panel_orientation(angle, axis) == pytest.approx(expected)


@pytest.mark.parametrize("angle", [-55, -30, -1, 0, 1, 30, 55])
@pytest.mark.parametrize("axis", [0, 90, 45])
def test_round_trip(angle, axis):
    tilt, facing = panel_orientation(angle, axis)
    assert tracker_angle(tilt, facing, axis) == pytest.approx(angle)


def test_negative_tilt_means_opposite_facing():
    # module convention: tilt -30 facing north == tilt 30 facing south
    assert tracker_angle(-30, 0, 90) == tracker_angle(30, 180, 90) == -30


def test_facing_snaps_to_the_nearer_side():
    assert tracker_angle(30, 200, 90) == -30   # 200 is nearer south (180)
    assert tracker_angle(30, 350, 90) == 30    # nearer north
