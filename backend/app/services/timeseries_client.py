"""Authenticated read client for timeseries-reader (worker / cron use)."""

from __future__ import annotations

import logging
import os
from datetime import datetime
from typing import Any
from urllib.parse import quote

import httpx

from app.services.platform_hmac import generate_hmac_signature
from app.services.worker_auth import obtain_worker_service_jwt

logger = logging.getLogger(__name__)

POWER_ATTRIBUTES = ("measuredPowerW", "powerW", "measured_w", "power_w")


class TimeseriesReadError(Exception):
    """The reader refused, failed or was unreachable: not the same as a day without data."""

    def __init__(self, status: int | None, entity_id: str, detail: str = ""):
        self.status = status
        self.entity_id = entity_id
        super().__init__(f"timeseries read failed status={status} entity={entity_id} {detail}".strip())


class TimeseriesReaderClient:
    """Query telemetry power series via timeseries-reader v2 API."""

    def __init__(
        self,
        tenant_id: str,
        base_url: str | None = None,
        bearer_token: str | None = None,
    ):
        self.tenant_id = tenant_id
        self.base_url = (
            base_url
            or os.getenv("TIMESERIES_READER_URL", "http://timeseries-reader-service:5000")
        ).rstrip("/")
        static = (bearer_token or os.getenv("WORKER_BEARER_TOKEN", "")).strip()
        if static:
            self.bearer_token = static
            self._delegated_tenant = os.getenv(
                "WORKER_USE_DELEGATED_TENANT", ""
            ).lower() in ("1", "true", "yes")
        else:
            self.bearer_token = obtain_worker_service_jwt() or ""
            self._delegated_tenant = bool(self.bearer_token)
        self._client = httpx.AsyncClient(timeout=60.0)

    def _headers(self) -> dict[str, str]:
        headers = {
            "NGSILD-Tenant": self.tenant_id,
            "Fiware-Service": self.tenant_id,
            "X-User-ID": "agrienergy-daily-aggregation",
            "Content-Type": "application/json",
        }
        if self._delegated_tenant:
            headers["X-Delegated-Tenant-ID"] = self.tenant_id
        else:
            headers["X-Tenant-ID"] = self.tenant_id
        if self.bearer_token:
            headers["Authorization"] = f"Bearer {self.bearer_token}"
            if not self._delegated_tenant:
                sig = generate_hmac_signature(self.bearer_token, self.tenant_id)
                if sig:
                    headers["X-Auth-Signature"] = sig
        else:
            # No token: sign as a module (signature over the empty token), as the reader accepts.
            sig = generate_hmac_signature("", self.tenant_id)
            if sig:
                headers["X-Auth-Signature"] = sig
        return headers

    async def fetch_power_series(
        self,
        entity_id: str,
        since: datetime,
        until: datetime,
        limit: int = 5000,
    ) -> list[dict[str, Any]]:
        """Return normalised ``[{ts, value}]`` for the first attribute with data.

        ``[]`` means the reader answered and has no power series for this entity and day.
        A refusal, a server error or an unreachable reader raises ``TimeseriesReadError``.
        """
        auth = self._headers()
        if "Authorization" not in auth and "X-Auth-Signature" not in auth:
            raise TimeseriesReadError(None, entity_id, "no worker token and no HMAC_SECRET")

        since_s = since.isoformat().replace("+00:00", "Z")
        until_s = until.isoformat().replace("+00:00", "Z")
        encoded = quote(entity_id, safe="")

        for attr in POWER_ATTRIBUTES:
            url = f"{self.base_url}/api/timeseries/v2/entities/{encoded}/data"
            params = {
                "time_from": since_s,
                "time_to": until_s,
                "attrs": attr,
                "limit": limit,
            }
            try:
                # Fresh headers per request: the signature's timestamp is valid for 300 s.
                resp = await self._client.get(url, params=params, headers=self._headers())
            except httpx.HTTPError as exc:
                raise TimeseriesReadError(None, entity_id, type(exc).__name__) from exc
            if resp.status_code == 400:  # this attribute is not stored for the entity
                continue
            if resp.status_code == 404:  # no series at all for this entity
                return []
            if resp.status_code != 200:
                raise TimeseriesReadError(resp.status_code, entity_id, f"attr={attr}")
            points = _normalise_columnar(resp.json(), attr)
            if points:
                return points
        return []

    async def close(self) -> None:
        await self._client.aclose()


def _normalise_columnar(body: dict, attr: str) -> list[dict[str, Any]]:
    """Convert timeseries-reader columnar JSON to point list."""
    timestamps = body.get("timestamps") or []
    attrs = body.get("attributes") or {}
    values = attrs.get(attr) or []
    out: list[dict[str, Any]] = []
    for ts, val in zip(timestamps, values):
        if ts is None or val is None:
            continue
        try:
            out.append({"ts": str(ts), "value": float(val)})
        except (TypeError, ValueError):
            continue
    return out
