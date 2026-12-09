"""Status of a SolarTracker: settings from its park, measured angle, signed would-send angle."""

import pytest

from tests.conftest import API, CONST_RULE, make_parcel
from tests.test_parks_solar_tracker import PARK_A, park, tracker
from tests.test_signal_sources_device_measurement import legacy_dm

TID = "urn:ngsi-ld:SolarTracker:t01"


class NoCommand:
    def __init__(self, *a, **k):
        raise AssertionError("no command client")


@pytest.fixture
def world(orion_world, monkeypatch):
    monkeypatch.setattr("app.services.tracker_evaluator.DeviceCommandClient", NoCommand)
    orion_world.add(make_parcel())
    p = park(PARK_A, "North")
    p["activeAlgorithm"] = {"type": "Property", "value": CONST_RULE}  # tilt 30
    orion_world.add(p)
    orion_world.add(tracker(TID, PARK_A, 90))
    return orion_world


def map_angle(world, value):
    dm = legacy_dm("trackerAngle", value, unit="DD")
    world.add(dm)
    world.entities[PARK_A]["signalMapping"] = {"type": "Property", "value": [
        {"contextKey": "tracker.angle", "entityId": dm["id"], "attribute": "numValue"}]}


def status(client):
    r = client.get(f"{API}/status", params={"tracker_id": TID})
    assert r.status_code == 200, r.text
    return r.json()


def test_measured_angle_gives_current_orientation(client, world):
    map_angle(world, -55.0)
    body = status(client)
    assert body["park_id"] == PARK_A
    assert body["axis_azimuth"] == 90
    assert body["measured_angle"] == -55.0
    assert body["orientation"] == {"tilt": 55.0, "azimuth": 180.0}  # east-west axis: -55 = south


def test_would_send_angle_is_signed_on_the_axis(client, world):
    map_angle(world, -55.0)
    ws = status(client)["would_send"]
    # CONST_RULE asks tilt 30; the azimuth stays on the axis side the panel faces (south)
    assert ws["tilt"] == 30.0
    assert ws["azimuth"] == 180.0
    assert ws["angle"] == -30.0
    assert "tracker.angle" not in ws["assumed_inputs"]
    assert world.appended == []


def test_without_measured_angle_it_is_assumed_horizontal(client, world):
    body = status(client)
    assert body["measured_angle"] is None
    assert body["orientation"]["tilt"] == 0.0
    assert "tracker.angle" in body["would_send"]["assumed_inputs"]
    assert body["would_send"]["angle"] == -30.0


def test_algorithm_comes_from_the_park_not_the_tracker(client, world):
    world.entities[TID]["activeAlgorithm"] = {"type": "Property", "value": {"if": [True, {"tilt": 5}, 0]}}
    assert status(client)["would_send"]["tilt"] == 30.0
