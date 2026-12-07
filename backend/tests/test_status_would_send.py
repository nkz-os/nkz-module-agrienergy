"""GET /status shows what the algorithm would send, and never writes or sends it."""

import pytest

from tests.conftest import API, CONST_RULE, make_parcel, make_tracker
from tests.test_signal_sources_device_measurement import legacy_dm

T1 = "urn:ngsi-ld:AgriEnergyTracker:t1"


class NoCommand:
    def __init__(self, *a, **k):
        raise AssertionError("status must never build a command client")


@pytest.fixture
def guarded(monkeypatch):
    monkeypatch.setattr("app.services.tracker_evaluator.DeviceCommandClient", NoCommand)


def status(client, tracker_id=T1):
    r = client.get(f"{API}/status", params={"tracker_id": tracker_id})
    assert r.status_code == 200
    return r.json()


@pytest.mark.parametrize("actuation", ["", "true"])
def test_would_send_is_computed_and_nothing_is_written(client, orion_world, guarded, monkeypatch, actuation):
    # Even with actuation on, reading the status must not actuate.
    monkeypatch.setenv("AGRIENERGY_TRACKER_ACTUATION", actuation)
    orion_world.add(make_parcel())
    orion_world.add(make_tracker(
        activeAlgorithm={"type": "Property", "value": CONST_RULE},
        hasDevice={"type": "Relationship", "object": "urn:ngsi-ld:Device:dev-1"},
    ))
    body = status(client)
    assert body["would_send"]["tilt"] == 30.0
    assert body["would_send"]["azimuth"] == 170.0
    assert body["would_send"]["control_status"] == "ok"
    assert body["would_send"]["assumed_inputs"] == ["weather.ghi", "weather.dni", "weather.dhi"]
    assert body["would_send"]["error"] is None
    assert orion_world.appended == []


def test_mapped_irradiance_is_not_reported_as_assumed(client, orion_world, guarded):
    orion_world.add(make_parcel())
    dm = legacy_dm("solarRadiation", 650.0, unit="D54")
    orion_world.add(dm)
    orion_world.add(make_tracker(
        activeAlgorithm={"type": "Property", "value": CONST_RULE},
        signalMapping={"type": "Property", "value": [
            {"contextKey": "weather.ghi", "entityId": dm["id"], "attribute": "numValue"}]},
    ))
    body = status(client)
    assert body["would_send"]["assumed_inputs"] == ["weather.dni", "weather.dhi"]
    assert body["sensors"] == {"weather.ghi": 650.0}
    assert body["sensor_units"] == {"weather.ghi": "D54"}


def test_tracker_without_location_reports_why(client, orion_world, guarded):
    orion_world.add(make_parcel())
    orion_world.add(make_tracker(location={"type": "GeoProperty",
                                           "value": {"type": "Point", "coordinates": []}}))
    body = status(client)
    assert body["would_send"]["tilt"] is None
    assert body["would_send"]["error"] == "tracker_without_location"
    assert orion_world.appended == []
