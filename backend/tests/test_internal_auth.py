"""The /internal/* secret is compared in constant time (AGENTS.md: hmac.compare_digest)."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import app.middleware.internal_auth as internal_auth

SECRET = "test-internal-secret"


class _Req:
    def __init__(self, value=None):
        self.headers = {} if value is None else {"X-Internal-Service-Secret": value}


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    monkeypatch.setattr(internal_auth, "get_settings",
                        lambda: SimpleNamespace(internal_service_secret=SECRET))


async def test_the_right_secret_passes():
    assert await internal_auth.verify_internal_secret(_Req(SECRET)) is None


@pytest.mark.parametrize("value", [None, "", "wrong", SECRET + "x", "clé-ñ"])
async def test_any_other_value_is_refused(value):
    with pytest.raises(HTTPException) as err:
        await internal_auth.verify_internal_secret(_Req(value))
    assert err.value.status_code == 403


async def test_without_a_configured_secret_everything_is_refused(monkeypatch):
    monkeypatch.setattr(internal_auth, "get_settings",
                        lambda: SimpleNamespace(internal_service_secret=""))
    with pytest.raises(HTTPException):
        await internal_auth.verify_internal_secret(_Req(""))


async def test_the_comparison_is_constant_time(monkeypatch):
    calls = []
    real = internal_auth.hmac.compare_digest

    def spy(a, b):
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(internal_auth.hmac, "compare_digest", spy)
    await internal_auth.verify_internal_secret(_Req(SECRET))
    with pytest.raises(HTTPException):
        await internal_auth.verify_internal_secret(_Req("wrong"))
    assert len(calls) == 2
