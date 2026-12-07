"""Pydantic schemas for simulation and NGSI-LD payloads."""

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class AgriParcelSpec(BaseModel):
    id: str
    slope: float = Field(default=0.0, description="Pendiente media en grados")
    aspect: float = Field(default=180.0, description="Orientación en grados (180=Sur)")


class PanelSpec(BaseModel):
    """Position of a single panel within an array."""
    lat: float
    lon: float


class PanelArraySpec(BaseModel):
    """Spec for a full array of panels (multi-panel installation)."""
    positions: List[PanelSpec]
    panel_width: float = 2.0
    panel_length: float = 4.0
    clearance_height: float = 2.0


class TrackerSpec(BaseModel):
    """Legacy single-panel tracker spec — kept for backward compatibility."""
    id: str
    panel_width: float
    panel_length: float
    capacity_w: float
    min_tilt: float = -60.0
    max_tilt: float = 60.0
    lat: float
    lon: float
    parent_parcel_id: str


class TelemetryInput(BaseModel):
    timestamp: str
    ghi: float
    dni: float
    dhi: float
    actual_tilt: float
    actual_azimuth: float


class SimulationRequest(BaseModel):
    tracker: Optional[TrackerSpec] = None          # legacy single-panel
    panel_array: Optional[PanelArraySpec] = None   # multi-panel array
    parcel: AgriParcelSpec
    telemetry: TelemetryInput
    target_tilt: float


class SimulationResponse(BaseModel):
    expected_power_w: float
    shadow_area_m2: float
    shadow_polygon_2d: List[tuple]


# -----------------------------------------------------------------------------
# Instant values panel (GET /status)
# -----------------------------------------------------------------------------


class OrientationStatus(BaseModel):
    tilt: float
    azimuth: float


class PowerStatus(BaseModel):
    measured_w: Optional[float] = None
    expected_w: Optional[float] = None


class StorageStatus(BaseModel):
    soc: Optional[float] = None


class SignalMappingItem(BaseModel):
    contextKey: str
    entityId: str
    attribute: str = "value"
    required: bool = Field(
        default=False,
        description="When true, unresolved signal forces storm stow (tilt 0) instead of algorithm defaults",
    )


class CropShade(BaseModel):
    """Measured under-panel shade (display only; never drives actuation)."""
    fraction: float
    observed_at: str  # ISO UTC


class WouldSend(BaseModel):
    """Orientation the active algorithm would send now. Computed on request; never written
    to the broker and never sent to the tracker (actuation is a separate, opt-in step)."""
    angle: Optional[float] = None  # SolarTracker: signed angle in the controller's convention (axisAzimuth)
    tilt: Optional[float] = None  # signed, module convention (negative = stow side)
    azimuth: Optional[float] = None
    control_status: Optional[str] = None  # ok | degraded
    assumed_inputs: List[str] = Field(default_factory=list)  # context keys not mapped: a default was used
    error: Optional[str] = None  # why it could not be computed (e.g. tracker without location)


class TrackerStatusResponse(BaseModel):
    """Response for GET /status: instant values for frontend panel and Cesium."""
    tracker_id: str
    orientation: OrientationStatus
    power: PowerStatus
    storage: Optional[StorageStatus] = None
    sensors: Dict[str, float] = Field(default_factory=dict)
    signal_mapping: Optional[List[SignalMappingItem]] = None  # current mapping for UI prefill
    active_algorithm_id: Optional[str] = None  # preset id when activeAlgorithm is {"id": "..."}
    control_status: Optional[str] = None  # ok | degraded (from tracker or live signal faults)
    signal_faults: List[str] = Field(default_factory=list)  # required contextKeys currently missing
    crop_shade: Optional[CropShade] = None  # measured by crop-health from PAR sensors
    would_send: Optional[WouldSend] = None
    park_id: Optional[str] = None  # SolarTracker: its park (refGreenEnergyGenerator)
    axis_azimuth: Optional[float] = None  # SolarTracker: rotation axis, degrees from north
    measured_angle: Optional[float] = None  # SolarTracker: mapped `tracker.angle` reading
    sensor_units: Dict[str, str] = Field(default_factory=dict)  # contextKey -> UN/CEFACT code, when known
    timestamp: str


# -----------------------------------------------------------------------------
# Signal sources (GET /signal-sources)
# -----------------------------------------------------------------------------


