"""Parks (GreenEnergyGenerator) and their tracker lines (SolarTracker)."""

import pytest

from tests.conftest import API, TENANT

PARCEL = "urn:ngsi-ld:AgriParcel:p1"
PARK_A = "urn:ngsi-ld:GreenEnergyGenerator:a"
PARK_B = "urn:ngsi-ld:GreenEnergyGenerator:b"


def park(pid, name):
    return {"id": pid, "type": "GreenEnergyGenerator", "name": {"type": "Property", "value": name},
            "generationSources": {"type": "Property", "value": ["solar"]},
            "hasAgriParcel": {"type": "Relationship", "object": PARCEL}}


def tracker(tid, park_id, axis):
    return {"id": tid, "type": "SolarTracker", "name": {"type": "Property", "value": tid[-2:]},
            "deviceCategory": {"type": "Property", "value": "SCU"},
            "location": {"type": "GeoProperty", "value": {"type": "Point", "coordinates": [-1.6, 42.8]}},
            "refGreenEnergyGenerator": {"type": "Relationship", "object": park_id},
            "hasAgriParcel": {"type": "Relationship", "object": PARCEL},
            "axisAzimuth": {"type": "Property", "value": axis}}


@pytest.fixture
def two_parks_one_parcel(orion_world):
    """The bench: one parcel, two parks, trackers 1-4 on axis 90 and 5-10 on axis 0."""
    orion_world.add({"id": PARCEL, "type": "AgriParcel", "name": {"type": "Property", "value": "Olive"}})
    orion_world.add(park(PARK_A, "North"))
    orion_world.add(park(PARK_B, "South"))
    for i in range(1, 5):
        orion_world.add(tracker(f"urn:ngsi-ld:SolarTracker:t{i:02d}", PARK_A, 90))
    for i in range(5, 11):
        orion_world.add(tracker(f"urn:ngsi-ld:SolarTracker:t{i:02d}", PARK_B, 0))
    return orion_world


def test_parks_sharing_a_parcel_are_grouped_by_link(client, two_parks_one_parcel):
    parks = {p["park_id"]: p for p in client.get(f"{API}/parks").json()["parks"]}
    assert parks[PARK_A]["tracker_count"] == 4
    assert parks[PARK_B]["tracker_count"] == 6
    assert parks[PARK_A]["axis_azimuth"] == 90
    assert parks[PARK_B]["axis_azimuth"] == 0
    assert parks[PARK_A]["type"] == "GreenEnergyGenerator"


def test_park_trackers_lists_only_its_own(client, two_parks_one_parcel):
    items = client.get(f"{API}/parks/{PARK_A}/trackers").json()["trackers"]
    assert sorted(t["tracker_id"][-3:] for t in items) == ["t01", "t02", "t03", "t04"]
    assert items[0]["lon"] == -1.6 and items[0]["lat"] == 42.8


def test_create_tracker_stores_only_user_values(client, orion_world):
    orion_world.add(park(PARK_A, "North"))
    r = client.post(f"{API}/parks/{PARK_A}/trackers",
                    json={"name": "Line 1", "lon": -1.61, "lat": 42.81, "axis_azimuth": 90})
    assert r.status_code == 201, r.text
    tenant, entity = orion_world.created[-1]
    assert tenant == TENANT
    assert entity["type"] == "SolarTracker"
    assert entity["deviceCategory"]["value"] == "SCU"
    assert entity["refGreenEnergyGenerator"]["object"] == PARK_A
    assert entity["hasAgriParcel"]["object"] == PARCEL
    assert entity["axisAzimuth"]["value"] == 90
    assert entity["location"]["value"] == {"type": "Point", "coordinates": [-1.61, 42.81]}
    # nothing defaulted
    for key in ("panelLength", "panelDimension", "NominalPower", "clearanceHeight", "tilt", "azimuth"):
        assert key not in entity


@pytest.mark.parametrize("body", [
    {"name": "x", "lon": -1.6, "lat": 42.8},                       # no axis: never defaulted
    {"name": "x", "lon": -1.6, "lat": 95, "axis_azimuth": 90},     # bad latitude
    {"name": "x", "lon": -1.6, "lat": 42.8, "axis_azimuth": 360},  # out of range
])
def test_create_tracker_rejects_incomplete_or_invalid(client, orion_world, body):
    orion_world.add(park(PARK_A, "North"))
    assert client.post(f"{API}/parks/{PARK_A}/trackers", json=body).status_code == 422
    assert orion_world.created == []


