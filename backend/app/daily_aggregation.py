"""CLI entrypoint for K8s CronJob — daily Wh aggregation."""

from __future__ import annotations

import asyncio
import logging
import sys

from nkz_platform_sdk.installations import InstalledTenantsUnavailable

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


# The job's pod can start before entity-manager or its own network is up.
RETRY_DELAYS_S = (2, 5, 10, 20)


async def _run() -> dict:
    """Run the aggregation; the tenant list is read before any work, so it is safe to repeat."""
    from app.services.daily_aggregation import run_daily_aggregation

    for delay in RETRY_DELAYS_S:
        try:
            return await run_daily_aggregation()
        except InstalledTenantsUnavailable as exc:
            logger.warning("platform did not answer, next attempt in %s s: %s", delay, exc)
            await asyncio.sleep(delay)
    return await run_daily_aggregation()


async def main() -> int:
    """Returns the exit code: 1 when the tenants, or any tracker's telemetry, could not be read."""
    try:
        result = await _run()
    except InstalledTenantsUnavailable as exc:
        logger.error("daily-aggregation not run: %s", exc)
        return 1
    logger.info("daily-aggregation finished: %s", result.get("status"))
    logger.info("processed %d tenant(s)", result.get("tenants", 0))
    if result.get("status") == "error":
        logger.error("daily-aggregation: %d tracker(s) not aggregated (telemetry read failed)",
                     result.get("read_errors", 0))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
