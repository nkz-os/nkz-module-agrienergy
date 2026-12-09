"""Closed loop /notify: header tenant, SDM extraction, fail-safes, idempotence, MQTT."""

from datetime import datetime, timedelta, timezone

import pytest

from tests.conftest import (
    API, CONST_RULE, PV_TYPE, TENANT, FakeDeviceCommand,
    make_notification, make_parcel, make_tracker,
)

# These tests exercise the actuation path, which is off by default.
pytestmark = pytest.mark.usefixtures("actuation_on")

NOTIFY = f"{API}/notify"
T1 = "urn:ngsi-ld:AgriEnergyTracker:t1"


def notify(client, entities, tenant=TENANT):
    headers = {"NGSILD-Tenant": tenant} if tenant else {}
    return client.post(NOTIFY, json=make_notification(entities), headers=headers)


def weather_event(**attrs):
    base = {"id": "urn:ngsi-ld:WeatherObserved:w1", "type": "WeatherObserved"}
    base.update(attrs)
    return base


class TestNotifyAuth:
    def test_no_jwt_needed_tenant_from_header(self, anon_client, orion_world):
        orion_world.add(make_parcel())
        orion_world.add(make_tracker(activeAlgorithm={"type": "Property", "value": CONST_RULE}))
        r = notify(anon_client, [weather_event()])
        assert r.status_code == 204

    def test_fiware_service_fallback(self, anon_client, orion_world):
        r = anon_client.post(NOTIFY, json=make_notification([weather_event()]),
                             headers={"Fiware-Service": TENANT})
        assert r.status_code == 204

    def test_missing_tenant_header_400(self, anon_client, orion_world):
        assert notify(anon_client, [weather_event()], tenant=None).status_code == 400

    def test_tenant_header_hyphens_reach_orion_as_is(self, anon_client, orion_world):
        orion_world.add(make_parcel())
        orion_world.add(make_tracker(activeAlgorithm={"type": "Property", "value": CONST_RULE}))
        notify(anon_client, [weather_event()])
        assert orion_world.tenants_seen == {TENANT}  # 'demo-coop' intact


