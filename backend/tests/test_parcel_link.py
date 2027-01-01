"""The parcel link comes back from the broker under more than one name.

The platform @context maps ``hasAgriParcel`` and ``refAgriParcel`` to the same IRI, so an
entity written with ``hasAgriParcel`` can be read back as ``refAgriParcel``; a term missing
from the context comes back as the full IRI. Every reader must accept all three; new
entities are written with ``hasAgriParcel``.
"""

from datetime import date

import pytest

from app.services.ngsi_helpers import PARCEL_LINK_IRI, parcel_urn_of
from tests.conftest import API, FakeOrionClient, OrionWorld

PARCEL = "urn:ngsi-ld:AgriParcel:p1"
PARK = "urn:ngsi-ld:GreenEnergyGenerator:a"


def rel(target):
    return {"type": "Relationship", "object": target}


# --- one reader ---------------------------------------------------------------------

@pytest.mark.parametrize("name", ["hasAgriParcel", "refAgriParcel", PARCEL_LINK_IRI])
def test_the_link_is_read_under_every_name_it_comes_back_with(name):
    assert parcel_urn_of({"id": "x", name: rel(PARCEL)}) == PARCEL


@pytest.mark.parametrize("raw", [PARCEL, {"value": PARCEL}, {"@id": PARCEL}, [rel(PARCEL)]])
def test_the_link_is_read_in_key_values_and_odd_shapes(raw):
    assert parcel_urn_of({"id": "x", "refAgriParcel": raw}) == PARCEL


@pytest.mark.parametrize("entity", [{}, {"hasAgriParcel": {}}, {"refAgriParcel": ""}, {"hasAgriParcel": None}])
def test_no_link_is_none(entity):
    assert parcel_urn_of(entity) is None


# --- daily aggregation ---------------------------------------------------------------

class _NoSeries:
    def __init__(self):
        self.calls = []

    async def fetch_power_series(self, entity_id, since, until, limit=5000):
        self.calls.append(entity_id)
        return []

    async def close(self):
        pass


class _NoFinBridge:
    async def emit_daily_aggregation(self, **kwargs):
        raise AssertionError("nothing to emit without data")


@pytest.mark.asyncio
@pytest.mark.parametrize("etype", ["SolarTracker", "AgriEnergyTracker", "PhotovoltaicDevice",
                                   "PhotovoltaicInstallation"])
async def test_the_daily_run_reads_equipment_linked_as_the_broker_returns_it(monkeypatch, etype):
    import app.services.daily_aggregation as agg

    world = OrionWorld()
    world.add({"id": f"urn:ngsi-ld:{etype}:e1", "type": etype, "refAgriParcel": rel(PARCEL)})
    ts = _NoSeries()
    monkeypatch.setattr(agg, "get_orion", lambda tenant_id: FakeOrionClient(world, tenant_id))
    monkeypatch.setattr(agg, "TimeseriesReaderClient", lambda tenant_id: ts)
    monkeypatch.setattr(agg, "FinBridgeEmitter", _NoFinBridge)

    summary = await agg.run_tenant_daily_aggregation("tenant-a", date(2026, 6, 25))

    assert summary["trackers_processed"] == 1
    assert ts.calls == [f"urn:ngsi-ld:{etype}:e1"]


@pytest.mark.asyncio
async def test_the_daily_run_still_skips_equipment_without_a_parcel(monkeypatch):
    import app.services.daily_aggregation as agg

    world = OrionWorld()
    world.add({"id": "urn:ngsi-ld:SolarTracker:e1", "type": "SolarTracker"})
    ts = _NoSeries()
    monkeypatch.setattr(agg, "get_orion", lambda tenant_id: FakeOrionClient(world, tenant_id))
    monkeypatch.setattr(agg, "TimeseriesReaderClient", lambda tenant_id: ts)
    monkeypatch.setattr(agg, "FinBridgeEmitter", _NoFinBridge)

    summary = await agg.run_tenant_daily_aggregation("tenant-a", date(2026, 6, 25))

    assert summary["trackers_processed"] == 0
    assert ts.calls == []


