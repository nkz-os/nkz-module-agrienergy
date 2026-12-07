"""REST contract: auth matrix, tenant priority, parks/status/algorithms/simulate."""

import pytest

from nkz_platform_sdk import auth as sdk_auth

from app.middleware import ensure_signature_enforced
from tests.conftest import API, TENANT, identity, make_parcel, make_tracker

PROTECTED_GETS = [
    f"{API}/status?tracker_id=urn:ngsi-ld:AgriEnergyTracker:t1",
    f"{API}/signal-sources",
    f"{API}/parcels",
    f"{API}/parks",
    f"{API}/parks/urn:x/trackers",
    f"{API}/admin/stats",
]


class TestAuthMatrix:
    @pytest.mark.parametrize("path", PROTECTED_GETS)
    def test_protected_routes_401_without_token(self, anon_client, path):
        assert anon_client.get(path).status_code == 401

    def test_protected_post_401(self, anon_client):
        r = anon_client.post(f"{API}/parks", json={"name": "x", "ref_agri_parcel": "urn:p"})
        assert r.status_code == 401

    def test_admin_stats_403_for_regular_user(self, client):
        assert client.get(f"{API}/admin/stats").status_code == 403

    def test_admin_stats_200_for_tenant_admin(self, admin_client):
        r = admin_client.get(f"{API}/admin/stats")
        assert r.status_code == 200
        assert r.json()["user"] == "user-1"

    def test_simulate_needs_no_token(self, anon_client):
        # Pinned: /simulate is tenant-agnostic compute; public access is fronted
        # by api-gateway JWT. Changing this is an owner decision.
        payload = {
            "tracker": {"id": "t", "panel_width": 2, "panel_length": 4,
                        "capacity_w": 1000, "min_tilt": -60, "max_tilt": 60,
                        "lat": 43.3, "lon": -2.0, "parent_parcel_id": "p"},
            "parcel": {"id": "p", "slope": 0, "aspect": 180},
            "telemetry": {"timestamp": "2026-06-21T12:00:00Z", "ghi": 800,
                          "dni": 700, "dhi": 120, "actual_tilt": 0,
                          "actual_azimuth": 180},
            "target_tilt": 30,
        }
        assert anon_client.post(f"{API}/simulate", json=payload).status_code == 200


class TestGatewayIdentity:
    def test_tenant_comes_from_the_signed_gateway_identity(self, client, orion_world):
        r = client.get(f"{API}/parks", headers=identity(["Farmer"], tenant="other-tenant"))
        assert r.status_code == 200
        assert "other-tenant" in orion_world.tenants_seen

    def test_tenant_header_without_matching_signature_is_401(self, client, orion_world):
        r = client.get(f"{API}/parks", headers={"X-Tenant-ID": "other-tenant"})
        assert r.status_code == 401
        assert "other-tenant" not in orion_world.tenants_seen

    def test_startup_refuses_without_signature_check(self, monkeypatch):
        monkeypatch.setattr(sdk_auth, "REQUIRE_HMAC", False)
        with pytest.raises(RuntimeError):
            ensure_signature_enforced()

    def test_no_tenant_header_is_401(self, client):
        assert client.get(f"{API}/parks", headers={"X-Tenant-ID": ""}).status_code == 401

    def test_bearer_token_alone_is_not_an_identity(self, anon_client):
        # The gateway, not the module, validates JWTs.
        r = anon_client.get(f"{API}/parcels", headers={"Authorization": "Bearer x.y.z"})
        assert r.status_code == 401


class TestAlgorithmsEndpoint:
    def test_lists_nine_presets(self, client):
        algos = client.get(f"{API}/algorithms").json()["algorithms"]
        assert len(algos) == 9
        assert all({"id", "name", "logic"} <= set(a.keys()) for a in algos)


