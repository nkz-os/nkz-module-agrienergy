"""A SolarTracker is evaluated on weather events with its park's settings and never actuated."""

import pytest

from tests.conftest import API, CONST_RULE, TENANT, make_notification, make_parcel
from tests.test_parks_solar_tracker import PARK_A, park, tracker


class NoCommand:
    def __init__(self, *a, **k):
        raise AssertionError("a SolarTracker is never commanded")


def test_solar_tracker_evaluated_never_written(anon_client, orion_world, monkeypatch, actuation_on, caplog):
    monkeypatch.setattr("app.services.tracker_evaluator.DeviceCommandClient", NoCommand)
    orion_world.add(make_parcel())
    p = park(PARK_A, "North")
    p["activeAlgorithm"] = {"type": "Property", "value": CONST_RULE}
    orion_world.add(p)
    t = tracker("urn:ngsi-ld:SolarTracker:t01", PARK_A, 90)
    t["hasDevice"] = {"type": "Relationship", "object": "urn:ngsi-ld:Device:ncu"}
    orion_world.add(t)
    caplog.set_level("INFO")
    r = anon_client.post(f"{API}/notify",
                         json=make_notification([{"id": "urn:ngsi-ld:WeatherObserved:w1", "type": "WeatherObserved"}]),
                         headers={"NGSILD-Tenant": TENANT})
    assert r.status_code == 204
    assert orion_world.appended == []
    # evaluated with the park's algorithm (tilt 30), not skipped
    assert "SolarTracker is never actuated by this module; would set tilt=30.0" in caplog.text
    assert "errors=0" in caplog.text
