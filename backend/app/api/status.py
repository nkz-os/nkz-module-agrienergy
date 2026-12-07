"""Tracker status, signal sources, and algorithm presets."""

import logging
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from nkz_platform_sdk.device_measurement import read_device_measurement

from app.api.deps import orion_dep
from app.middleware import get_tenant_id
from app.engines.algorithm_engine import AlgorithmEngine
from app.models import (
    CropShade,
    OrientationStatus,
    PowerStatus,
    SignalMappingItem,
    SignalSource,
    SignalSourceAttribute,
    SignalSourcesResponse,
    TrackerStatusResponse,
    WouldSend,
)
from app.services.ngsi_helpers import (
    entity_name,
    get_control_status_from_tracker,
    get_float_attr,
    numeric_attributes_from_entity,
    tracker_parcel_urn,
)
from app.services.orion import get_entity_or_none
from app.services.water_stress_reader import fetch_crop_health_state
from app.services.signal_resolver import parse_signal_mapping, resolve_signal_mapping
from app.engines.shadow_engine import ShadowEngine
from app.services.tracker_evaluator import TrackerLocationError, compute_tracker_target
from app.services.tracker_geometry import tracker_angle
from app.services import solar_model as sm

logger = logging.getLogger(__name__)

router = APIRouter(tags=["AgriEnergy Orchestrator"])

DEFAULT_SIGNAL_ENTITY_TYPES = ("WeatherObserved", "DeviceMeasurement", "AgriSensor")
DEVICE_MEASUREMENT = "DeviceMeasurement"
# The reading of a DeviceMeasurement is its numValue; a mapping points at that attribute.
DEVICE_MEASUREMENT_VALUE_ATTR = "numValue"
QUERY_PAGE = 1000
# Irradiance used when no source is mapped for it; the same defaults as /notify.
DEFAULT_IRRADIANCE = {"weather.ghi": 800.0, "weather.dni": 600.0, "weather.dhi": 200.0}


@router.get("/status", response_model=TrackerStatusResponse)
async def get_tracker_status(
    tracker_id: str = Query(..., description="AgriEnergyTracker entity ID"),
    orion=Depends(orion_dep),
    tenant_id: str = Depends(get_tenant_id),
):
    """Instant values for a tracker: orientation, power, mapped sensors."""
    try:
        tracker = await get_entity_or_none(orion, tracker_id)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Context Broker unavailable") from exc
    if tracker is None:
        raise HTTPException(status_code=404, detail="Tracker not found")

    park = None
    park_id = sm.park_of(tracker) if sm.is_type(tracker, (sm.TRACKER,)) else None
    if park_id:
        try:
            park = await get_entity_or_none(orion, park_id)
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail="Context Broker unavailable") from exc
    # A SolarTracker takes its signal mapping and algorithm from its park.
    settings_source = sm.evaluation_view(tracker, park, None)
    mapping_list = parse_signal_mapping(settings_source)
    resolution = await resolve_signal_mapping(orion, mapping_list)
    measured_angle = resolution.values.get(sm.ANGLE_KEY)
    tracker_view = sm.evaluation_view(tracker, park, measured_angle)

    tilt = get_float_attr(tracker_view, "tilt", 0.0)
    azimuth = get_float_attr(tracker_view, "azimuth", 180.0)
    measured_w = get_float_attr(tracker, "powerW") or get_float_attr(tracker, "measuredPowerW")
    if measured_w == 0.0:
        measured_w = None
    expected_w = get_float_attr(tracker, "expectedPowerW")
    if expected_w == 0.0:
        expected_w = None

    control_status = "degraded" if resolution.missing_required else get_control_status_from_tracker(tracker)
    signal_mapping = [SignalMappingItem(**m) for m in mapping_list] if mapping_list else None

    active_algorithm_id = None
    algo_attr = tracker_view.get("activeAlgorithm", {}).get("value")
    if isinstance(algo_attr, dict) and set(algo_attr.keys()) <= {"id"} and algo_attr.get("id"):
        active_algorithm_id = algo_attr["id"]

    crop_shade = None
    parcel_urn = tracker_parcel_urn(tracker)
    if parcel_urn:
        state = await fetch_crop_health_state(orion, tenant_id, parcel_urn)
        if state and state.shade_fraction is not None and state.shade_observed_at is not None:
            crop_shade = CropShade(
                fraction=state.shade_fraction,
                observed_at=state.shade_observed_at.astimezone(timezone.utc).isoformat(),
            )

    would_send = await _would_send(orion, tenant_id, tracker_view, resolution.values)

    return TrackerStatusResponse(
        tracker_id=tracker_id,
        orientation=OrientationStatus(tilt=tilt, azimuth=azimuth),
        power=PowerStatus(measured_w=measured_w, expected_w=expected_w or None),
        storage=None,
        sensors=resolution.values,
        signal_mapping=signal_mapping,
        active_algorithm_id=active_algorithm_id,
        control_status=control_status,
        signal_faults=resolution.missing_required,
        crop_shade=crop_shade,
        would_send=would_send,
        park_id=park_id,
        axis_azimuth=sm.axis_azimuth(tracker),
        measured_angle=measured_angle,
        sensor_units=resolution.units,
        timestamp=datetime.utcnow().isoformat() + "Z",
    )


