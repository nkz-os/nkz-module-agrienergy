"""The daily totals go to the aggregation webhook only when its address is configured."""

from datetime import date
from types import SimpleNamespace

import pytest

import app.services.finbridge_client as fb
from app.services.daily_aggregation import aggregate_tracker_day
from tests.conftest import OrionWorld, FakeOrionClient


class RecordingHttp:
    """Stands in for httpx.AsyncClient and records every POST."""

    posts: list[tuple[str, dict]] = []
    status_code = 200

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, json=None):
        RecordingHttp.posts.append((url, json))
        return SimpleNamespace(status_code=RecordingHttp.status_code)


@pytest.fixture
def http(monkeypatch):
    RecordingHttp.posts = []
    RecordingHttp.status_code = 200
    monkeypatch.setattr(fb.httpx, "AsyncClient", RecordingHttp)
    return RecordingHttp


def _emitter(monkeypatch, url):
    monkeypatch.setattr(fb, "get_settings", lambda: SimpleNamespace(agrienergy_n8n_webhook_url=url))
    return fb.FinBridgeEmitter()


async def _emit(emitter):
    return await emitter.emit_daily_aggregation(
        tenant_id="tenant-a", tracker_id="urn:ngsi-ld:AgriEnergyTracker:t1",
        generation_wh=500.0, aggregation_date=date(2026, 6, 25),
    )


@pytest.mark.parametrize("url", ["", "   ", None])
async def test_nothing_is_sent_without_a_configured_address(monkeypatch, http, url):
    outcome = await _emit(_emitter(monkeypatch, url))
    assert http.posts == []
    assert outcome == "not_configured"


async def test_the_configured_address_receives_the_total(monkeypatch, http):
    outcome = await _emit(_emitter(monkeypatch, " https://hooks.example.test/agg "))
    assert [url for url, _ in http.posts] == ["https://hooks.example.test/agg"]
    assert http.posts[0][1]["generation_wh"] == 500.0
    assert outcome == "emitted"


async def test_a_refused_post_is_reported_as_failed(monkeypatch, http):
    http.status_code = 500
    outcome = await _emit(_emitter(monkeypatch, "https://hooks.example.test/agg"))
    assert len(http.posts) == 1
    assert outcome == "failed"


async def test_an_unreachable_address_is_reported_as_failed(monkeypatch):
    class Unreachable(RecordingHttp):
        async def post(self, url, json=None):
            raise fb.httpx.ConnectError("unreachable")

    monkeypatch.setattr(fb.httpx, "AsyncClient", Unreachable)
    outcome = await _emit(_emitter(monkeypatch, "https://hooks.example.test/agg"))
    assert outcome == "failed"


async def test_the_tracker_result_keeps_what_the_webhook_answered(monkeypatch, http):
    world = OrionWorld()
    monkeypatch.setattr("app.services.daily_aggregation.get_orion",
                        lambda tenant_id: FakeOrionClient(world, tenant_id))

    class Series:
        async def fetch_power_series(self, entity_id, since, until, limit=5000):
            return [{"ts": "2026-06-25T10:00:00Z", "value": 500.0},
                    {"ts": "2026-06-25T11:00:00Z", "value": 500.0}]

    tracker = {"id": "urn:ngsi-ld:AgriEnergyTracker:t1", "type": "AgriEnergyTracker",
               "hasAgriParcel": {"object": "urn:ngsi-ld:AgriParcel:p1"}}
    result = await aggregate_tracker_day("tenant-a", tracker, date(2026, 6, 25), Series(),
                                         _emitter(monkeypatch, ""))
    assert http.posts == []
    assert result["finbridge"] == "not_configured"
