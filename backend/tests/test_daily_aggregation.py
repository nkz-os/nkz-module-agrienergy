"""Daily aggregation worker tests."""

from datetime import date

import pytest

from app.services.daily_aggregation import aggregate_tracker_day
from tests.conftest import OrionWorld, FakeOrionClient


class FakeTimeseries:
    def __init__(self, points: list[dict]):
        self.points = points
        self.calls: list[str] = []

    async def fetch_power_series(self, entity_id, since, until, limit=5000):
        self.calls.append(entity_id)
        return list(self.points)

    async def close(self):
        pass


class FakeFinBridge:
    def __init__(self):
        self.emitted: list[dict] = []

    async def emit_daily_aggregation(self, **kwargs):
        self.emitted.append(kwargs)
        return "emitted"


@pytest.mark.asyncio
async def test_aggregate_emits_wh_and_updates_orion(monkeypatch):
    world = OrionWorld()
    orion = FakeOrionClient(world, "tenant-a")
    tracker = {
        "id": "urn:ngsi-ld:AgriEnergyTracker:t1",
        "hasAgriParcel": {"object": "urn:ngsi-ld:AgriParcel:p1"},
    }
    points = [
        {"ts": "2026-06-25T10:00:00Z", "value": 500.0},
        {"ts": "2026-06-25T11:00:00Z", "value": 500.0},
    ]
    ts = FakeTimeseries(points)
    fin = FakeFinBridge()

    def fake_get_orion(tenant_id):
        return FakeOrionClient(world, tenant_id)

    monkeypatch.setattr("app.services.daily_aggregation.get_orion", fake_get_orion)

    result = await aggregate_tracker_day(
        "tenant-a", tracker, date(2026, 6, 25), ts, fin,
    )
    assert result["generation_wh"] == 500.0
    assert result["finbridge"] == "emitted"
    assert fin.emitted[0]["generation_wh"] == 500.0
    assert fin.emitted[0]["aggregation_date"] == date(2026, 6, 25)
    assert world.appended
    _, eid, attrs = world.appended[-1]
    assert eid == tracker["id"]
    assert attrs["dailyGenerationWh"]["value"] == 500.0


@pytest.mark.asyncio
async def test_aggregate_skips_without_series():
    ts = FakeTimeseries([])
    fin = FakeFinBridge()
    tracker = {
        "id": "urn:ngsi-ld:AgriEnergyTracker:t1",
        "hasAgriParcel": {"object": "urn:ngsi-ld:AgriParcel:p1"},
    }
    result = await aggregate_tracker_day(
        "tenant-a", tracker, date(2026, 6, 25), ts, fin,
        write_orion=False,
    )
    assert result["skipped"] is True
    assert fin.emitted == []


@pytest.mark.asyncio
@pytest.mark.parametrize("etype", ["SolarTracker", "PhotovoltaicDevice"])
async def test_new_sdm_types_get_no_broker_snapshot(monkeypatch, etype):
    """The daily Wh is computed and emitted, but never written onto an SDM type."""
    world = OrionWorld()
    monkeypatch.setattr("app.services.daily_aggregation.get_orion", lambda t: FakeOrionClient(world, t))
    tracker = {"id": f"urn:ngsi-ld:{etype}:t1", "type": etype,
               "hasAgriParcel": {"object": "urn:ngsi-ld:AgriParcel:p1"}}
    ts = FakeTimeseries([{"ts": "2026-06-25T10:00:00Z", "value": 500.0},
                         {"ts": "2026-06-25T11:00:00Z", "value": 500.0}])
    fin = FakeFinBridge()
    result = await aggregate_tracker_day("tenant-a", tracker, date(2026, 6, 25), ts, fin)
    assert result["generation_wh"] == 500.0
    assert fin.emitted
    assert world.appended == []


# --- A reader failure is not "no data" (PND-245) ---------------------------------

from app.services.timeseries_client import TimeseriesReadError


class FailingTimeseries(FakeTimeseries):
    def __init__(self):
        super().__init__([])

    async def fetch_power_series(self, entity_id, since, until, limit=5000):
        self.calls.append(entity_id)
        raise TimeseriesReadError(401, entity_id)


@pytest.mark.asyncio
async def test_a_failed_read_is_reported_not_skipped(monkeypatch):
    world = OrionWorld()
    monkeypatch.setattr("app.services.daily_aggregation.get_orion",
                        lambda tenant_id: FakeOrionClient(world, tenant_id))
    tracker = {"id": "urn:ngsi-ld:AgriEnergyTracker:t1",
               "hasAgriParcel": {"object": "urn:ngsi-ld:AgriParcel:p1"}}
    fin = FakeFinBridge()

    result = await aggregate_tracker_day("tenant-a", tracker, date(2026, 6, 25), FailingTimeseries(), fin)

    assert result["read_error"] == 401
    assert "generation_wh" not in result
    assert fin.emitted == []
    assert not world.appended


