"""
Shared fixtures: app client with auth override, in-memory Orion world,
fakes for DeviceCommand / Elevation, NGSI-LD entity factories.

Canonical test tenant is 'demo-coop' (WITH hyphen): the platform
is hyphen-canonical and any tenant normalization regression must fail loudly.
"""

import httpx
import pytest
from fastapi.testclient import TestClient
from nkz_platform_sdk import auth as sdk_auth
from nkz_platform_sdk.crypto import generate_hmac_signature

from app.main import app as fastapi_app
from app.services import water_stress_reader

API = "/api/agrienergy"
TENANT = "demo-coop"
PV_TYPE = "PhotovoltaicInstallation"


# ── Fake Orion (SDK OrionClient surface) ────────────────────────────────────

def _http_error(status: int, eid: str) -> httpx.HTTPStatusError:
    req = httpx.Request("GET", f"http://orion-ld-service:1026/{eid}")
    return httpx.HTTPStatusError(
        str(status), request=req, response=httpx.Response(status, request=req)
    )


class OrionWorld:
    """Scripted entity store + write recorder shared across fake clients."""

    def __init__(self):
        self.entities: dict[str, dict] = {}
        self.appended: list[tuple[str, str, dict]] = []  # (tenant, entity_id, attrs)
        self.created: list[tuple[str, dict]] = []        # (tenant, entity)
        self.subscriptions: list[dict] = []
        self.created_subscriptions: list[tuple[str, dict]] = []
        self.updated_subscriptions: list[tuple[str, str, dict]] = []
        self.deleted_subscriptions: list[tuple[str, str]] = []
        self.tenants_seen: set[str] = set()
        self.fail_all = False  # simulate Orion down
        self.read_ids: list[str] = []  # entity ids requested through get_entity

    def add(self, entity: dict) -> dict:
        self.entities[entity["id"]] = entity
        return entity


class FakeOrionClient:
    """Drop-in for nkz_platform_sdk.orion.OrionClient backed by OrionWorld."""

    def __init__(self, world: OrionWorld, tenant_id: str):
        self.world = world
        self.tenant_id = tenant_id
        world.tenants_seen.add(tenant_id)

    async def query_entities(self, type=None, q=None, limit=100, offset=0, attrs=None):
        if self.world.fail_all:
            raise _http_error(503, "query")
        return [e for e in self.world.entities.values() if e.get("type") == type]

    async def get_entity(self, entity_id: str, options: str | None = None):
        self.world.read_ids.append(entity_id)
        if self.world.fail_all:
            raise _http_error(503, entity_id)
        ent = self.world.entities.get(entity_id)
        if ent is None:
            raise _http_error(404, entity_id)
        return ent

    async def append_entity_attrs(self, entity_id: str, attrs: dict, overwrite=True):
        if self.world.fail_all:
            raise _http_error(503, entity_id)
        self.world.appended.append((self.tenant_id, entity_id, attrs))
        ent = self.world.entities.setdefault(
            entity_id, {"id": entity_id, "type": "Unknown"}
        )
        ent.update(attrs)

    async def create_entity(self, entity: dict):
        if self.world.fail_all:
            raise _http_error(503, entity.get("id", "?"))
        self.world.created.append((self.tenant_id, entity))
        self.world.entities[entity["id"]] = entity
        return {"id": entity["id"], "status": "created"}

    async def query_subscriptions(self, limit=100):
        if self.world.fail_all:
            raise _http_error(503, "subs")
        return list(self.world.subscriptions)

    async def query_all_subscriptions(self):
        """Mirrors OrionClient: follows Orion's pagination to the end.

        SubscriptionRegistrar switched to this in nkz-platform-sdk 0.8.1 — a
        capped listing made a service unable to find its own subscriptions and
        recreate them every cycle. The fake holds one page, so there is nothing
        to paginate, but it must offer the method or the registrar's dedup
        silently fails open and recreates everything.
        """
        if self.world.fail_all:
            raise _http_error(503, "subs")
        return list(self.world.subscriptions)

    async def create_subscription(self, subscription: dict):
        """Mirrors the real broker: a duplicate subscription id is rejected with 409.

        Since nkz-platform-sdk 0.8.2 the registrar no longer dedups by listing and
        comparing descriptions — it POSTs with a deterministic id and lets Orion
        arbitrate, which is what makes concurrent ensure cycles safe. A fake that
        accepts every create would let a duplicate through unnoticed, so it has to
        model the rejection.
        """
        if self.world.fail_all:
            raise _http_error(503, "subs")
        sub_id = subscription.get("id")
        if sub_id and any(
            existing.get("id") == sub_id for existing in self.world.subscriptions
        ):
            raise _http_error(409, sub_id)
        self.world.subscriptions.append(subscription)
        self.world.created_subscriptions.append((self.tenant_id, subscription))
        return f"/ngsi-ld/v1/subscriptions/{sub_id or 'urn:ngsi-ld:Subscription:test'}"

    async def delete_subscription(self, subscription_id: str):
        """DELETE, as SubscriptionRegistrar.remove_all issues on uninstall. 404 if absent."""
        if self.world.fail_all:
            raise _http_error(503, "subs")
        for existing in list(self.world.subscriptions):
            if existing.get("id") == subscription_id:
                self.world.subscriptions.remove(existing)
                self.world.deleted_subscriptions.append((self.tenant_id, subscription_id))
                return
        raise _http_error(404, subscription_id)

    async def update_subscription(self, subscription_id: str, fragment: dict):
        """PATCH, as SDK >=0.8.5 issues after a 409 to converge the existing one."""
        if self.world.fail_all:
            raise _http_error(503, "subs")
        for existing in self.world.subscriptions:
            if existing.get("id") == subscription_id:
                existing.update(fragment)
                self.world.updated_subscriptions.append(
                    (self.tenant_id, subscription_id, fragment))
                return
        raise _http_error(404, subscription_id)

    async def close(self):
        pass


