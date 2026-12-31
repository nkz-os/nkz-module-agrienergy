"""TimeseriesReaderClient auth header tests."""

from unittest.mock import patch

from app.services.timeseries_client import TimeseriesReaderClient


def test_delegated_tenant_headers_when_service_jwt():
    with patch(
        "app.services.timeseries_client.obtain_worker_service_jwt",
        return_value="svc-jwt",
    ):
        client = TimeseriesReaderClient("tenant-a")
    headers = client._headers()
    assert headers["Authorization"] == "Bearer svc-jwt"
    assert headers["X-Delegated-Tenant-ID"] == "tenant-a"
    assert "X-Tenant-ID" not in headers
    assert "X-Auth-Signature" not in headers


def test_static_token_uses_hmac_when_not_delegated(monkeypatch):
    monkeypatch.setenv("WORKER_BEARER_TOKEN", "user-jwt")
    monkeypatch.setenv("HMAC_SECRET", "test-secret")
    monkeypatch.delenv("WORKER_USE_DELEGATED_TENANT", raising=False)
    client = TimeseriesReaderClient("tenant-b")
    headers = client._headers()
    assert headers["X-Tenant-ID"] == "tenant-b"
    assert "X-Delegated-Tenant-ID" not in headers
    assert headers["X-Auth-Signature"].count(":") == 1


# --- A reader failure is not "no data" (PND-245) ---------------------------------

from datetime import datetime, timezone

import httpx
import pytest

from app.services.platform_hmac import generate_hmac_signature
from app.services.timeseries_client import TimeseriesReadError

DAY_START = datetime(2026, 6, 25, tzinfo=timezone.utc)
DAY_END = datetime(2026, 6, 26, tzinfo=timezone.utc)
ENTITY = "urn:ngsi-ld:Device:tenant-a:meter-1"


def _client_with(monkeypatch, handler, *, token="user-jwt"):
    monkeypatch.delenv("WORKER_USE_DELEGATED_TENANT", raising=False)
    if token:
        monkeypatch.setenv("WORKER_BEARER_TOKEN", token)
    else:
        monkeypatch.delenv("WORKER_BEARER_TOKEN", raising=False)
    with patch("app.services.timeseries_client.obtain_worker_service_jwt", return_value=None):
        client = TimeseriesReaderClient("tenant-a", base_url="http://reader")
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return client


def _series(attr):
    return {"timestamps": ["2026-06-25T10:00:00Z", "2026-06-25T11:00:00Z"],
            "attributes": {attr: [500.0, 700.0]}}


@pytest.mark.parametrize("status", [401, 403, 500, 503])
async def test_a_refused_or_failed_read_raises(monkeypatch, status):
    client = _client_with(monkeypatch, lambda req: httpx.Response(status, json={"error": "x"}))
    with pytest.raises(TimeseriesReadError) as err:
        await client.fetch_power_series(ENTITY, DAY_START, DAY_END)
    assert err.value.status == status


async def test_an_unreachable_reader_raises(monkeypatch):
    def handler(req):
        raise httpx.ConnectError("refused", request=req)

    client = _client_with(monkeypatch, handler)
    with pytest.raises(TimeseriesReadError) as err:
        await client.fetch_power_series(ENTITY, DAY_START, DAY_END)
    assert err.value.status is None


async def test_an_attribute_without_data_moves_on_to_the_next(monkeypatch):
    # The reader answers 200 with an empty series for a well-formed attribute it does not hold.
    seen = []

    def handler(req):
        attr = req.url.params["attrs"]
        seen.append(attr)
        if attr == "measuredPowerW":
            return httpx.Response(200, json={"timestamps": [], "attributes": {}})
        return httpx.Response(200, json=_series(attr))

    client = _client_with(monkeypatch, handler)
    points = await client.fetch_power_series(ENTITY, DAY_START, DAY_END)
    assert seen == ["measuredPowerW", "powerW"]
    assert [p["value"] for p in points] == [500.0, 700.0]


async def test_a_bad_request_raises(monkeypatch):
    # 400 = a malformed request (no tenant, dates, aggregation), never "attribute not stored".
    client = _client_with(monkeypatch, lambda req: httpx.Response(400, json={"error": "time_from and time_to are required"}))
    with pytest.raises(TimeseriesReadError) as err:
        await client.fetch_power_series(ENTITY, DAY_START, DAY_END)
    assert err.value.status == 400


async def test_an_entity_without_series_is_no_data(monkeypatch):
    calls = []

    def handler(req):
        calls.append(req.url.params["attrs"])
        return httpx.Response(404, json={"error": "No weather or device timeseries resolved for this entity"})

    client = _client_with(monkeypatch, handler)
    assert await client.fetch_power_series(ENTITY, DAY_START, DAY_END) == []
    assert calls == ["measuredPowerW"]  # 404 is about the entity, not the attribute


@pytest.mark.parametrize("response", [
    httpx.Response(404, text="<html>Not Found</html>"),
    httpx.Response(404, json={"detail": "Not Found"}),
])
async def test_any_other_not_found_raises(monkeypatch, response):
    # A wrong route or base URL also answers 404: only the reader's own "no series" is no data.
    client = _client_with(monkeypatch, lambda req: response)
    with pytest.raises(TimeseriesReadError) as err:
        await client.fetch_power_series(ENTITY, DAY_START, DAY_END)
    assert err.value.status == 404


async def test_a_body_that_is_not_json_raises(monkeypatch):
    client = _client_with(monkeypatch, lambda req: httpx.Response(200, text="<html>proxy</html>"))
    with pytest.raises(TimeseriesReadError) as err:
        await client.fetch_power_series(ENTITY, DAY_START, DAY_END)
    assert err.value.status == 200


async def test_an_empty_day_is_no_data(monkeypatch):
    client = _client_with(monkeypatch, lambda req: httpx.Response(200, json={"timestamps": [], "attributes": {}}))
    assert await client.fetch_power_series(ENTITY, DAY_START, DAY_END) == []


async def test_without_a_token_the_client_signs_as_a_module(monkeypatch):
    monkeypatch.setenv("HMAC_SECRET", "test-secret")
    got = {}

    def handler(req):
        got.update(req.headers)
        return httpx.Response(200, json=_series(req.url.params["attrs"]))

    client = _client_with(monkeypatch, handler, token=None)
    assert await client.fetch_power_series(ENTITY, DAY_START, DAY_END)
    assert "authorization" not in got
    assert "x-delegated-tenant-id" not in got
    assert got["x-tenant-id"] == "tenant-a"
    _, ts = got["x-auth-signature"].split(":")
    assert got["x-auth-signature"] == generate_hmac_signature("", "tenant-a", int(ts))


async def test_without_any_credential_the_read_raises(monkeypatch):
    monkeypatch.delenv("HMAC_SECRET", raising=False)
    client = _client_with(monkeypatch, lambda req: httpx.Response(200, json={}), token=None)
    with pytest.raises(TimeseriesReadError):
        await client.fetch_power_series(ENTITY, DAY_START, DAY_END)