class SignalSourceAttribute(BaseModel):
    name: str
    last_value: Optional[float] = None
    unit_code: Optional[str] = None  # UN/CEFACT code of the reading (DeviceMeasurement numValue)
    observed_at: Optional[str] = None  # when the last value was observed, as stored


class SignalSource(BaseModel):
    entity_id: str
    entity_name: str
    type: str
    attributes: List[SignalSourceAttribute] = Field(default_factory=list)
    device_id: Optional[str] = None  # DeviceMeasurement: the Device (logger sensor) it belongs to
    channel: Optional[str] = None  # DeviceMeasurement: the channel (series key)


class SignalSourcesResponse(BaseModel):
    sources: List[SignalSource] = Field(default_factory=list)


class SignalMappingUpdate(BaseModel):
    signalMapping: List[SignalMappingItem] = Field(default_factory=list)


class AlgorithmUpdate(BaseModel):
    """Body for PATCH trackers/{id}/algorithm. activeAlgorithm: full JSON Logic or { \"id\": \"default:maximize\" }."""
    activeAlgorithm: Dict[str, Any] = Field(..., description="JSON Logic rule or { id: preset_id }")


# -----------------------------------------------------------------------------
# Solar parks (AgriSolarPark entity, Option B)
# -----------------------------------------------------------------------------


class ParkSummary(BaseModel):
    """One solar park (GreenEnergyGenerator; AgriSolarPark read during the change)."""
    park_id: str
    name: str
    ref_agri_parcel: str  # URN of the parcel
    parcel_name: Optional[str] = None
    tracker_count: int = 0
    tracker_ids: List[str] = Field(default_factory=list)
    type: Optional[str] = None
    axis_azimuth: Optional[float] = None  # common axis of its trackers; None when unset or mixed
    signal_mapping: List[SignalMappingItem] = Field(default_factory=list)  # park-wide (GreenEnergyGenerator)
    active_algorithm_id: Optional[str] = None  # preset id when the stored rule is a preset
    has_custom_algorithm: bool = False  # a rule is stored that is not a preset


class ParksResponse(BaseModel):
    parks: List[ParkSummary] = Field(default_factory=list)


class CreateParkRequest(BaseModel):
    name: str
    ref_agri_parcel: str  # URN of AgriParcel (e.g. urn:ngsi-ld:AgriParcel:...)


class ParkTrackerItem(BaseModel):
    tracker_id: str
    name: Optional[str] = None
    lon: Optional[float] = None
    lat: Optional[float] = None
    axis_azimuth: Optional[float] = None
    panel_length: Optional[float] = None
    panel_width: Optional[float] = None
    nominal_power: Optional[float] = None
    clearance_height: Optional[float] = None


class CreateTrackerRequest(BaseModel):
    """One tracker line of a park. Every value is the user's: nothing is defaulted."""
    name: str = Field(..., min_length=1)
    lon: float = Field(..., ge=-180, le=180)
    lat: float = Field(..., ge=-90, le=90)
    axis_azimuth: float = Field(..., ge=0, lt=360, description="Rotation axis, degrees clockwise from north")
    panel_length: Optional[float] = Field(None, gt=0, description="m, perpendicular to the axis")
    panel_width: Optional[float] = Field(None, gt=0, description="m, along the axis")
    nominal_power: Optional[float] = Field(None, gt=0, description="W")
    clearance_height: Optional[float] = Field(None, gt=0, description="m above the ground")


class UpdateTrackerRequest(BaseModel):
    name: Optional[str] = Field(None, min_length=1)
    lon: Optional[float] = Field(None, ge=-180, le=180)
    lat: Optional[float] = Field(None, ge=-90, le=90)
    panel_length: Optional[float] = Field(None, gt=0)
    panel_width: Optional[float] = Field(None, gt=0)
    nominal_power: Optional[float] = Field(None, gt=0)
    clearance_height: Optional[float] = Field(None, gt=0)


class ParkAxisUpdate(BaseModel):
    axis_azimuth: float = Field(..., ge=0, lt=360)


class ParcelItem(BaseModel):
    """Parcel for dropdown (create park)."""
    id: str
    name: str


class ParcelsResponse(BaseModel):
    parcels: List[ParcelItem] = Field(default_factory=list)