# ── Fakes for the other I/O clients ─────────────────────────────────────────

class FakeDeviceCommand:
    commands: list = []
    fail: bool = False  # simulate MQTT publish failure (client returns False)

    async def send_tracker_command(self, tenant_id, device_id, tilt, azimuth=180.0):
        if FakeDeviceCommand.fail:
            return False
        FakeDeviceCommand.commands.append(
            {"tenant": tenant_id, "device": device_id, "tilt": tilt, "azimuth": azimuth}
        )
        return True


class FakeElevation:
    elevations: list | None = None  # None -> echo zeros

    def __init__(self, tenant_id: str = ""):
        self.tenant_id = tenant_id

    async def get_elevations(self, positions, parcel_id=""):
        if FakeElevation.elevations is not None:
            return list(FakeElevation.elevations)
        return [0.0] * len(positions)


# ── Entity factories ────────────────────────────────────────────────────────

def make_parcel(eid="urn:ngsi-ld:AgriParcel:p1", slope=0.0, aspect=180.0):
    return {
        "id": eid,
        "type": "AgriParcel",
        "name": {"type": "Property", "value": "Parcela test"},
        "slope": {"type": "Property", "value": slope},
        "aspect": {"type": "Property", "value": aspect},
    }


def make_tracker(eid="urn:ngsi-ld:AgriEnergyTracker:t1", **overrides):
    base = {
        "id": eid,
        "type": "AgriEnergyTracker",
        "hasAgriParcel": {"type": "Relationship", "object": "urn:ngsi-ld:AgriParcel:p1"},
        "panelWidth": {"type": "Property", "value": 2.0},
        "panelLength": {"type": "Property", "value": 4.0},
        "clearanceHeight": {"type": "Property", "value": 2.0},
        "NominalPower": {"type": "Property", "value": 1000},
        "tilt": {"type": "Property", "value": 10.0},
        "azimuth": {"type": "Property", "value": 180.0},
        "location": {
            "type": "GeoProperty",
            "value": {"type": "Point", "coordinates": [-2.0, 43.3]},
        },
    }
    base.update(overrides)
    return base