class TestParks:
    def test_create_park_writes_orion_with_hyphen_tenant(self, client, orion_world):
        orion_world.add(make_parcel())
        r = client.post(f"{API}/parks",
                        json={"name": "Parque 1", "ref_agri_parcel": "urn:ngsi-ld:AgriParcel:p1"})
        assert r.status_code == 201
        tenant, entity = orion_world.created[0]
        assert tenant == TENANT  # hyphens intact — THE regression test
        assert entity["type"] == "GreenEnergyGenerator"
        assert entity["generationSources"]["value"] == ["solar"]
        assert entity["hasAgriParcel"]["object"] == "urn:ngsi-ld:AgriParcel:p1"

    def test_create_park_orion_down_502(self, client, orion_world):
        orion_world.fail_all = True
        r = client.post(f"{API}/parks",
                        json={"name": "x", "ref_agri_parcel": "urn:p"})
        assert r.status_code == 502

    def test_list_parks_with_tracker_counts(self, client, orion_world):
        orion_world.add(make_parcel())
        orion_world.add({
            "id": "urn:ngsi-ld:AgriSolarPark:park1", "type": "AgriSolarPark",
            "name": {"type": "Property", "value": "P1"},
            "hasAgriParcel": {"type": "Relationship", "object": "urn:ngsi-ld:AgriParcel:p1"},
        })
        orion_world.add(make_tracker())
        parks = client.get(f"{API}/parks").json()["parks"]
        assert len(parks) == 1
        assert parks[0]["tracker_count"] == 1
        assert parks[0]["tracker_ids"] == ["urn:ngsi-ld:AgriEnergyTracker:t1"]

    def test_park_trackers_404_unknown_park(self, client, orion_world):
        assert client.get(f"{API}/parks/urn:nope/trackers").status_code == 404

    def test_list_parks_orion_down_502(self, client, orion_world):
        orion_world.fail_all = True
        assert client.get(f"{API}/parks").status_code == 502


class TestTrackerStatus:
    def test_status_404_unknown_tracker(self, client, orion_world):
        r = client.get(f"{API}/status", params={"tracker_id": "urn:nope"})
        assert r.status_code == 404

    def test_status_reads_orientation(self, client, orion_world):
        orion_world.add(make_tracker(tilt={"type": "Property", "value": 42.0}))
        r = client.get(f"{API}/status",
                       params={"tracker_id": "urn:ngsi-ld:AgriEnergyTracker:t1"})
        assert r.status_code == 200
        assert r.json()["orientation"]["tilt"] == 42.0

    def test_status_orion_down_502(self, client, orion_world):
        orion_world.fail_all = True
        r = client.get(f"{API}/status", params={"tracker_id": "urn:x"})
        assert r.status_code == 502

    def test_status_resolves_signal_mapping(self, client, orion_world):
        orion_world.add({
            "id": "urn:ngsi-ld:AgriSensor:s1", "type": "AgriSensor",
            "soilMoisture": {"type": "Property", "value": 0.23},
        })
        orion_world.add(make_tracker(signalMapping={"type": "Property", "value": [
            {"contextKey": "sensors.soil_moisture",
             "entityId": "urn:ngsi-ld:AgriSensor:s1", "attribute": "soilMoisture"},
            {"contextKey": "sensors.ghost",
             "entityId": "urn:ngsi-ld:AgriSensor:missing", "attribute": "x"},
        ]}))
        r = client.get(f"{API}/status",
                       params={"tracker_id": "urn:ngsi-ld:AgriEnergyTracker:t1"})
        assert r.status_code == 200
        sensors = r.json()["sensors"]
        assert sensors["sensors.soil_moisture"] == pytest.approx(0.23)
        assert "sensors.ghost" not in sensors  # missing entity skipped (fail-safe)


class TestTrackerStatusCropShade:
    URL = f"{API}/status"
    TID = "urn:ngsi-ld:AgriEnergyTracker:t1"

    @staticmethod
    def _stub(monkeypatch, state):
        from unittest.mock import AsyncMock
        mock = AsyncMock(return_value=state)
        monkeypatch.setattr("app.api.status.fetch_crop_health_state", mock)
        return mock

    def test_crop_shade_from_state(self, client, orion_world, monkeypatch):
        from datetime import datetime, timezone
        from app.services.water_stress_reader import CropHealthState
        orion_world.add(make_tracker())
        mock = self._stub(monkeypatch, CropHealthState(
            stress_index=None, fidelity="regional_proxy",
            observed_at=datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc),
            shade_fraction=0.35,
            shade_observed_at=datetime(2026, 6, 1, 10, 0, tzinfo=timezone.utc)))
        r = client.get(self.URL, params={"tracker_id": self.TID})
        assert r.status_code == 200
        shade = r.json()["crop_shade"]
        assert shade["fraction"] == pytest.approx(0.35)
        assert shade["observed_at"].startswith("2026-06-01T10:00:00")
        assert mock.call_args.args[1] == TENANT
        assert mock.call_args.args[2] == "urn:ngsi-ld:AgriParcel:p1"

    def test_crop_shade_none_without_parcel(self, client, orion_world, monkeypatch):
        t = make_tracker()
        del t["hasAgriParcel"]
        orion_world.add(t)
        mock = self._stub(monkeypatch, None)
        r = client.get(self.URL, params={"tracker_id": self.TID})
        assert r.status_code == 200
        assert r.json()["crop_shade"] is None
        mock.assert_not_called()

    def test_crop_shade_none_without_shade(self, client, orion_world, monkeypatch):
        from datetime import datetime, timezone
        from app.services.water_stress_reader import CropHealthState
        orion_world.add(make_tracker())
        self._stub(monkeypatch, CropHealthState(
            0.4, "iot_sensor", datetime(2026, 6, 1, tzinfo=timezone.utc), None))
        assert client.get(self.URL, params={"tracker_id": self.TID}).json()["crop_shade"] is None

    def test_crop_shade_none_without_state(self, client, orion_world, monkeypatch):
        orion_world.add(make_tracker())
        self._stub(monkeypatch, None)
        assert client.get(self.URL, params={"tracker_id": self.TID}).json()["crop_shade"] is None

    def test_crop_shade_shown_without_stress_observed_at(self, client, orion_world, monkeypatch):
        from datetime import datetime, timezone
        from app.services.water_stress_reader import CropHealthState
        orion_world.add(make_tracker())
        self._stub(monkeypatch, CropHealthState(
            None, None, None, 0.5, datetime(2026, 6, 1, 9, 0, tzinfo=timezone.utc)))
        shade = client.get(self.URL, params={"tracker_id": self.TID}).json()["crop_shade"]
        assert shade["fraction"] == pytest.approx(0.5)
        assert shade["observed_at"].startswith("2026-06-01T09:00:00")

    def test_crop_shade_none_when_undated(self, client, orion_world, monkeypatch):
        from app.services.water_stress_reader import CropHealthState
        orion_world.add(make_tracker())
        self._stub(monkeypatch, CropHealthState(None, None, None, 0.5))
        assert client.get(self.URL, params={"tracker_id": self.TID}).json()["crop_shade"] is None


