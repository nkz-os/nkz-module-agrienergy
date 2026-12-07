"""Actuation is off by default: evaluating a tracker writes nothing and sends nothing."""

import pytest

from app.services.tracker_evaluator import TrackerLocationError, tracker_lat_lon
from tests.conftest import API, CONST_RULE, TENANT, make_notification, make_parcel, make_tracker

NOTIFY = f"{API}/notify"


class ExplodingDeviceCommand:
    """Any use of the command client is a failure of the dry run."""

    def __init__(self, *args, **kwargs):
        raise AssertionError("DeviceCommandClient must not be used when actuation is off")


@pytest.fixture
def no_command_client(monkeypatch):
    monkeypatch.setattr("app.services.tracker_evaluator.DeviceCommandClient", ExplodingDeviceCommand)


def weather_event():
    return {"id": "urn:ngsi-ld:WeatherObserved:w1", "type": "WeatherObserved"}


def notify(client, entities):
    return client.post(NOTIFY, json=make_notification(entities), headers={"NGSILD-Tenant": TENANT})


@pytest.mark.parametrize("with_device", [False, True])
def test_actuation_off_by_default_writes_nothing(anon_client, orion_world, no_command_client,
                                                 monkeypatch, caplog, with_device):
    monkeypatch.delenv("AGRIENERGY_TRACKER_ACTUATION", raising=False)
    orion_world.add(make_parcel())
    extra = {"hasDevice": {"type": "Relationship", "object": "urn:ngsi-ld:Device:dev-1"}} if with_device else {}
    orion_world.add(make_tracker(activeAlgorithm={"type": "Property", "value": CONST_RULE}, **extra))
    caplog.set_level("INFO")
    r = notify(anon_client, [weather_event()])
    assert r.status_code == 204
    assert orion_world.appended == []
    # The target was computed (CONST_RULE -> tilt 30), only not applied.
    assert "actuation off, would set tilt=30.0" in caplog.text


@pytest.mark.parametrize("value", ["false", "0", "", "off", "no"])
def test_actuation_flag_falsy_values_stay_off(anon_client, orion_world, no_command_client,
                                              monkeypatch, value):
    monkeypatch.setenv("AGRIENERGY_TRACKER_ACTUATION", value)
    orion_world.add(make_parcel())
    orion_world.add(make_tracker(activeAlgorithm={"type": "Property", "value": CONST_RULE}))
    notify(anon_client, [weather_event()])
    assert orion_world.appended == []


def test_negative_control_actuation_on_writes(anon_client, orion_world, actuation_on):
    orion_world.add(make_parcel())
    orion_world.add(make_tracker(activeAlgorithm={"type": "Property", "value": CONST_RULE}))
    notify(anon_client, [weather_event()])
    assert orion_world.appended, "with actuation on the loop must write (control of the dry-run test)"


# Location: the shape that crashed notify (coordinates with fewer than 2 numbers) and the others.

@pytest.mark.parametrize("geo,expected", [
    ({"type": "Point", "coordinates": [-2.0, 43.3]}, (43.3, -2.0)),
    ({"type": "MultiPoint", "coordinates": [[-1.0, 42.0], [-1.1, 42.1]]}, (42.0, -1.0)),
    ({"type": "Polygon", "coordinates": [[[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]]}, (1.0, 1.0)),
])
def test_lat_lon_shapes(geo, expected):
    assert tracker_lat_lon({"type": "GeoProperty", "value": geo}) == pytest.approx(expected)


@pytest.mark.parametrize("location", [
    None,
    {"type": "GeoProperty", "value": {}},
    {"type": "GeoProperty", "value": {"type": "Point", "coordinates": []}},
    {"type": "GeoProperty", "value": {"type": "Point", "coordinates": [-2.0]}},
    {"type": "GeoProperty", "value": {"type": "Polygon", "coordinates": []}},
    {"type": "GeoProperty", "value": {"type": "Polygon", "coordinates": [[]]}},
    {"type": "GeoProperty", "value": "garbage"},
])
def test_lat_lon_unusable_raises_no_default(location):
    with pytest.raises(TrackerLocationError):
        tracker_lat_lon(location)


@pytest.mark.parametrize("coords", [[], [-2.0], [[]]])
def test_notify_with_unusable_location_fails_that_tracker_only(anon_client, orion_world, actuation_on,
                                                              caplog, coords):
    orion_world.add(make_parcel())
    orion_world.add(make_tracker(eid="urn:ngsi-ld:AgriEnergyTracker:bad",
                                 location={"type": "GeoProperty",
                                           "value": {"type": "Point", "coordinates": coords}}))
    orion_world.add(make_tracker(activeAlgorithm={"type": "Property", "value": CONST_RULE}))
    caplog.set_level("INFO")
    r = notify(anon_client, [weather_event()])
    assert r.status_code == 204
    written = {eid for _, eid, _ in orion_world.appended}
    assert "urn:ngsi-ld:AgriEnergyTracker:bad" not in written
    assert "urn:ngsi-ld:AgriEnergyTracker:t1" in written
    failures = [r.exc_info[0] for r in caplog.records if r.exc_info]
    assert failures == [TrackerLocationError]