def make_notification(entities: list[dict]) -> dict:
    return {
        "id": "urn:ngsi-ld:Notification:1",
        "type": "Notification",
        "subscriptionId": "urn:ngsi-ld:Subscription:1",
        "notifiedAt": "2026-06-12T12:00:00Z",
        "data": entities,
    }


# A rule with deterministic output regardless of context defaults:
# ghi>10 (default context ghi=800) -> tilt 30 / azimuth 170.
CONST_RULE = {
    "if": [
        {">": [{"var": ["weather.ghi", 0]}, 10]},
        {"tilt": 30, "azimuth": 170},
        {"tilt": -60, "azimuth": 180},
    ]
}


# ── Fixtures ────────────────────────────────────────────────────────────────

HMAC_SECRET = "test-hmac-secret"
USER_TOKEN = "user-jwt"


def identity(roles: list[str], tenant: str = TENANT) -> dict:
    """Headers the api-gateway forwards for a signed-in user, signed as the gateway signs them."""
    return {
        "Authorization": f"Bearer {USER_TOKEN}",
        "X-Tenant-ID": tenant,
        "X-User-ID": "user-1",
        "X-User-Roles": ",".join(roles),
        "X-Auth-Signature": generate_hmac_signature(HMAC_SECRET, USER_TOKEN, tenant),
    }


@pytest.fixture(autouse=True)
def gateway_signatures_enforced(monkeypatch):
    """Production mode: the service refuses to start without signature checks."""
    monkeypatch.setattr(sdk_auth, "REQUIRE_HMAC", True)
    monkeypatch.setattr(sdk_auth, "HMAC_SECRET", HMAC_SECRET)


@pytest.fixture
def orion_world(monkeypatch):
    """Fake Orion + fakes for every external client. Yields the world."""
    world = OrionWorld()

    def fake_get_orion(tenant_id: str):
        return FakeOrionClient(world, tenant_id)

    # Patch Orion + external clients at every import site used by routes/evaluator.
    monkeypatch.setattr("app.api.get_orion", fake_get_orion)
    monkeypatch.setattr("app.api.deps.get_orion", fake_get_orion)
    monkeypatch.setattr("app.api.notify.get_orion", fake_get_orion)

    import nkz_platform_sdk.subscriptions as sdk_subs
    monkeypatch.setattr(
        sdk_subs, "OrionClient",
        lambda tenant_id, base_url=None, context_url=None: FakeOrionClient(world, tenant_id),
    )
    # Biology comes only from crop-health's published state (read through the
    # fake Orion); no CropHealthAssessment in the world -> biology {}.
    water_stress_reader.reset_cache()
    for target in (
        "app.api.DeviceCommandClient",
        "app.services.tracker_evaluator.DeviceCommandClient",
    ):
        monkeypatch.setattr(target, FakeDeviceCommand)
    for target in (
        "app.api.ElevationService",
        "app.services.tracker_evaluator.ElevationService",
    ):
        monkeypatch.setattr(target, FakeElevation)
    FakeDeviceCommand.commands = []
    FakeDeviceCommand.fail = False
    FakeElevation.elevations = None
    yield world


@pytest.fixture
def client(orion_world):
    """Authenticated TestClient (regular user, tenant from X-Tenant-ID)."""
    with TestClient(fastapi_app) as c:
        c.headers.update(identity(["Farmer"]))
        yield c


@pytest.fixture
def admin_client(orion_world):
    with TestClient(fastapi_app) as c:
        c.headers.update(identity(["TenantAdmin"]))
        yield c


@pytest.fixture
def anon_client(orion_world):
    """No gateway identity: protected routes must 401."""
    with TestClient(fastapi_app) as c:
        yield c


@pytest.fixture
def actuation_on(monkeypatch):
    """Turn tracker actuation on (it is off by default)."""
    monkeypatch.setenv("AGRIENERGY_TRACKER_ACTUATION", "true")