async def _would_send(orion, tenant_id: str, tracker: dict, mapped: dict) -> WouldSend:
    """What the active algorithm would send now. Reads only; nothing is written or sent."""
    assumed = [key for key in DEFAULT_IRRADIANCE if key not in mapped]
    axis = sm.axis_azimuth(tracker) if sm.is_type(tracker, (sm.TRACKER,)) else None
    if axis is not None and sm.ANGLE_KEY not in mapped:
        assumed.append(sm.ANGLE_KEY)  # no measured angle: the panel is taken as horizontal
    try:
        target = await compute_tracker_target(
            orion, ShadowEngine(), tenant_id, tracker,
            DEFAULT_IRRADIANCE["weather.ghi"], DEFAULT_IRRADIANCE["weather.dni"],
            DEFAULT_IRRADIANCE["weather.dhi"],
        )
    except TrackerLocationError:
        return WouldSend(assumed_inputs=assumed, error="tracker_without_location")
    except Exception:
        logger.exception("would_send: evaluation failed for %s (tenant=%s)", tracker.get("id"), tenant_id)
        return WouldSend(assumed_inputs=assumed, error="evaluation_failed")
    return WouldSend(
        angle=(tracker_angle(target.target_tilt, target.target_azimuth, axis) if axis is not None else None),
        tilt=target.target_tilt,
        azimuth=target.target_azimuth,
        control_status=target.control_status,
        assumed_inputs=assumed,
    )


async def _query_all(orion, entity_type: str) -> list[dict]:
    """Every entity of a type, page by page."""
    out: list[dict] = []
    offset = 0
    while True:
        page = list(await orion.query_entities(type=entity_type, limit=QUERY_PAGE, offset=offset))
        out += page
        if len(page) < QUERY_PAGE:
            return out
        offset += QUERY_PAGE


def _device_measurement_source(entity: dict, device_names: dict) -> SignalSource | None:
    """One logger channel as a signal source: «device · channel», its unit and last reading.

    Read through the SDK, so the legacy and the SDM shape give the same channel. A
    reading that is not a number (textValue) cannot feed the algorithm and is skipped.
    """
    reading = read_device_measurement(entity)
    try:
        value = float(reading.value)
    except (TypeError, ValueError):
        return None
    channel = reading.channel or entity["id"].rsplit(":", 1)[-1]
    device = device_names.get(reading.device_id) or reading.device_id or ""
    observed = entity.get(DEVICE_MEASUREMENT_VALUE_ATTR)
    observed_at = observed.get("observedAt") if isinstance(observed, dict) else None
    return SignalSource(
        entity_id=entity["id"],
        entity_name=f"{device} · {channel}" if device else channel,
        type=DEVICE_MEASUREMENT,
        device_id=reading.device_id,
        channel=channel,
        attributes=[
            SignalSourceAttribute(
                name=DEVICE_MEASUREMENT_VALUE_ATTR,
                last_value=value,
                unit_code=reading.unit_code,
                observed_at=observed_at or reading.date_observed,
            )
        ],
    )


@router.get("/signal-sources", response_model=SignalSourcesResponse)
async def get_signal_sources(
    orion=Depends(orion_dep),
    entity_types: str = Query(
        default=",".join(DEFAULT_SIGNAL_ENTITY_TYPES),
        description="Comma-separated NGSI-LD entity types (e.g. WeatherObserved,DeviceMeasurement)",
    ),
):
    """Entities usable as signal sources for algorithm context (UI dropdowns)."""
    types_list = [t.strip() for t in entity_types.split(",") if t.strip()]
    if not types_list:
        types_list = list(DEFAULT_SIGNAL_ENTITY_TYPES)
    sources: list[SignalSource] = []
    try:
        entities_by_type: list[tuple[str, list[dict]]] = [
            (etype, await _query_all(orion, etype)) for etype in types_list
        ]
        device_names = (
            {d.get("id"): entity_name(d) for d in await _query_all(orion, "Device")}
            if DEVICE_MEASUREMENT in types_list
            else {}
        )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Context Broker unavailable") from exc
    for etype, entities in entities_by_type:
        for entity in entities:
            eid = entity.get("id")
            if not eid:
                continue
            if etype == DEVICE_MEASUREMENT:
                source = _device_measurement_source(entity, device_names)
                if source is not None:
                    sources.append(source)
                continue
            attrs = numeric_attributes_from_entity(entity)
            if not attrs:
                continue
            sources.append(
                SignalSource(
                    entity_id=eid,
                    entity_name=entity_name(entity),
                    type=etype,
                    attributes=[SignalSourceAttribute(name=a, last_value=v) for a, v in attrs],
                )
            )
    return SignalSourcesResponse(sources=sources)


@router.get("/algorithms")
async def get_algorithms():
    """Built-in algorithm presets (id, name, logic) for frontend selector."""
    return {"algorithms": AlgorithmEngine.builtin_algorithms()}
