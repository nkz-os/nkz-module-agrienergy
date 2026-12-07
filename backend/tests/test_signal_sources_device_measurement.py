"""Logger channels (DeviceMeasurement) are signal sources, and a mapping to one resolves."""

import pytest

from app.services.signal_resolver import resolve_signal_mapping
from tests.conftest import API, TENANT, FakeOrionClient

DEVICE = "urn:ngsi-ld:Device:acme:station-1"


def legacy_dm(channel, value, unit="CEL", device=DEVICE):
    """Legacy shape (production default): no name, controlledProperty = channel."""
    return {
        "id": f"urn:ngsi-ld:DeviceMeasurement:acme:station-1:{channel}",
        "type": "DeviceMeasurement",
        "refDevice": {"type": "Relationship", "object": device},
        "controlledProperty": {"type": "Property", "value": channel},
        "measurementType": {"type": "Property", "value": channel},
        "numValue": {"type": "Property", "value": value, "unitCode": unit,
                     "observedAt": "2026-12-07T10:00:00Z"},
    }


def sdm_dm(channel, prop, value, unit="DD"):
    """SDM shape: name = channel, controlledProperty = catalogue property."""
    return {
        "id": f"urn:ngsi-ld:DeviceMeasurement:acme:station-1:{channel}",
        "type": "DeviceMeasurement",
        "hasDevice": {"type": "Relationship", "object": DEVICE},
        "name": {"type": "Property", "value": channel},
        "controlledProperty": {"type": "Property", "value": prop},
        "measurementType": {"type": "Property", "value": "instant"},
        "numValue": {"type": "Property", "value": value, "unitCode": unit},
        "dateObserved": {"type": "Property", "value": "2026-12-07T10:01:00Z"},
    }


def device(name="Weather station"):
    return {"id": DEVICE, "type": "Device", "name": {"type": "Property", "value": name}}


def sources_of(client, types=None):
    url = f"{API}/signal-sources" + (f"?entity_types={types}" if types else "")
    r = client.get(url)
    assert r.status_code == 200
    return {s["entity_id"]: s for s in r.json()["sources"]}


def test_device_measurement_listed_by_default(client, orion_world):
    orion_world.add(device())
    orion_world.add(legacy_dm("airTemperature", 12.5))
    src = sources_of(client)["urn:ngsi-ld:DeviceMeasurement:acme:station-1:airTemperature"]
    assert src["type"] == "DeviceMeasurement"
    assert src["entity_name"] == "Weather station · airTemperature"
    assert src["device_id"] == DEVICE
    assert src["channel"] == "airTemperature"
    assert src["attributes"] == [{"name": "numValue", "last_value": 12.5, "unit_code": "CEL",
                                  "observed_at": "2026-12-07T10:00:00Z"}]


def test_sdm_shape_channel_is_name_not_property(client, orion_world):
    orion_world.add(device())
    orion_world.add(sdm_dm("trackerAngle", "inclination", -35.0))
    src = sources_of(client)["urn:ngsi-ld:DeviceMeasurement:acme:station-1:trackerAngle"]
    assert src["channel"] == "trackerAngle"
    assert src["attributes"][0]["last_value"] == -35.0
    assert src["attributes"][0]["unit_code"] == "DD"
    assert src["attributes"][0]["observed_at"] == "2026-12-07T10:01:00Z"


def test_text_reading_is_not_a_signal(client, orion_world):
    text = legacy_dm("mode", None)
    del text["numValue"]
    text["textValue"] = {"type": "Property", "value": "AUTO"}
    orion_world.add(text)
    assert text["id"] not in sources_of(client)


def test_device_without_name_falls_back_to_its_id(client, orion_world):
    orion_world.add(legacy_dm("windSpeed", 3.2, unit="MTS"))
    src = sources_of(client)["urn:ngsi-ld:DeviceMeasurement:acme:station-1:windSpeed"]
    assert src["entity_name"] == f"{DEVICE} · windSpeed"


def test_devices_not_read_when_measurements_not_asked(client, orion_world, monkeypatch):
    asked = []
    original = FakeOrionClient.query_entities

    async def spy(self, type=None, **kw):
        asked.append(type)
        return await original(self, type=type, **kw)

    monkeypatch.setattr(FakeOrionClient, "query_entities", spy)
    sources_of(client, types="WeatherObserved")
    assert asked == ["WeatherObserved"]


@pytest.mark.asyncio
async def test_mapping_to_a_channel_resolves_its_reading(orion_world):
    orion_world.add(legacy_dm("airTemperature", 12.5))
    orion = FakeOrionClient(orion_world, TENANT)
    res = await resolve_signal_mapping(orion, [{
        "contextKey": "weather.temperature",
        "entityId": "urn:ngsi-ld:DeviceMeasurement:acme:station-1:airTemperature",
        "attribute": "numValue",
        "required": True,
    }])
    assert res.values == {"weather.temperature": 12.5}
    assert res.missing_required == []
