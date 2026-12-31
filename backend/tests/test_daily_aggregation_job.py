"""Exit code of the daily aggregation job."""

from nkz_platform_sdk.installations import InstalledTenantsUnavailable

import app.daily_aggregation as job


def _answers(monkeypatch, *outcomes):
    pending = list(outcomes)

    async def run():
        outcome = pending.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr("app.services.daily_aggregation.run_daily_aggregation", run)
    monkeypatch.setattr(job, "RETRY_DELAYS_S", (0, 0))
    return pending


DOWN = InstalledTenantsUnavailable("entity-manager unreachable")


async def test_fails_when_the_platform_never_answers(monkeypatch):
    pending = _answers(monkeypatch, DOWN, DOWN, DOWN)
    assert await job.main() == 1
    assert pending == []


async def test_runs_once_the_platform_answers(monkeypatch):
    _answers(monkeypatch, DOWN, {"status": "ok", "tenants": 1})
    assert await job.main() == 0


async def test_no_tenants_is_a_clean_run(monkeypatch):
    _answers(monkeypatch, {"status": "skipped", "reason": "no_tenants"})
    assert await job.main() == 0


async def test_reader_failures_fail_the_job(monkeypatch):
    _answers(monkeypatch, {"status": "error", "tenants": 1, "read_errors": 3})
    assert await job.main() == 1
