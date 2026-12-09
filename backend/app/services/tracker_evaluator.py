"""Tracker evaluation: context -> algorithm -> target orientation, and (opt-in) actuation.

`compute_tracker_target` only reads; `actuate_tracker` is the only code that writes the
orientation to the broker or sends a command. `evaluate_and_actuate_tracker` calls the
second one only when AGRIENERGY_TRACKER_ACTUATION is on; it is off by default, so a
tracker is never moved or overwritten unless an operator turns actuation on.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone

from shapely.geometry import shape

from app.engines.algorithm_engine import AlgorithmEngine
from app.engines.elevation import ElevationService
from app.engines.pv_engine import PVEngine, PVSpec
from app.services.device_command_client import DeviceCommandClient
from app.services.mpc_context import enrich_mpc_context
from app.services.ngsi_helpers import tracker_parcel_urn
from app.services.orion import get_entity_or_none, prop, resolve_device_ref
from app.config import get_settings
from app.services.water_stress_reader import fetch_crop_health_state, gate_biology
from app.services.signal_resolver import (
    context_from_flat_sensors,
    forced_stow_orientation,
    parse_signal_mapping,
    resolve_signal_mapping,
)

logger = logging.getLogger(__name__)

# Idempotence guard: skip writes when orientation is within tolerance.
TILT_TOLERANCE_DEG = 0.01


ACTUATION_ENV = "AGRIENERGY_TRACKER_ACTUATION"


def actuation_enabled() -> bool:
    """True only when the operator turned actuation on; off when unset (fail-safe)."""
    return os.getenv(ACTUATION_ENV, "").strip().lower() in ("1", "true", "yes", "on")


class TrackerLocationError(ValueError):
    """The tracker has no usable location: no position can be computed for it."""


def tracker_lat_lon(location) -> tuple[float, float]:
    """(lat, lon) of a tracker location: Point, first MultiPoint, or Polygon centroid.

    Accepts the NGSI-LD GeoProperty or its GeoJSON value. There is no default
    position: a missing or malformed location raises TrackerLocationError.
    """
    value = location.get("value") if isinstance(location, dict) and "value" in location else location
    if not isinstance(value, dict):
        raise TrackerLocationError("location missing")
    kind = value.get("type")
    coords = value.get("coordinates")
    try:
        if kind == "Point":
            lon, lat = coords[0], coords[1]
        elif kind == "MultiPoint":
            lon, lat = coords[0][0], coords[0][1]
        elif kind in ("Polygon", "MultiPolygon"):
            geom = shape(value)
            if geom.is_empty:
                raise TrackerLocationError(f"empty {kind}")
            centroid = geom.centroid
            lon, lat = centroid.x, centroid.y
        else:
            raise TrackerLocationError(f"unsupported location type {kind!r}")
        return float(lat), float(lon)
    except TrackerLocationError:
        raise
    except (TypeError, IndexError, KeyError, ValueError, AttributeError) as exc:
        raise TrackerLocationError(f"malformed {kind} location") from exc


@dataclass(frozen=True)
class TrackerTarget:
    """Result of one evaluation. Nothing in it has been written anywhere."""

    tracker_id: str
    current_tilt: float
    current_azimuth: float
    target_tilt: float
    target_azimuth: float
    control_status: str  # ok | degraded

    @property
    def unchanged(self) -> bool:
        return (
            abs(self.target_tilt - self.current_tilt) <= TILT_TOLERANCE_DEG
            and angular_distance_deg(self.target_azimuth, self.current_azimuth) <= TILT_TOLERANCE_DEG
        )


def angular_distance_deg(a: float, b: float) -> float:
    """Shortest angular distance in degrees (wraps at 360)."""
    return abs((a - b + 180.0) % 360.0 - 180.0)


async def compute_tracker_target(
    orion,
    shadow_engine,
    tenant_id: str,
    tracker: dict,
    ghi: float,
    dni: float,
    dhi: float,
) -> TrackerTarget:
    """Orientation the active algorithm asks for. Reads only: writes nothing, sends nothing.

    Raises on corrupt input (TrackerLocationError for a missing or malformed location)
    so the caller can isolate the failure per tracker.
    """
    tracker_id = tracker.get("id")
    parcel_id = tracker.get("hasAgriParcel", {}).get("object", "urn:ngsi-ld:AgriParcel:Default")

    _dim = tracker.get("panelDimension", {}).get("value", {})
    p_width = float(
        tracker.get("panelWidth", {}).get("value")
        or _dim.get("width")
        or tracker.get("width", {}).get("value", 2.0)
    )
    p_length = float(
        tracker.get("panelLength", {}).get("value")
        or _dim.get("length")
        or tracker.get("length", {}).get("value", 4.0)
    )
    p_height = float(
        tracker.get("panelHeight", {}).get("value")
        or tracker.get("clearanceHeight", {}).get("value", 2.0)
    )
    p_cap = float(
        tracker.get("NominalPower", {}).get("value", 0)
        or tracker.get("capacityW", {}).get("value", 500.0)
    )
    p_tilt = float(tracker.get("tilt", {}).get("value", 0.0))
    p_azimuth = float(tracker.get("azimuth", {}).get("value", 180.0))
    if not p_tilt and not tracker.get("tilt"):
        _mr = tracker.get("modelRotation", {}).get("value", [0, 0, 0]) or [0, 0, 0]
        if isinstance(_mr, list) and len(_mr) >= 2:
            p_azimuth = float(_mr[0]) if float(_mr[0]) != 0 or not p_azimuth else p_azimuth
            p_tilt = -float(_mr[1])

    lat, lon = tracker_lat_lon(tracker.get("location"))

    parcel_slope = 0.0
    parcel_aspect = 180.0
    try:
        parcel = await get_entity_or_none(orion, parcel_id)
        if parcel:
            parcel_slope = float(parcel.get("slope", {}).get("value", 0.0))
            parcel_aspect = float(parcel.get("aspect", {}).get("value", 180.0))
    except Exception:
        pass

    context = {"weather": {"ghi": ghi, "dni": dni}, "tracker": {"tilt": p_tilt, "azimuth": p_azimuth}}
    mapping_list = parse_signal_mapping(tracker)
    signal_resolution = await resolve_signal_mapping(orion, mapping_list)
    forced_stow = bool(signal_resolution.missing_required)
    control_status = "degraded" if forced_stow else "ok"
    if signal_resolution.values:
        nested = context_from_flat_sensors(signal_resolution.values)
        for group, data in nested.items():
            if isinstance(data, dict):
                context.setdefault(group, {}).update(data)
            else:
                context[group] = data
        ghi = context.get("weather", {}).get("ghi", ghi)
        dni = context.get("weather", {}).get("dni", dni)
        dhi = context.get("weather", {}).get("dhi", dhi)
    if forced_stow:
        context["control"] = {
            "degraded": True,
            "missing_required": signal_resolution.missing_required,
        }
        logger.warning(
            "Tracker %s: required signals missing %s -> storm stow tilt=0 (tenant=%s)",
            tracker_id, signal_resolution.missing_required, tenant_id,
        )
    else:
        try:
            await enrich_mpc_context(
                context,
                tracker,
                tenant_id,
                lat,
                lon,
                p_tilt,
                p_azimuth,
                ghi,
                dni,
                dhi,
                p_cap,
                p_width * p_length,
            )
        except Exception:
            logger.debug("MPC context enrichment failed for %s", tracker_id, exc_info=True)

    _loc_val = tracker.get("location", {}).get("value", {})
    is_multipoint = _loc_val.get("type") == "MultiPoint" and _loc_val.get("coordinates")
    panel_positions: list = []
    if is_multipoint:
        panel_positions = [(c[0], c[1]) for c in _loc_val["coordinates"]]
        elevation_svc = ElevationService(tenant_id=tenant_id)
        elevations = await elevation_svc.get_elevations(panel_positions, parcel_id=parcel_id)
    else:
        elevations = None

    pv_engine = PVEngine(lat, lon)
    sim_time = datetime.utcnow()
    pv_current = pv_engine.calculate_expected_power(
        sim_time,
        PVSpec(tilt=p_tilt, azimuth=p_azimuth, capacity_w=p_cap, module_area_m2=p_width * p_length),
        ghi, dni, dhi,
    )
    if is_multipoint:
        shadow_current = shadow_engine.calculate_array_shadow(
            panel_positions=panel_positions,
            panel_width=p_width, panel_length=p_length,
            panel_tilt=p_tilt, panel_azimuth=p_azimuth,
            solar_elevation=pv_current["solar_elevation"],
            solar_azimuth=pv_current["solar_azimuth"],
            clearance_height=p_height,
            terrain_slope=parcel_slope,
            terrain_aspect=parcel_aspect,
            elevations=elevations,
        )
    else:
        shadow_current = shadow_engine.calculate_shadow_polygon(
            panel_width=p_width, panel_length=p_length,
            panel_tilt=p_tilt, panel_azimuth=p_azimuth,
            solar_elevation=pv_current["solar_elevation"],
            solar_azimuth=pv_current["solar_azimuth"],
            clearance_height=p_height,
            terrain_slope=parcel_slope,
            terrain_aspect=parcel_aspect,
        )
    now = datetime.now(timezone.utc)
    biology_parcel = tracker_parcel_urn(tracker)
    state = await fetch_crop_health_state(orion, tenant_id, biology_parcel, now=now)
    biology, reason = gate_biology(
        state, max_age_s=get_settings().water_stress_max_age_s, now=now
    )
    if biology_parcel is None:
        reason = "no_parcel"
    state_fidelity = state.fidelity if state is not None else None
    state_age_s = (
        round((now - state.observed_at).total_seconds())
        if state is not None and state.observed_at is not None
        else None
    )
    logger.info(
        "Tracker %s: biology parcel=%s stress_index=%s reason=%s fidelity=%s age_s=%s",
        tracker_id, biology_parcel, biology.get("stress_index"), reason,
        state_fidelity, state_age_s,
    )
    context["biology"] = biology

    if forced_stow:
        new_target_tilt, new_target_azimuth = forced_stow_orientation(p_azimuth)
    else:
        active_algo = tracker.get("activeAlgorithm", {}).get("value", AlgorithmEngine.default_algorithm())
        algo_result = AlgorithmEngine.evaluate_rule(active_algo, context)
        _rota = tracker.get("rotationAxis")
        rotation_axis = (_rota.get("value") if isinstance(_rota, dict) else _rota) if _rota else None
        if rotation_axis is not None and not isinstance(rotation_axis, str):
            rotation_axis = None
        new_target_tilt, new_target_azimuth = AlgorithmEngine.resolve_orientation(
            algo_result, p_tilt, p_azimuth, rotation_axis
        )

    target = TrackerTarget(
        tracker_id=tracker_id,
        current_tilt=p_tilt,
        current_azimuth=p_azimuth,
        target_tilt=new_target_tilt,
        target_azimuth=new_target_azimuth,
        control_status=control_status,
    )
    if target.unchanged:
        logger.info(
            "Tracker %s: orientation unchanged (tilt=%.2f azimuth=%.2f)",
            tracker_id, p_tilt, p_azimuth,
        )
        return target

    spec = PVSpec(
        tilt=new_target_tilt, azimuth=new_target_azimuth,
        capacity_w=p_cap, module_area_m2=p_width * p_length,
    )
    pv_res = pv_engine.calculate_expected_power(sim_time, spec, ghi, dni, dhi)
    if is_multipoint:
        shadow_res = shadow_engine.calculate_array_shadow(
            panel_positions=panel_positions,
            panel_width=p_width, panel_length=p_length,
            panel_tilt=new_target_tilt, panel_azimuth=new_target_azimuth,
            solar_elevation=pv_res["solar_elevation"],
            solar_azimuth=pv_res["solar_azimuth"],
            clearance_height=p_height,
            terrain_slope=parcel_slope,
            terrain_aspect=parcel_aspect,
            elevations=elevations,
        )
    else:
        shadow_res = shadow_engine.calculate_shadow_polygon(
            panel_width=p_width, panel_length=p_length,
            panel_tilt=new_target_tilt, panel_azimuth=new_target_azimuth,
            solar_elevation=pv_res["solar_elevation"],
            solar_azimuth=pv_res["solar_azimuth"],
            clearance_height=p_height,
            terrain_slope=parcel_slope,
            terrain_aspect=parcel_aspect,
        )
    stress_index = (context.get("biology") or {}).get("stress_index") or 0.0
    logger.info(
        "Tracker %s: target tilt=%.1f azimuth=%.1f -> shadow=%.2fm2 stress=%.2f",
        tracker_id, new_target_tilt, new_target_azimuth, shadow_res["area_m2"], stress_index,
    )

    return target


async def actuate_tracker(orion, tenant_id: str, tracker: dict, target: TrackerTarget) -> None:
    """Write the target orientation and, with a linked device, send the command."""
    tracker_id = target.tracker_id
    new_target_tilt, new_target_azimuth = target.target_tilt, target.target_azimuth
    control_status = target.control_status
    intent_attrs = {
        "targetTilt": prop(new_target_tilt),
        "targetAzimuth": prop(new_target_azimuth),
        "controlStatus": prop(control_status),
    }
    state_attrs = {
        "tilt": prop(new_target_tilt),
        "azimuth": prop(new_target_azimuth),
        "modelRotation": prop([new_target_azimuth, -new_target_tilt, 0.0]),
        "controlStatus": prop(control_status),
    }

    ref_device = resolve_device_ref(tracker)

    if ref_device is None:
        await orion.append_entity_attrs(tracker_id, {**intent_attrs, **state_attrs})
        return

    await orion.append_entity_attrs(tracker_id, intent_attrs)
    device_client = DeviceCommandClient()
    sent = await device_client.send_tracker_command(
        tenant_id, ref_device.strip(), new_target_tilt, new_target_azimuth
    )
    if not sent:
        raise RuntimeError(
            f"MQTT command failed for tracker {tracker_id} (device {ref_device.strip()})"
        )
    await orion.append_entity_attrs(tracker_id, state_attrs)


async def evaluate_and_actuate_tracker(
    orion,
    shadow_engine,
    tenant_id: str,
    tracker: dict,
    ghi: float,
    dni: float,
    dhi: float,
) -> TrackerTarget:
    """Compute the target; actuate only when actuation is on and the target changed."""
    target = await compute_tracker_target(orion, shadow_engine, tenant_id, tracker, ghi, dni, dhi)
    if target.unchanged:
        return target
    if tracker.get("type") == "SolarTracker":
        # Tracker control is a future front: nothing is written or sent for a SolarTracker,
        # whatever the switch says (targetAngle means what the controller targets).
        logger.info(
            "Tracker %s: SolarTracker is never actuated by this module; would set tilt=%.1f azimuth=%.1f",
            target.tracker_id, target.target_tilt, target.target_azimuth,
        )
        return target
    if not actuation_enabled():
        logger.info(
            "Tracker %s: actuation off, would set tilt=%.1f azimuth=%.1f (tenant=%s)",
            target.tracker_id, target.target_tilt, target.target_azimuth, tenant_id,
        )
        return target
    await actuate_tracker(orion, tenant_id, tracker, target)
    return target