def test_old_park_cannot_get_new_trackers(client, orion_world):
    orion_world.add({"id": "urn:ngsi-ld:AgriSolarPark:old", "type": "AgriSolarPark"})
    r = client.post(f"{API}/parks/urn:ngsi-ld:AgriSolarPark:old/trackers",
                    json={"name": "x", "lon": 0, "lat": 0, "axis_azimuth": 0})
    assert r.status_code == 409
    assert orion_world.created == []


def test_park_axis_updates_only_its_trackers(client, two_parks_one_parcel):
    r = client.patch(f"{API}/parks/{PARK_B}/axis", json={"axis_azimuth": 15})
    assert r.status_code == 200
    assert r.json()["trackers_updated"] == 6
    touched = {eid for _, eid, _ in two_parks_one_parcel.appended}
    assert touched == {f"urn:ngsi-ld:SolarTracker:t{i:02d}" for i in range(5, 11)}
    assert all(a == {"axisAzimuth": {"type": "Property", "value": 15.0}}
               for _, _, a in two_parks_one_parcel.appended)


def test_axis_of_a_park_without_trackers_is_refused(client, orion_world):
    """The axis lives on the trackers: with none there is nowhere to store it."""
    orion_world.add(park(PARK_A, "North"))
    r = client.patch(f"{API}/parks/{PARK_A}/axis", json={"axis_azimuth": 90})
    assert r.status_code == 409
    assert "no trackers" in r.json()["detail"].lower()
    assert orion_world.appended == []


def test_first_tracker_gives_the_park_its_axis(client, orion_world):
    orion_world.add(park(PARK_A, "North"))
    r = client.post(f"{API}/parks/{PARK_A}/trackers",
                    json={"name": "Line 1", "lon": -1.61, "lat": 42.81, "axis_azimuth": 90})
    assert r.status_code == 201, r.text
    listed = {p["park_id"]: p for p in client.get(f"{API}/parks").json()["parks"]}[PARK_A]
    assert listed["axis_azimuth"] == 90
    assert client.patch(f"{API}/parks/{PARK_A}/axis", json={"axis_azimuth": 0}).status_code == 200


def test_update_tracker_location_and_panel(client, two_parks_one_parcel):
    tid = "urn:ngsi-ld:SolarTracker:t01"
    r = client.patch(f"{API}/trackers/{tid}", json={"lat": 42.9, "panel_width": 1.1})
    assert r.status_code == 200
    _, eid, attrs = two_parks_one_parcel.appended[-1]
    assert eid == tid
    assert attrs["location"]["value"]["coordinates"] == [-1.6, 42.9]
    assert attrs["panelDimension"]["value"] == {"width": 1.1}


def test_update_tracker_with_nothing_is_422(client, two_parks_one_parcel):
    assert client.patch(f"{API}/trackers/urn:ngsi-ld:SolarTracker:t01", json={}).status_code == 422


def test_park_list_carries_its_mapping_and_preset(client, orion_world):
    from app.engines.algorithm_engine import AlgorithmEngine
    preset = AlgorithmEngine.builtin_algorithms()[0]
    p = park(PARK_A, "North")
    p["activeAlgorithm"] = {"type": "Property", "value": preset["logic"]}
    p["signalMapping"] = {"type": "Property", "value": [
        {"contextKey": "weather.temperature", "entityId": "urn:ngsi-ld:DeviceMeasurement:x", "attribute": "numValue"}]}
    orion_world.add(p)
    listed = client.get(f"{API}/parks").json()["parks"][0]
    assert listed["active_algorithm_id"] == preset["id"]
    assert listed["has_custom_algorithm"] is False
    assert listed["signal_mapping"][0]["contextKey"] == "weather.temperature"


def test_park_list_custom_rule_is_flagged(client, orion_world):
    p = park(PARK_A, "North")
    p["activeAlgorithm"] = {"type": "Property", "value": {"if": [True, 1, 2]}}
    orion_world.add(p)
    listed = client.get(f"{API}/parks").json()["parks"][0]
    assert listed["active_algorithm_id"] is None and listed["has_custom_algorithm"] is True
