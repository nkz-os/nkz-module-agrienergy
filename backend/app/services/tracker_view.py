"""Build the tracker the evaluator reads: a SolarTracker with its park's settings and angle."""

from __future__ import annotations

from app.services import solar_model as sm
from app.services.orion import get_entity_or_none
from app.services.signal_resolver import parse_signal_mapping, resolve_signal_mapping


async def tracker_for_evaluation(orion, tracker: dict) -> dict:
    """A SolarTracker merged with its park (mapping, algorithm) and its measured angle.

    Other types are returned unchanged. Reads only.
    """
    if not sm.is_type(tracker, (sm.TRACKER,)):
        return tracker
    park_id = sm.park_of(tracker)
    park = await get_entity_or_none(orion, park_id) if park_id else None
    settings = sm.evaluation_view(tracker, park, None)
    angle_items = [m for m in parse_signal_mapping(settings) if m["contextKey"] == sm.ANGLE_KEY]
    measured = (await resolve_signal_mapping(orion, angle_items)).values.get(sm.ANGLE_KEY) if angle_items else None
    return sm.evaluation_view(tracker, park, measured)
