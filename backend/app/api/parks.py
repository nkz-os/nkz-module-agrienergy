"""Solar parks, parcels, and tracker configuration routes."""

import logging
import uuid

import httpx
from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import orion_dep
from app.engines.algorithm_engine import AlgorithmEngine
from app.models import (
    AlgorithmUpdate,
    CreateParkRequest,
    CreateTrackerRequest,
    ParkAxisUpdate,
    UpdateTrackerRequest,
    ParcelItem,
    ParcelsResponse,
    ParkSummary,
    ParksResponse,
    ParkTrackerItem,
    SignalMappingItem,
    SignalMappingUpdate,
)
from app.services.ngsi_helpers import entity_name, ref_agri_parcel_from_entity
from app.services.signal_resolver import parse_signal_mapping
from app.services.orion import get_entity_or_none, prop, rel
from app.services.subscriptions import ensure_subscriptions
from app.services import solar_model as sm

logger = logging.getLogger(__name__)

router = APIRouter(tags=["AgriEnergy Orchestrator"])

QUERY_PAGE = 1000


@router.get("/parcels", response_model=ParcelsResponse)
async def get_parcels(orion=Depends(orion_dep)):
    """List parcels (AgriParcel) for dropdown when creating a solar park."""
    try:
        entities = await orion.query_entities(type="AgriParcel", limit=500)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Context Broker unavailable") from exc
    return ParcelsResponse(
        parcels=[ParcelItem(id=e.get("id", ""), name=entity_name(e)) for e in entities if e.get("id")]
    )


async def _all(orion, entity_type: str) -> list[dict]:
    out: list[dict] = []
    offset = 0
    while True:
        page = list(await orion.query_entities(type=entity_type, limit=QUERY_PAGE, offset=offset))
        out += page
        if len(page) < QUERY_PAGE:
            return out
        offset += QUERY_PAGE


def _broker_down(exc: Exception) -> HTTPException:
    return HTTPException(status_code=502, detail="Context Broker unavailable")


async def _park_or_404(orion, park_id: str) -> dict:
    try:
        park = await get_entity_or_none(orion, park_id)
    except httpx.HTTPError as exc:
        raise _broker_down(exc) from exc
    if not sm.is_type(park, sm.PARK_TYPES):
        raise HTTPException(status_code=404, detail="Park not found")
    return park


async def _trackers_of(orion, park: dict) -> list[dict]:
    """A GreenEnergyGenerator's trackers by refGreenEnergyGenerator; an old park's by parcel."""
    if park.get("type") == sm.PARK:
        return [t for t in await _all(orion, sm.TRACKER) if sm.park_of(t) == park["id"]]
    parcel_urn = ref_agri_parcel_from_entity(park)
    if not parcel_urn:
        return []
    return [t for t in await _all(orion, sm.LEGACY_TRACKER) if ref_agri_parcel_from_entity(t) == parcel_urn]


def _algorithm_summary(park: dict) -> dict:
    """Which preset the park's stored rule is (presets are stored as their resolved logic)."""
    rule = (park.get("activeAlgorithm") or {}).get("value")
    if not rule:
        return {"active_algorithm_id": None, "has_custom_algorithm": False}
    for preset in AlgorithmEngine.builtin_algorithms():
        if preset["logic"] == rule:
            return {"active_algorithm_id": preset["id"], "has_custom_algorithm": False}
    return {"active_algorithm_id": None, "has_custom_algorithm": True}


def _common_axis(trackers: list[dict]) -> float | None:
    axes = {sm.axis_azimuth(t) for t in trackers}
    return axes.pop() if len(axes) == 1 else None


def _tracker_item(t: dict) -> ParkTrackerItem:
    loc = (t.get("location") or {}).get("value") or {}
    coords = loc.get("coordinates") if loc.get("type") == "Point" else None
    dim = (t.get("panelDimension") or {}).get("value") or {}

    def num(key):
        v = (t.get(key) or {}).get("value")
        return float(v) if isinstance(v, (int, float)) else None

    return ParkTrackerItem(
        tracker_id=t.get("id", ""),
        name=entity_name(t),
        lon=coords[0] if coords and len(coords) >= 2 else None,
        lat=coords[1] if coords and len(coords) >= 2 else None,
        axis_azimuth=sm.axis_azimuth(t),
        panel_length=num("panelLength"),
        panel_width=dim.get("width") if isinstance(dim.get("width"), (int, float)) else None,
        nominal_power=num("NominalPower"),
        clearance_height=num("clearanceHeight"),
    )