# --- parks: read and write ----------------------------------------------------------

def _stored_park():
    """A park as the broker returns it: the link written as hasAgriParcel reads back as refAgriParcel."""
    return {"id": PARK, "type": "GreenEnergyGenerator", "name": {"type": "Property", "value": "North"},
            "generationSources": {"type": "Property", "value": ["solar"]}, "refAgriParcel": rel(PARCEL)}


def test_a_tracker_added_in_the_screen_is_linked_to_the_park_parcel(client, orion_world):
    orion_world.add(_stored_park())
    r = client.post(f"{API}/parks/{PARK}/trackers",
                    json={"name": "Line 1", "lon": -1.61, "lat": 42.81, "axis_azimuth": 90})
    assert r.status_code == 201, r.text
    _, entity = orion_world.created[-1]
    assert entity["hasAgriParcel"] == rel(PARCEL)
    assert "refAgriParcel" not in entity


def test_the_park_list_shows_the_parcel_of_a_stored_park(client, orion_world):
    orion_world.add({"id": PARCEL, "type": "AgriParcel", "name": {"type": "Property", "value": "Olive"}})
    orion_world.add(_stored_park())
    parks = {p["park_id"]: p for p in client.get(f"{API}/parks").json()["parks"]}
    assert parks[PARK]["ref_agri_parcel"] == PARCEL
    assert parks[PARK]["parcel_name"] == "Olive"


def test_a_new_park_is_written_with_has_agri_parcel(client, orion_world):
    r = client.post(f"{API}/parks", json={"name": "North", "ref_agri_parcel": PARCEL})
    assert r.status_code == 201, r.text
    _, entity = orion_world.created[-1]
    assert entity["hasAgriParcel"] == rel(PARCEL)
    assert "refAgriParcel" not in entity


def test_old_park_trackers_are_found_by_the_parcel_they_read_back_with(client, orion_world):
    orion_world.add({"id": "urn:ngsi-ld:AgriSolarPark:old", "type": "AgriSolarPark",
                     "name": {"type": "Property", "value": "Old"}, "refAgriParcel": rel(PARCEL)})
    orion_world.add({"id": "urn:ngsi-ld:AgriEnergyTracker:t1", "type": "AgriEnergyTracker",
                     "refAgriParcel": rel(PARCEL)})
    items = client.get(f"{API}/parks/urn:ngsi-ld:AgriSolarPark:old/trackers").json()["trackers"]
    assert [t["tracker_id"] for t in items] == ["urn:ngsi-ld:AgriEnergyTracker:t1"]


# --- tracker evaluator: slope and aspect come from the linked parcel ------------------

class _Stop(BaseException):
    pass


@pytest.mark.asyncio
async def test_the_evaluator_reads_the_linked_parcel(monkeypatch):
    import app.services.tracker_evaluator as ev

    asked = []

    async def fake_get(orion, entity_id):
        asked.append(entity_id)
        raise _Stop()

    monkeypatch.setattr(ev, "get_entity_or_none", fake_get)
    tracker = {"id": "urn:ngsi-ld:SolarTracker:t1", "type": "SolarTracker", "refAgriParcel": rel(PARCEL),
               "location": {"type": "GeoProperty", "value": {"type": "Point", "coordinates": [-1.6, 42.8]}}}
    with pytest.raises(_Stop):
        await ev.compute_tracker_target(None, None, "tenant-a", tracker, 0.0, 0.0, 0.0)
    assert asked == [PARCEL]


# --- water stress: crop-health entities of the parcel ---------------------------------

def test_water_stress_matches_the_parcel_under_the_full_iri():
    from app.services.water_stress_reader import _belongs_to

    assert _belongs_to({PARCEL_LINK_IRI: rel(PARCEL)}, PARCEL)
    assert not _belongs_to({PARCEL_LINK_IRI: rel("urn:ngsi-ld:AgriParcel:other")}, PARCEL)