@pytest.mark.asyncio
async def test_a_failed_read_makes_the_run_an_error(monkeypatch):
    import app.services.daily_aggregation as agg

    async def tenant_run(tenant_id, target_day=None):
        failed = 1 if tenant_id == "tenant-b" else 0
        return {"tenant_id": tenant_id, "trackers_processed": 2, "read_errors": failed, "results": []}

    monkeypatch.setattr(agg, "run_tenant_daily_aggregation", tenant_run)
    result = await agg.run_daily_aggregation(["tenant-a", "tenant-b"])
    assert result["status"] == "error"
    assert result["read_errors"] == 1

    async def clean_run(tenant_id, target_day=None):
        return {"tenant_id": tenant_id, "trackers_processed": 1, "read_errors": 0, "results": []}

    monkeypatch.setattr(agg, "run_tenant_daily_aggregation", clean_run)
    assert (await agg.run_daily_aggregation(["tenant-a"]))["status"] == "ok"


@pytest.mark.asyncio
async def test_the_tenant_summary_counts_failed_reads(monkeypatch):
    import app.services.daily_aggregation as agg

    world = OrionWorld()
    for n in (1, 2):
        world.add({"id": f"urn:ngsi-ld:AgriEnergyTracker:t{n}", "type": "AgriEnergyTracker",
                   "hasAgriParcel": {"type": "Relationship", "object": "urn:ngsi-ld:AgriParcel:p1"}})
    monkeypatch.setattr(agg, "get_orion", lambda tenant_id: FakeOrionClient(world, tenant_id))
    monkeypatch.setattr(agg, "TimeseriesReaderClient", lambda tenant_id: FailingTimeseries())
    monkeypatch.setattr(agg, "FinBridgeEmitter", FakeFinBridge)

    summary = await agg.run_tenant_daily_aggregation("tenant-a", date(2026, 6, 25))
    assert summary["trackers_processed"] == 2
    assert summary["read_errors"] == 2
    assert summary["finbridge_emitted"] == 0


def test_the_internal_replay_says_error_when_reads_failed(monkeypatch):
    from fastapi.testclient import TestClient

    import app.api.internal as internal
    from app.main import app

    from types import SimpleNamespace

    monkeypatch.setattr("app.middleware.internal_auth.get_settings",
                        lambda: SimpleNamespace(internal_service_secret="test-internal-secret"))

    async def tenant_run(tenant_id, target_day=None):
        return {"tenant_id": tenant_id, "trackers_processed": 1, "read_errors": 1, "results": []}

    monkeypatch.setattr(internal, "run_tenant_daily_aggregation", tenant_run)
    r = TestClient(app).post("/api/agrienergy/internal/daily-aggregation?tenant_id=tenant-a",
                             headers={"X-Internal-Service-Secret": "test-internal-secret"})
    assert r.status_code == 200
    assert r.json()["status"] == "error"


class ByEntityTimeseries(FakeTimeseries):
    """Fails for the entities in ``failing``; returns ``points`` for the others."""

    def __init__(self, points, failing):
        super().__init__(points)
        self.failing = set(failing)

    async def fetch_power_series(self, entity_id, since, until, limit=5000):
        self.calls.append(entity_id)
        if entity_id in self.failing:
            raise TimeseriesReadError(503, entity_id)
        return list(self.points)


TRACKER_WITH_DEVICE = {
    "id": "urn:ngsi-ld:AgriEnergyTracker:t1",
    "hasAgriParcel": {"object": "urn:ngsi-ld:AgriParcel:p1"},
    "hasDevice": {"type": "Relationship", "object": "urn:ngsi-ld:Device:meter-1"},
}
DAY_POINTS = [{"ts": "2026-06-25T10:00:00Z", "value": 500.0}, {"ts": "2026-06-25T11:00:00Z", "value": 500.0}]


@pytest.mark.asyncio
async def test_a_failed_tracker_read_still_tries_its_device(monkeypatch):
    world = OrionWorld()
    monkeypatch.setattr("app.services.daily_aggregation.get_orion",
                        lambda tenant_id: FakeOrionClient(world, tenant_id))
    ts = ByEntityTimeseries(DAY_POINTS, failing={TRACKER_WITH_DEVICE["id"]})

    result = await aggregate_tracker_day("tenant-a", TRACKER_WITH_DEVICE, date(2026, 6, 25), ts, FakeFinBridge())

    assert ts.calls == [TRACKER_WITH_DEVICE["id"], "urn:ngsi-ld:Device:meter-1"]
    assert result["generation_wh"] == 500.0
    assert result["source_entity"] == "urn:ngsi-ld:Device:meter-1"
    assert "read_error" not in result


@pytest.mark.asyncio
async def test_a_failed_read_with_no_data_elsewhere_is_an_error(monkeypatch):
    world = OrionWorld()
    monkeypatch.setattr("app.services.daily_aggregation.get_orion",
                        lambda tenant_id: FakeOrionClient(world, tenant_id))
    ts = ByEntityTimeseries([], failing={TRACKER_WITH_DEVICE["id"]})

    result = await aggregate_tracker_day("tenant-a", TRACKER_WITH_DEVICE, date(2026, 6, 25), ts, FakeFinBridge())

    assert ts.calls == [TRACKER_WITH_DEVICE["id"], "urn:ngsi-ld:Device:meter-1"]
    assert result["read_error"] == 503