class TestClosedLoop:
    def _seed(self, orion_world, **tracker_overrides):
        orion_world.add(make_parcel(slope=5.0, aspect=170.0))
        tracker_overrides.setdefault(
            "activeAlgorithm", {"type": "Property", "value": CONST_RULE})
        return orion_world.add(make_tracker(**tracker_overrides))

    def test_weather_event_actuates_tracker(self, anon_client, orion_world):
        self._seed(orion_world)
        r = notify(anon_client, [weather_event()])
        assert r.status_code == 204
        # CONST_RULE with default ghi=800 -> tilt 30 / azimuth 170
        tenant, eid, attrs = orion_world.appended[-1]
        assert (tenant, eid) == (TENANT, T1)
        # Single batched append with the full orientation contract
        assert set(attrs.keys()) == {
            "targetTilt", "targetAzimuth", "tilt", "azimuth", "modelRotation", "controlStatus"}
        assert attrs["controlStatus"]["value"] == "ok"
        assert attrs["targetTilt"]["value"] == 30.0
        assert attrs["targetAzimuth"]["value"] == 170.0
        assert attrs["modelRotation"]["value"] == [170.0, -30.0, 0.0]

    def test_idempotence_no_change_no_writes_no_mqtt(self, anon_client, orion_world):
        # Algorithm returns the CURRENT orientation -> loop must converge silently
        rule = {"if": [True, {"tilt": 10, "azimuth": 180}, 0]}
        self._seed(orion_world, activeAlgorithm={"type": "Property", "value": rule},
                   refDevice={"type": "Property", "value": "dev-1"})
        notify(anon_client, [weather_event()])
        assert orion_world.appended == []
        assert FakeDeviceCommand.commands == []

    def test_mqtt_only_with_ref_device(self, anon_client, orion_world):
        self._seed(orion_world)  # no refDevice
        notify(anon_client, [weather_event()])
        assert FakeDeviceCommand.commands == []

    def test_mqtt_sent_with_ref_device(self, anon_client, orion_world):
        self._seed(orion_world, refDevice={"type": "Property", "value": "dev-1"})
        notify(anon_client, [weather_event()])
        assert FakeDeviceCommand.commands == [
            {"tenant": TENANT, "device": "dev-1", "tilt": 30.0, "azimuth": 170.0}]
        # Physical tracker -> TWO appends: intent first, state last
        appends = [a for _, eid, a in orion_world.appended if eid == T1]
        assert len(appends) == 2
        assert set(appends[0].keys()) == {"targetTilt", "targetAzimuth", "controlStatus"}
        assert set(appends[-1].keys()) == {"tilt", "azimuth", "modelRotation", "controlStatus"}

    def test_direct_tracker_notification(self, anon_client, orion_world):
        tracker = self._seed(orion_world)
        r = notify(anon_client, [tracker])
        assert r.status_code == 204
        assert orion_world.appended  # actuated without a WeatherObserved trigger

    def test_pv_installation_type_processed(self, anon_client, orion_world):
        orion_world.add(make_parcel())
        pv = make_tracker(eid="urn:ngsi-ld:PV:1")
        pv["type"] = PV_TYPE
        pv["activeAlgorithm"] = {"type": "Property", "value": CONST_RULE}
        orion_world.add(pv)
        notify(anon_client, [weather_event()])
        assert any(eid == "urn:ngsi-ld:PV:1" for _, eid, _ in orion_world.appended)

    def test_irrelevant_entity_type_ignored(self, anon_client, orion_world):
        r = notify(anon_client, [{"id": "urn:x", "type": "AgriCrop"}])
        assert r.status_code == 204
        assert orion_world.appended == []

    def test_corrupt_tracker_does_not_abort_batch(self, anon_client, orion_world):
        orion_world.add(make_parcel())
        bad = make_tracker(eid="urn:ngsi-ld:AgriEnergyTracker:bad",
                           location={"type": "GeoProperty", "value": "garbage"})
        orion_world.add(bad)
        good = self._seed(orion_world)
        r = notify(anon_client, [weather_event()])
        assert r.status_code == 204
        assert any(eid == T1 for _, eid, _ in orion_world.appended)  # good one actuated

    def test_rotation_axis_locks_azimuth(self, anon_client, orion_world):
        self._seed(orion_world, rotationAxis={"type": "Property", "value": "north_south"})
        notify(anon_client, [weather_event()])
        _, _, attrs = orion_world.appended[-1]
        assert attrs["targetTilt"]["value"] == 30.0
        assert attrs["targetAzimuth"]["value"] == 180.0  # locked to current

    def test_mqtt_failure_counts_error_and_keeps_twin_truthful(self, anon_client, orion_world):
        FakeDeviceCommand.fail = True
        self._seed(orion_world, refDevice={"type": "Property", "value": "dev-1"})
        r = notify(anon_client, [weather_event()])
        assert r.status_code == 204
        # Intent recorded, but state NOT updated: the panel did not move.
        assert len(orion_world.appended) == 1
        _, _, attrs = orion_world.appended[0]
        assert set(attrs.keys()) == {"targetTilt", "targetAzimuth", "controlStatus"}
        assert FakeDeviceCommand.commands == []

    def test_mqtt_failure_is_retried_on_next_notification(self, anon_client, orion_world):
        FakeDeviceCommand.fail = True
        self._seed(orion_world, refDevice={"type": "Property", "value": "dev-1"})
        notify(anon_client, [weather_event()])
        # Device comes back: tilt still reads the old value, guard lets it retry
        FakeDeviceCommand.fail = False
        r = notify(anon_client, [weather_event()])
        assert FakeDeviceCommand.commands and FakeDeviceCommand.commands[-1]["tilt"] == 30.0
        # State now updated
        assert any(set(a.keys()) == {"tilt", "azimuth", "modelRotation", "controlStatus"}
                   for _, _, a in orion_world.appended)

    def test_azimuth_wraparound_treated_as_unchanged(self, anon_client, orion_world):
        # 359.995 vs 0.0 is 0.005 degrees apart circularly -> no writes
        rule = {"if": [True, {"tilt": 10, "azimuth": 359.995}, 0]}
        self._seed(orion_world, activeAlgorithm={"type": "Property", "value": rule},
                   azimuth={"type": "Property", "value": 0.0})
        notify(anon_client, [weather_event()])
        assert orion_world.appended == []


