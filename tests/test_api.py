"""HTTP API protections: access code, rate limits, CORS and logs."""

from __future__ import annotations

import json
import logging
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from county_campaign_builder.api import (
    ACCESS_CODE_HEADER,
    configure_logging,
    create_app,
    create_app_from_env,
)
from county_campaign_builder.copy_client import FakeCopyClient
from county_campaign_builder.copy_graph import create_copy_dependencies
from county_campaign_builder.county_data import COOK_FIPS, DALLAS_FIPS
from county_campaign_builder.limits import StrictRateLimiter
from county_campaign_builder.settings import Settings
from tests.support import storm_reports

TEST_ACCESS_CODE = "secret123"
TEST_ORIGIN = "https://fgm9000.github.io"
ADS = "/v1/counties/ads"


class FakeClock:
    """Deterministic clock for rate-limiter tests."""

    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def _live_settings() -> Settings:
    return Settings(
        fake_model=False,
        anthropic_api_key=SecretStr("sk-ant-test-key"),
        live_access_code=SecretStr(TEST_ACCESS_CODE),
    )


def _body(fips: str = DALLAS_FIPS, low: float = 2.0, high: float = 4.0) -> dict[str, Any]:
    return {
        "lead_value_usd": 125,
        "conversion_rate": 0.06,
        "counties": [{"county_fips": fips, "cpc_usd": {"min": low, "max": high}}],
    }


def _client(
    *,
    settings: Settings | None = None,
    rate_limiter: StrictRateLimiter | None = None,
    failure_limiter: StrictRateLimiter | None = None,
    model: FakeCopyClient | None = None,
) -> TestClient:
    app = create_app(
        settings=settings or Settings(fake_model=True),
        rate_limiter=rate_limiter or StrictRateLimiter(100, 1000, FakeClock()),
        failure_limiter=failure_limiter,
        storm_reports=storm_reports(),
        copy_deps=create_copy_dependencies(Settings(fake_model=True), model or FakeCopyClient()),
    )
    return TestClient(app)


def test_health_returns_ok() -> None:
    client = _client()

    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/healthz").json() == {"status": "ok"}
    redirect = client.get("/", follow_redirects=False)
    assert redirect.status_code == 307
    assert redirect.headers["location"] == "/docs"


def test_old_campaign_routes_are_gone() -> None:
    client = _client()

    assert client.post("/v1/campaigns", json={}).status_code == 404
    assert client.post("/v1/campaigns/stream", json={}).status_code == 404


def test_live_mode_access_code_enforced() -> None:
    client = _client(settings=_live_settings())

    assert client.post(ADS, json=_body()).status_code == 401
    wrong = client.post(ADS, json=_body(), headers={ACCESS_CODE_HEADER: "wrong-code"})
    assert wrong.status_code == 401
    right = client.post(ADS, json=_body(), headers={ACCESS_CODE_HEADER: TEST_ACCESS_CODE})
    assert right.status_code == 200


def test_failed_access_codes_are_rate_limited_without_using_daily_quota() -> None:
    clock = FakeClock()
    client = _client(
        settings=_live_settings(),
        rate_limiter=StrictRateLimiter(100, 1, clock),
        failure_limiter=StrictRateLimiter(5, 1000, clock),
    )
    attacker = {"X-Forwarded-For": "203.0.113.7", ACCESS_CODE_HEADER: "wrong"}

    statuses = [client.post(ADS, json=_body(), headers=attacker).status_code for _ in range(6)]

    assert statuses == [401, 401, 401, 401, 401, 429]
    blocked = client.post(ADS, json=_body(), headers=attacker)
    assert int(blocked.headers["Retry-After"]) > 0
    owner = {"X-Forwarded-For": "198.51.100.9", ACCESS_CODE_HEADER: TEST_ACCESS_CODE}
    assert client.post(ADS, json=_body(), headers=owner).status_code == 200


