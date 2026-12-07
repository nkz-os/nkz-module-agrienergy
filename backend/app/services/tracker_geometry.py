"""Single-axis tracker angle <-> panel orientation (contract §5c).

A SolarTracker stores the angle as its controller reads it (signed) plus `axisAzimuth`,
the azimuth of its rotation axis in degrees clockwise from north. The engines work with
a panel tilt (>= 0) and the azimuth the panel faces.

    tilt = |angle|
    facing = axisAzimuth + 90 when angle < 0, axisAzimuth - 90 when angle > 0 (mod 360)

So with an east-west axis (90) a negative angle faces south (180); with a north-south
axis (0) a negative angle faces east (90).
"""

from __future__ import annotations


def _wrap(deg: float) -> float:
    return deg % 360.0


def _distance(a: float, b: float) -> float:
    return abs((a - b + 180.0) % 360.0 - 180.0)


def panel_orientation(angle: float, axis_azimuth: float) -> tuple[float, float]:
    """(tilt >= 0, facing azimuth) of a panel at `angle` on an axis at `axis_azimuth`."""
    if angle == 0:
        return 0.0, _wrap(axis_azimuth + 90.0)
    facing = axis_azimuth + 90.0 if angle < 0 else axis_azimuth - 90.0
    return abs(float(angle)), _wrap(facing)


def tracker_angle(tilt: float, facing_azimuth: float, axis_azimuth: float) -> float:
    """Signed controller angle for a panel orientation, projected on the tracker's axis.

    A negative tilt means the opposite facing. The facing is snapped to the nearer of the
    two sides the axis allows; a single-axis tracker cannot face along its axis.
    """
    if tilt < 0:
        tilt, facing_azimuth = -tilt, facing_azimuth + 180.0
    if tilt == 0:
        return 0.0
    negative_side = _wrap(axis_azimuth + 90.0)
    return -float(tilt) if _distance(facing_azimuth, negative_side) <= 90.0 else float(tilt)