PARK = "urn:ngsi-ld:GreenEnergyGenerator:park1"


def _park():
    return {"id": PARK, "type": "GreenEnergyGenerator",
            "name": {"type": "Property", "value": "P1"},
            "generationSources": {"type": "Property", "value": ["solar"]},
            "hasAgriParcel": {"type": "Relationship", "object": "urn:ngsi-ld:AgriParcel:p1"}}


class TestParkSettings:
    """Algorithm and signal mapping are chosen per park; the per-tracker routes are gone."""

    def test_algorithm_preset_resolved_and_appended_on_park(self, client, orion_world):
        orion_world.add(_park())
        r = client.patch(f"{API}/parks/{PARK}/algorithm", json={"activeAlgorithm": {"id": "wind_barrier"}})
        assert r.status_code == 200
        tenant, eid, attrs = orion_world.appended[-1]
        assert (tenant, eid) == (TENANT, PARK)
        assert attrs["activeAlgorithm"]["value"]["if"]  # resolved logic, not the id

    def test_algorithm_unknown_preset_400(self, client, orion_world):
        orion_world.add(_park())
        r = client.patch(f"{API}/parks/{PARK}/algorithm", json={"activeAlgorithm": {"id": "nope"}})
        assert r.status_code == 400

    def test_signal_mapping_appended_on_park(self, client, orion_world):
        orion_world.add(_park())
        body = {"signalMapping": [
            {"contextKey": "weather.ghi", "entityId": "urn:ngsi-ld:WeatherObserved:w1", "attribute": "solarRadiation"}]}
        r = client.patch(f"{API}/parks/{PARK}/signal-mapping", json=body)
        assert r.status_code == 200
        _, eid, attrs = orion_world.appended[-1]
        assert eid == PARK
        assert attrs["signalMapping"]["value"][0]["contextKey"] == "weather.ghi"

    def test_old_park_type_is_read_only(self, client, orion_world):
        orion_world.add({"id": "urn:ngsi-ld:AgriSolarPark:old", "type": "AgriSolarPark"})
        r = client.patch(f"{API}/parks/urn:ngsi-ld:AgriSolarPark:old/algorithm",
                         json={"activeAlgorithm": {"id": "wind_barrier"}})
        assert r.status_code == 409
        assert orion_world.appended == []

    @pytest.mark.parametrize("route", ["algorithm", "signal-mapping"])
    def test_per_tracker_routes_gone(self, client, orion_world, route):
        orion_world.add(make_tracker())
        r = client.patch(f"{API}/trackers/urn:ngsi-ld:AgriEnergyTracker:t1/{route}", json={})
        assert r.status_code == 410
        assert orion_world.appended == []

    def test_patch_orion_down_502(self, client, orion_world):
        orion_world.fail_all = True
        r = client.patch(f"{API}/parks/{PARK}/algorithm", json={"activeAlgorithm": {"id": "wind_barrier"}})
        assert r.status_code == 502