@router.get("/parks", response_model=ParksResponse)
async def get_parks(orion=Depends(orion_dep)):
    """Solar parks with their trackers (new type by link; old type by parcel)."""
    await ensure_subscriptions(orion.tenant_id)
    try:
        parks_raw = await _all(orion, sm.PARK) + await _all(orion, sm.LEGACY_PARK)
        parks: list[ParkSummary] = []
        for p in parks_raw:
            park_id = p.get("id")
            if not park_id:
                continue
            trackers = await _trackers_of(orion, p)
            parcel_urn = ref_agri_parcel_from_entity(p) or ""
            parcel_name: str | None = None
            if parcel_urn:
                try:
                    parcel_entity = await get_entity_or_none(orion, parcel_urn)
                    if parcel_entity:
                        parcel_name = entity_name(parcel_entity)
                except httpx.HTTPError:
                    logger.debug("Parcel name lookup failed for %s", parcel_urn)
            parks.append(ParkSummary(
                park_id=park_id,
                name=entity_name(p),
                ref_agri_parcel=parcel_urn,
                parcel_name=parcel_name,
                tracker_count=len(trackers),
                tracker_ids=[t["id"] for t in trackers if t.get("id")],
                type=p.get("type"),
                axis_azimuth=_common_axis(trackers),
                signal_mapping=[SignalMappingItem(**m) for m in parse_signal_mapping(p)],
                **_algorithm_summary(p),
            ))
    except httpx.HTTPError as exc:
        raise _broker_down(exc) from exc
    return ParksResponse(parks=parks)


@router.get("/parks/{park_id}/trackers")
async def get_park_trackers(park_id: str, orion=Depends(orion_dep)):
    park = await _park_or_404(orion, park_id)
    try:
        trackers = await _trackers_of(orion, park)
    except httpx.HTTPError as exc:
        raise _broker_down(exc) from exc
    return {"trackers": [_tracker_item(t) for t in trackers]}


@router.post("/parks", status_code=status.HTTP_201_CREATED)
async def create_park(body: CreateParkRequest, orion=Depends(orion_dep)):
    """Create a solar park (GreenEnergyGenerator, source solar) on a parcel."""
    await ensure_subscriptions(orion.tenant_id)
    entity = sm.build_park(sm.new_park_id(), body.name, body.ref_agri_parcel)
    try:
        await orion.create_entity(entity)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Failed to create park in Context Broker") from exc
    return {"park_id": entity["id"], "name": body.name, "ref_agri_parcel": body.ref_agri_parcel}


def _require_new_park(park: dict) -> None:
    if park.get("type") != sm.PARK:
        raise HTTPException(status_code=409, detail="Old park type is read-only; recreate it as a solar park")


@router.post("/parks/{park_id}/trackers", status_code=status.HTTP_201_CREATED)
async def create_tracker(park_id: str, body: CreateTrackerRequest, orion=Depends(orion_dep)):
    """Add one tracker line (SolarTracker) to a park, with the values the user entered."""
    park = await _park_or_404(orion, park_id)
    _require_new_park(park)
    entity = sm.build_tracker(
        sm.new_tracker_id(),
        name=body.name, lon=body.lon, lat=body.lat, park_id=park_id,
        parcel_urn=ref_agri_parcel_from_entity(park),
        axis_azimuth_deg=body.axis_azimuth,
        panel_length=body.panel_length, panel_width=body.panel_width,
        nominal_power=body.nominal_power, clearance_height=body.clearance_height,
    )
    try:
        await orion.create_entity(entity)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Failed to create tracker in Context Broker") from exc
    return _tracker_item(entity)