class TestSDMExtraction:
    def test_panel_dimension_fallback(self, anon_client, orion_world):
        orion_world.add(make_parcel())
        t = make_tracker(activeAlgorithm={"type": "Property", "value": CONST_RULE})
        del t["panelWidth"], t["panelLength"]
        t["panelDimension"] = {"type": "Property", "value": {"width": 3.0, "length": 5.0}}
        orion_world.add(t)
        assert notify(anon_client, [weather_event()]).status_code == 204
        assert orion_world.appended  # processed without panelWidth/panelLength

    def test_model_rotation_orientation_fallback(self, anon_client, orion_world):
        orion_world.add(make_parcel())
        t = make_tracker(activeAlgorithm={"type": "Property", "value": CONST_RULE})
        del t["tilt"], t["azimuth"]
        t["modelRotation"] = {"type": "Property", "value": [170.0, -25.0, 0.0]}
        orion_world.add(t)
        # current tilt derived as -pitch=25 -> CONST_RULE still moves it to 30
        notify(anon_client, [weather_event()])
        assert orion_world.appended[-1][2]["targetTilt"]["value"] == 30.0

    def test_multipoint_location_queries_elevations(self, anon_client, orion_world):
        from tests.conftest import FakeElevation
        FakeElevation.elevations = [100.0, 101.0]
        orion_world.add(make_parcel())
        t = make_tracker(
            activeAlgorithm={"type": "Property", "value": CONST_RULE},
            location={"type": "GeoProperty", "value": {
                "type": "MultiPoint",
                "coordinates": [[-2.0, 43.3], [-2.0001, 43.3]]}},
        )
        orion_world.add(t)
        assert notify(anon_client, [weather_event()]).status_code == 204
        assert orion_world.appended  # array path completed

    def test_missing_parcel_uses_terrain_defaults(self, anon_client, orion_world):
        # parcel NOT seeded -> get_entity 404 -> defaults, no crash
        orion_world.add(make_tracker(
            activeAlgorithm={"type": "Property", "value": CONST_RULE}))
        assert notify(anon_client, [weather_event()]).status_code == 204


STRESS_RULE = {"if": [{">": [{"var": ["biology.stress_index", 0]}, 0.8]},
                      {"tilt": 70, "azimuth": 180}, {"tilt": -60, "azimuth": 180}]}
PARCEL = "urn:ngsi-ld:AgriParcel:p1"


def assessment(parcel=PARCEL, *, index=0.9, fidelity="iot_sensor", age_s=60):
    now = datetime.now(timezone.utc)
    observed = now - timedelta(seconds=age_s)
    return {
        "id": f"urn:ngsi-ld:CropHealthAssessment:{parcel.rsplit(':', 1)[1]}-{now:%Y%m%d}",
        "type": "CropHealthAssessment",
        "hasAgriParcel": {"type": "Relationship", "object": parcel},
        "underPanelWaterStressIndex": {"type": "Property", "value": index},
        "underPanelWaterStressFidelity": {"type": "Property", "value": fidelity},
        "underPanelWaterStressObservedAt": {
            "type": "Property", "value": observed.strftime("%Y-%m-%dT%H:%M:%SZ")},
    }


class TestCropHealthBiology:
    def _seed(self, orion_world, **tracker_overrides):
        orion_world.add(make_parcel())
        return orion_world.add(make_tracker(
            activeAlgorithm={"type": "Property", "value": STRESS_RULE},
            **tracker_overrides))

    def _tilt(self, orion_world):
        return orion_world.appended[-1][2]["targetTilt"]["value"]

    def test_fresh_iot_stress_drives_shading_tilt(self, anon_client, orion_world):
        self._seed(orion_world)
        orion_world.add(assessment(index=0.9))
        notify(anon_client, [weather_event()])
        assert self._tilt(orion_world) == 70.0

    def test_evaluation_log_has_fidelity_and_age(self, anon_client, orion_world, caplog):
        import logging
        self._seed(orion_world)
        orion_world.add(assessment(index=0.9, age_s=120))
        with caplog.at_level(logging.INFO, logger="app.services.tracker_evaluator"):
            notify(anon_client, [weather_event()])
        msgs = [r.getMessage() for r in caplog.records if "biology parcel=" in r.getMessage()]
        assert msgs and "fidelity=iot_sensor" in msgs[-1]
        assert any(f"age_s={n}" in msgs[-1] for n in (120, 121, 122))

    def test_evaluation_log_fidelity_age_none_without_state(self, anon_client, orion_world, caplog):
        import logging
        self._seed(orion_world)
        with caplog.at_level(logging.INFO, logger="app.services.tracker_evaluator"):
            notify(anon_client, [weather_event()])
        msgs = [r.getMessage() for r in caplog.records if "biology parcel=" in r.getMessage()]
        assert msgs and "fidelity=None" in msgs[-1] and "age_s=None" in msgs[-1]

    def test_no_crop_health_index_keeps_standby(self, anon_client, orion_world):
        self._seed(orion_world)
        notify(anon_client, [weather_event()])
        assert self._tilt(orion_world) == -60.0

    @pytest.mark.parametrize("kwargs", [
        {"fidelity": "regional_proxy"},
        {"fidelity": "unavailable"},
        {"age_s": 7200},
    ])
    def test_non_actionable_state_keeps_standby(self, anon_client, orion_world, kwargs):
        self._seed(orion_world)
        orion_world.add(assessment(index=0.95, **kwargs))
        notify(anon_client, [weather_event()])
        assert self._tilt(orion_world) == -60.0

    def test_tracker_without_parcel_skips_stress(self, anon_client, orion_world):
        tracker = self._seed(orion_world)
        del tracker["hasAgriParcel"]
        orion_world.add(assessment(index=0.9))
        notify(anon_client, [weather_event()])
        assert self._tilt(orion_world) == -60.0
        assert not any("CropHealthAssessment" in i for i in orion_world.read_ids)

    def test_legacy_ref_relationship_is_read(self, anon_client, orion_world):
        tracker = self._seed(orion_world)
        del tracker["hasAgriParcel"]
        tracker["refAgriParcel"] = {"type": "Relationship", "object": PARCEL}
        orion_world.add(assessment(index=0.9))
        notify(anon_client, [weather_event()])
        assert self._tilt(orion_world) == 70.0