def test_rate_limit_exceeded_returns_429_with_retry_after() -> None:
    clock = FakeClock()
    client = _client(rate_limiter=StrictRateLimiter(2, 100, clock))

    assert client.post(ADS, json=_body()).status_code == 200
    assert client.post(ADS, json=_body()).status_code == 200
    limited = client.post(ADS, json=_body())
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) == 60

    clock.now += 61
    assert client.post(ADS, json=_body()).status_code == 200


def test_rate_limit_uses_last_forwarded_hop_and_daily_quota() -> None:
    client = _client(rate_limiter=StrictRateLimiter(1, 2, FakeClock()))
    hops = ("6.6.6.6, 1.1.1.1", "7.7.7.7, 1.1.1.1", "7.7.7.7, 2.2.2.2", "7.7.7.7, 3.3.3.3")

    answers = [client.post(ADS, json=_body(), headers={"X-Forwarded-For": hop}) for hop in hops]

    assert [answer.status_code for answer in answers] == [200, 429, 200, 429]
    assert int(answers[-1].headers["Retry-After"]) > 60


def test_cors_middleware_config_and_exposed_headers() -> None:
    client = _client()

    preflight = client.options(
        ADS,
        headers={
            "Origin": TEST_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-access-code",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == TEST_ORIGIN
    assert ACCESS_CODE_HEADER in preflight.headers["access-control-allow-headers"]
    assert "DELETE" not in preflight.headers["access-control-allow-methods"]

    foreign = client.options(
        ADS, headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"}
    )
    assert "access-control-allow-origin" not in foreign.headers

    health = client.get("/health", headers={"Origin": TEST_ORIGIN})
    assert "retry-after" in health.headers["access-control-expose-headers"].lower()


def test_logs_are_single_line_json_without_secrets_or_pii(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = _client(settings=_live_settings())
    failing = _client(settings=_live_settings(), model=FakeCopyClient(simulate_error=True))
    headers = {ACCESS_CODE_HEADER: TEST_ACCESS_CODE, "X-Forwarded-For": "8.8.4.4"}

    with caplog.at_level(logging.INFO, logger="county_campaign_builder"):
        client.post(ADS, json=_body(), headers=headers)
        client.post(ADS, json=_body(), headers={ACCESS_CODE_HEADER: "bad"})
        client.post(ADS, json=_body("99999"), headers=headers)
        client.post(ADS, json=_body(COOK_FIPS, 11.0, 15.0), headers=headers)
        failing.post(ADS, json=_body(), headers=headers)

    ours = [r for r in caplog.records if r.name == "county_campaign_builder"]
    records = [json.loads(record.getMessage()) for record in ours]
    assert [record["event"] for record in records] == [
        "copy_ok",
        "access_denied",
        "fips_rejected",
        "county_refused",
        "copy_failed",
    ]
    first = records[0]
    assert first.keys() == {
        "event",
        "status_code",
        "mode",
        "latency_ms",
        "county_fips",
        "human_review_items",
    }
    assert (first["mode"], first["county_fips"]) == ("live", DALLAS_FIPS)
    assert records[3]["county_fips"] == COOK_FIPS
    assert all("\n" not in record.getMessage() for record in ours)
    for forbidden in (TEST_ACCESS_CODE, "sk-ant-test-key", "8.8.4.4", "Simulated LLM"):
        assert forbidden not in caplog.text


def test_create_app_from_env_and_configure_logging(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("ANTHROPIC_API_KEY", "LIVE_ACCESS_CODE", "CORS_ORIGINS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FAKE_MODEL", "1")

    client = TestClient(create_app_from_env())

    assert client.get("/health").json() == {"status": "ok"}
    assert client.post("/v1/counties/compare", json=_body()).status_code == 200

    api_logger = logging.getLogger("county_campaign_builder")
    configure_logging()
    count = len(api_logger.handlers)
    configure_logging()
    assert count >= 1
    assert len(api_logger.handlers) == count
    assert api_logger.level == logging.INFO