@router.patch("/trackers/{tracker_id}")
async def update_tracker(tracker_id: str, body: UpdateTrackerRequest, orion=Depends(orion_dep)):
    """Edit a tracker line. Only the fields sent change."""
    try:
        tracker = await get_entity_or_none(orion, tracker_id)
    except httpx.HTTPError as exc:
        raise _broker_down(exc) from exc
    if not sm.is_type(tracker, (sm.TRACKER,)):
        raise HTTPException(status_code=404, detail="Tracker not found")
    attrs: dict = {}
    if body.name is not None:
        attrs["name"] = prop(body.name)
    if body.lon is not None or body.lat is not None:
        item = _tracker_item(tracker)
        lon = body.lon if body.lon is not None else item.lon
        lat = body.lat if body.lat is not None else item.lat
        if lon is None or lat is None:
            raise HTTPException(status_code=422, detail="Both lon and lat are needed")
        attrs["location"] = {"type": "GeoProperty", "value": {"type": "Point", "coordinates": [lon, lat]}}
    if body.panel_length is not None:
        attrs["panelLength"] = prop(body.panel_length)
    if body.panel_width is not None:
        dim = dict((tracker.get("panelDimension") or {}).get("value") or {})
        dim["width"] = body.panel_width
        attrs["panelDimension"] = prop(dim)
    if body.nominal_power is not None:
        attrs["NominalPower"] = prop(body.nominal_power)
    if body.clearance_height is not None:
        attrs["clearanceHeight"] = prop(body.clearance_height)
    if not attrs:
        raise HTTPException(status_code=422, detail="Nothing to change")
    try:
        await orion.append_entity_attrs(tracker_id, attrs)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Failed to update tracker in Context Broker") from exc
    tracker.update(attrs)
    return _tracker_item(tracker)


@router.patch("/parks/{park_id}/axis")
async def update_park_axis(park_id: str, body: ParkAxisUpdate, orion=Depends(orion_dep)):
    """Set the rotation axis of every tracker of the park (the axis is per park).

    The axis is stored on the trackers: a park without them gets it with the first one.
    """
    park = await _park_or_404(orion, park_id)
    _require_new_park(park)
    try:
        trackers = await _trackers_of(orion, park)
        if not trackers:
            raise HTTPException(status_code=409,
                                detail="The park has no trackers; the axis is set with the first one")
        for t in trackers:
            await orion.append_entity_attrs(t["id"], {"axisAzimuth": prop(body.axis_azimuth)})
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Failed to update trackers in Context Broker") from exc
    return {"park_id": park_id, "axis_azimuth": body.axis_azimuth, "trackers_updated": len(trackers)}


def _algorithm_logic(body: AlgorithmUpdate) -> dict:
    algo = body.activeAlgorithm
    if set(algo.keys()) <= {"id"} and algo.get("id"):
        presets = {p["id"]: p["logic"] for p in AlgorithmEngine.builtin_algorithms()}
        if algo["id"] not in presets:
            raise HTTPException(status_code=400, detail=f"Unknown algorithm id: {algo['id']}")
        return presets[algo["id"]]
    return algo


@router.patch("/parks/{park_id}/algorithm")
async def update_park_algorithm(park_id: str, body: AlgorithmUpdate, orion=Depends(orion_dep)):
    """Choose the park's algorithm (JSON Logic or a preset id)."""
    park = await _park_or_404(orion, park_id)
    _require_new_park(park)
    logic = _algorithm_logic(body)
    try:
        await orion.append_entity_attrs(park_id, {"activeAlgorithm": prop(logic)})
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Failed to update park in Context Broker") from exc
    return {"status": "updated", "park_id": park_id, "activeAlgorithm": logic}


@router.patch("/parks/{park_id}/signal-mapping")
async def update_park_signal_mapping(park_id: str, body: SignalMappingUpdate, orion=Depends(orion_dep)):
    """Choose, once per park, which measurement feeds each input."""
    park = await _park_or_404(orion, park_id)
    _require_new_park(park)
    payload = [item.model_dump() for item in body.signalMapping]
    try:
        await orion.append_entity_attrs(park_id, {"signalMapping": prop(payload)})
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Failed to update park in Context Broker") from exc
    return {"status": "updated", "park_id": park_id, "signalMapping": payload}


@router.patch("/trackers/{tracker_id}/algorithm", status_code=status.HTTP_410_GONE)
@router.patch("/trackers/{tracker_id}/signal-mapping", status_code=status.HTTP_410_GONE)
async def tracker_settings_gone(tracker_id: str):
    """The algorithm and the signal mapping are chosen per park now."""
    raise HTTPException(status_code=410, detail="Set it on the park: /parks/{park_id}/algorithm or /signal-mapping")