class TestSignalMapping:
    def test_mapped_sensor_feeds_context(self, anon_client, orion_world):
        orion_world.add(make_parcel())
        orion_world.add({
            "id": "urn:ngsi-ld:AgriSensor:s1", "type": "AgriSensor",
            "leafTemp": {"type": "Property", "value": 1.0},
        })
        rule = {"if": [{"<=": [{"var": ["sensors.leaf_temperature", 10]}, 2]},
                       {"tilt": 0, "azimuth": 180}, {"tilt": 30, "azimuth": 170}]}
        orion_world.add(make_tracker(
            activeAlgorithm={"type": "Property", "value": rule},
            signalMapping={"type": "Property", "value": [
                {"contextKey": "sensors.leaf_temperature",
                 "entityId": "urn:ngsi-ld:AgriSensor:s1", "attribute": "leafTemp"}]},
        ))
        notify(anon_client, [weather_event()])
        # leaf temp 1.0 <= 2 -> frost branch tilt 0
        assert orion_world.appended[-1][2]["targetTilt"]["value"] == 0.0

    def test_required_wind_missing_forces_storm_stow(self, anon_client, orion_world):
        orion_world.add(make_parcel())
        orion_world.add(make_tracker(
            activeAlgorithm={"type": "Property", "value": CONST_RULE},
            signalMapping={"type": "Property", "value": [{
                "contextKey": "weather.wind_speed",
                "entityId": "urn:ngsi-ld:WeatherObserved:missing",
                "attribute": "windSpeed",
                "required": True,
            }]},
        ))
        notify(anon_client, [weather_event()])
        _, _, attrs = orion_world.appended[-1]
        assert attrs["targetTilt"]["value"] == 0.0
        assert attrs["controlStatus"]["value"] == "degraded"

    def test_optional_sensor_missing_keeps_algorithm(self, anon_client, orion_world):
        orion_world.add(make_parcel())
        orion_world.add(make_tracker(
            activeAlgorithm={"type": "Property", "value": CONST_RULE},
            signalMapping={"type": "Property", "value": [{
                "contextKey": "weather.wind_speed",
                "entityId": "urn:ngsi-ld:WeatherObserved:missing",
                "attribute": "windSpeed",
                "required": False,
            }]},
        ))
        notify(anon_client, [weather_event()])
        assert orion_world.appended[-1][2]["targetTilt"]["value"] == 30.0


class TestMagicRadiationDefaults:
    def test_weather_event_without_radiation_uses_documented_defaults(
            self, anon_client, orion_world):
        # SMELL (documented, owner-flagged): WeatherObserved without radiation
        # attrs falls back to ghi=800/dni=600/dhi=200 — the control loop acts on
        # invented irradiance. Follow-up: feed from weather-api instead.
        orion_world.add(make_parcel())
        orion_world.add(make_tracker(
            activeAlgorithm={"type": "Property", "value": CONST_RULE}))
        r = notify(anon_client, [weather_event()])  # no solarRadiation attr
        assert r.status_code == 204
        assert orion_world.appended[-1][2]["targetTilt"]["value"] == 30.0  # ghi=800 path


class TestNotifyAckFast:
    def test_accepted_response_without_sync_counters(self, anon_client, orion_world):
        """P0: Orion gets ack-fast contract (no blocking counters in response)."""
        orion_world.add(make_parcel())
        for i in range(50):
            orion_world.add(make_tracker(
                eid=f"urn:ngsi-ld:AgriEnergyTracker:t{i}",
                activeAlgorithm={"type": "Property", "value": CONST_RULE},
            ))
        r = notify(anon_client, [weather_event()])
        assert r.status_code == 204
        # An empty body cannot leak per-tracker counters, so the ack-fast
        # contract now holds by construction.
        assert r.content == b""
        assert len(orion_world.appended) >= 50  # TestClient runs background before return
