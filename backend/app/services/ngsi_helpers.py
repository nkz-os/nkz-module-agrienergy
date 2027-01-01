"""NGSI-LD entity attribute helpers shared by API routes and tracker evaluator."""


def get_float_attr(entity: dict, key: str, default: float = 0.0) -> float:
    """Extract float from NGSI-LD entity attribute (Property with value)."""
    attr = entity.get(key)
    if attr is None:
        return default
    if isinstance(attr, dict) and "value" in attr:
        try:
            return float(attr["value"])
        except (TypeError, ValueError):
            return default
    try:
        return float(attr)
    except (TypeError, ValueError):
        return default


def get_control_status_from_tracker(tracker: dict) -> str:
    raw = tracker.get("controlStatus", {}).get("value") or tracker.get("controlStatus")
    return raw if raw in ("ok", "degraded") else "ok"


# The platform @context maps both names to this IRI, so an entity written with
# ``hasAgriParcel`` can come back as ``refAgriParcel``, or as the IRI itself when the
# term is missing from the context the reader sent. New entities write ``hasAgriParcel``.
PARCEL_LINK_IRI = "https://smartdatamodels.org/dataModel.Agrifood/hasAgriParcel"
PARCEL_LINK_NAMES = ("hasAgriParcel", "refAgriParcel", PARCEL_LINK_IRI)


def _link_target(raw) -> str | None:
    if isinstance(raw, list):
        raw = raw[0] if raw else None
    if isinstance(raw, dict):
        raw = raw.get("object") or raw.get("value") or raw.get("@id")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return None


def parcel_urn_of(entity: dict) -> str | None:
    """Parcel URN an entity is linked to, under any name the broker returns it with."""
    for name in PARCEL_LINK_NAMES:
        target = _link_target(entity.get(name))
        if target:
            return target
    return None


def numeric_attributes_from_entity(entity: dict) -> list[tuple[str, float | None]]:
    """Return (attribute_name, last_value) for attributes with numeric value."""
    skip = {"id", "type", "@context", "location"}
    out: list[tuple[str, float | None]] = []
    for key, prop in entity.items():
        if key in skip or not isinstance(prop, dict):
            continue
        val = prop.get("value")
        if val is None:
            continue
        try:
            out.append((key, float(val)))
        except (TypeError, ValueError):
            continue
    return out


def entity_name(entity: dict) -> str:
    """Extract display name from NGSI-LD entity."""
    name = entity.get("name")
    if isinstance(name, dict) and "value" in name:
        return str(name["value"])
    if isinstance(name, str):
        return name
    return entity.get("id", "")
