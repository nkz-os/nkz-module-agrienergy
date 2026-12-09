"""The module's entities in Smart Data Models terms (dataModel.GreenEnergy).

- Solar park: `GreenEnergyGenerator` with `generationSources: ["solar"]`. It carries the
  park-wide settings: `signalMapping` and `activeAlgorithm` (nkz terms).
- Tracker: `SolarTracker`, one entity per tracker (Point), linked to its park with
  `refGreenEnergyGenerator` (official GreenEnergy relationship) and to its parcel with
  `hasAgriParcel`. Static data: `axisAzimuth`, `clearanceHeight` (nkz), `panelLength`
  (official), `panelDimension`, `NominalPower` (PhotovoltaicDevice terms).
- Fixed PV installation: `PhotovoltaicDevice`.

Live values (angle, wind, temperature, production) are never stored here: they are
DeviceMeasurement readings that the park's `signalMapping` points at.

The old own types are read during the change (Expand and Contract) and never written.
"""

from __future__ import annotations

import uuid
from typing import Optional

from app.services.orion import prop, rel
from app.services.tracker_geometry import panel_orientation

PARK = "GreenEnergyGenerator"
TRACKER = "SolarTracker"
PV_DEVICE = "PhotovoltaicDevice"
LEGACY_PARK = "AgriSolarPark"
LEGACY_TRACKER = "AgriEnergyTracker"
LEGACY_PV = "PhotovoltaicInstallation"

TRACKER_TYPES = (TRACKER, LEGACY_TRACKER)
PARK_TYPES = (PARK, LEGACY_PARK)
PV_TYPES = (PV_DEVICE, LEGACY_PV)

# SolarTracker.deviceCategory is required; SCU (solar control unit) is one of its three
# schema values and the one for a tracker's control unit.
TRACKER_DEVICE_CATEGORY = "SCU"
SOLAR_SOURCE = "solar"
# Context key of the measured tracker angle (signed, as the controller reads it).
ANGLE_KEY = "tracker.angle"


def is_type(entity: Optional[dict], types: tuple[str, ...]) -> bool:
    return bool(entity) and entity.get("type") in types


def _value(entity: dict, key: str):
    attr = entity.get(key)
    if isinstance(attr, dict):
        return attr.get("object", attr.get("value"))
    return attr


def _float(entity: dict, key: str) -> Optional[float]:
    try:
        v = _value(entity, key)
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def park_of(tracker: dict) -> Optional[str]:
    """URN of the tracker's park (refGreenEnergyGenerator), or None."""
    target = _value(tracker, "refGreenEnergyGenerator")
    return target if isinstance(target, str) and target else None


def axis_azimuth(tracker: dict) -> Optional[float]:
    return _float(tracker, "axisAzimuth")


def new_park_id() -> str:
    return f"urn:ngsi-ld:{PARK}:{uuid.uuid4().hex}"


def new_tracker_id() -> str:
    return f"urn:ngsi-ld:{TRACKER}:{uuid.uuid4().hex}"


def build_park(entity_id: str, name: str, parcel_urn: str) -> dict:
    return {
        "id": entity_id,
        "type": PARK,
        "name": prop(name),
        "generationSources": prop([SOLAR_SOURCE]),
        "hasAgriParcel": rel(parcel_urn),
    }


def build_tracker(
    entity_id: str,
    *,
    name: str,
    lon: float,
    lat: float,
    park_id: str,
    parcel_urn: Optional[str],
    axis_azimuth_deg: Optional[float],
    panel_length: Optional[float] = None,
    panel_width: Optional[float] = None,
    nominal_power: Optional[float] = None,
    clearance_height: Optional[float] = None,
) -> dict:
    """A SolarTracker with only the values the user gave: nothing is defaulted."""
    entity = {
        "id": entity_id,
        "type": TRACKER,
        "name": prop(name),
        "deviceCategory": prop(TRACKER_DEVICE_CATEGORY),
        "location": {"type": "GeoProperty", "value": {"type": "Point", "coordinates": [lon, lat]}},
        "refGreenEnergyGenerator": rel(park_id),
    }
    if parcel_urn:
        entity["hasAgriParcel"] = rel(parcel_urn)
    if axis_azimuth_deg is not None:
        entity["axisAzimuth"] = prop(axis_azimuth_deg)
    if panel_length is not None:
        entity["panelLength"] = prop(panel_length)
    if panel_width is not None:
        entity["panelDimension"] = prop({"width": panel_width, **({"length": panel_length} if panel_length is not None else {})})
    if nominal_power is not None:
        entity["NominalPower"] = prop(nominal_power)
    if clearance_height is not None:
        entity["clearanceHeight"] = prop(clearance_height)
    return entity


def evaluation_view(tracker: dict, park: Optional[dict], measured_angle: Optional[float]) -> dict:
    """The tracker as the evaluator reads it, for a SolarTracker.

    The park lends `signalMapping` and `activeAlgorithm`. The current orientation is
    the measured angle on the tracker's axis (contract §5c); without a measured angle the
    panel is taken as horizontal. The azimuth is locked to the axis (single-axis tracker).
    An old-type entity is returned unchanged.
    """
    if not is_type(tracker, (TRACKER,)):
        return tracker
    view = dict(tracker)
    if park:
        for key in ("signalMapping", "activeAlgorithm"):
            if key in park:
                view[key] = park[key]
    axis = axis_azimuth(tracker)
    if axis is not None:
        tilt, facing = panel_orientation(measured_angle or 0.0, axis)
        # The evaluator's tilt is signed in its own convention: positive faces `azimuth`.
        view["tilt"] = prop(tilt)
        view["azimuth"] = prop(facing)
        view["rotationAxis"] = prop("single_axis")
    dim = _value(tracker, "panelDimension")
    if isinstance(dim, dict) and dim.get("width") is not None:
        view.setdefault("panelWidth", prop(dim["width"]))
    return view
