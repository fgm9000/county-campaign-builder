"""County account: the auction math with the advertiser's own numbers, and the red block."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from county_campaign_builder.api import create_app
from county_campaign_builder.copy_client import AdSetDraft, FakeCopyClient
from county_campaign_builder.copy_graph import create_copy_dependencies
from county_campaign_builder.county_data import (
    COOK_FIPS,
    DALLAS_FIPS,
    PINELLAS_FIPS,
    CountyRecord,
    load_county_table,
)
from county_campaign_builder.economics import conversion_scenarios, evaluate_county_account
from county_campaign_builder.limits import StrictRateLimiter
from county_campaign_builder.models import (
    AccountRequest,
    AngleBrief,
    CountyCpc,
    NumericRange,
)
from county_campaign_builder.settings import Settings
from tests.support import storm_reports

CPC = {DALLAS_FIPS: (2.0, 4.0), PINELLAS_FIPS: (4.5, 9.0), COOK_FIPS: (11.0, 15.0)}


class _SpyModel(FakeCopyClient):
    """Counts how often a request reaches the model."""

    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def write_ads(self, county_name: str, brief: AngleBrief | None, topic: str) -> AdSetDraft:
        self.calls += 1
        return super().write_ads(county_name, brief, topic)


@pytest.fixture(scope="module")
def table() -> dict[str, CountyRecord]:
    return load_county_table(Path(__file__).resolve().parents[1] / "data" / "counties.parquet")


def _cost(fips: str) -> CountyCpc:
    low, high = CPC[fips]
    return CountyCpc(county_fips=fips, cpc_usd=NumericRange(min=low, max=high))


def _request(*fips: str, acceptance: float | None = None) -> AccountRequest:
    return AccountRequest(
        lead_value_usd=125.0,
        conversion_rate=0.06,
        conversion_margin=0.2,
        acceptance_rate=acceptance,
        counties=[_cost(code) for code in fips],
    )


def _client(model: FakeCopyClient | None = None, per_minute: int = 100) -> TestClient:
    settings = Settings(fake_model=True)
    app = create_app(
        settings=settings,
        compare_limiter=StrictRateLimiter(per_minute, 1000),
        storm_reports=storm_reports(),
        copy_deps=create_copy_dependencies(settings, model or FakeCopyClient()),
    )
    return TestClient(app)


def test_conversion_scenarios_apply_the_margin_and_never_pass_one() -> None:
    assert conversion_scenarios(0.06, 0.2) == (0.048, 0.06, 0.072)
    assert conversion_scenarios(0.9, 0.5) == (0.45, 0.9, 1.0)


@pytest.mark.parametrize(
    ("fips", "verdicts", "overall", "break_even"),
    [
        (DALLAS_FIPS, ("green", "green", "green"), "green", (0.016, 0.032)),
        (PINELLAS_FIPS, ("yellow", "yellow", "green"), "yellow", (0.036, 0.072)),
        (COOK_FIPS, ("red", "red", "red"), "red", (0.088, 0.12)),
    ],
)
def test_account_reproduces_the_spec_example(
    table: dict[str, CountyRecord],
    fips: str,
    verdicts: tuple[str, str, str],
    overall: str,
    break_even: tuple[float, float],
) -> None:
    request = _request(fips)

    account = evaluate_county_account(request, request.counties[0], table[fips])

    assert tuple(s.verdict for s in account.scenarios) == verdicts
    assert [s.max_cpc_usd for s in account.scenarios] == [6.0, 7.5, 9.0]
    assert account.verdict == overall
    assert account.blocked is (overall == "red")
    assert (account.break_even_cvr.min, account.break_even_cvr.max) == pytest.approx(break_even)
    assert account.best_max_cpc_usd == 9.0
    assert account.owner_occupied == table[fips].owner_occupied


def test_acceptance_rate_lowers_what_a_click_can_cost(table: dict[str, CountyRecord]) -> None:
    request = _request(PINELLAS_FIPS, acceptance=0.7)

    account = evaluate_county_account(request, request.counties[0], table[PINELLAS_FIPS])

    assert account.scenarios[1].conversion_rate == 0.06
    assert account.scenarios[1].max_cpc_usd == 5.25
    assert account.break_even_cvr.min == pytest.approx(4.5 / (125 * 0.7))


@pytest.mark.parametrize(
    "override",
    [
        {"lead_value_usd": 0},
        {"conversion_rate": 0},
        {"conversion_rate": 1.2},
        {"conversion_margin": 1},
        {"acceptance_rate": 0},
        {"counties": []},
        {"counties": [_cost(DALLAS_FIPS), _cost(DALLAS_FIPS)]},
        {
            "counties": [
                {"county_fips": f, "cpc_usd": {"min": 1, "max": 2}}
                for f in ("01001", "01003", "01005", "01007")
            ]
        },
    ],
)
def test_account_request_rejects_unusable_numbers(override: dict[str, object]) -> None:
    payload = {**_request(DALLAS_FIPS).model_dump(), **override}

    with pytest.raises(ValidationError):
        AccountRequest.model_validate(payload)


def test_compare_route_returns_counties_in_order_without_calling_the_model() -> None:
    spy = _SpyModel()
    client = _client(spy)
    body = _request(COOK_FIPS, DALLAS_FIPS).model_dump(mode="json")

    response = client.post("/v1/counties/compare", json=body)

    assert response.status_code == 200
    data = response.json()
    assert [c["county_fips"] for c in data["counties"]] == [COOK_FIPS, DALLAS_FIPS]
    assert [c["blocked"] for c in data["counties"]] == [True, False]
    assert (data["acceptance_rate"], data["acceptance_assumed"]) == (1.0, True)
    assert spy.calls == 0


def test_compare_route_rejects_unknown_county() -> None:
    body = _request(DALLAS_FIPS).model_dump(mode="json")
    body["counties"][0]["county_fips"] = "99999"

    response = _client().post("/v1/counties/compare", json=body)

    assert response.status_code == 422
    assert "99999" in response.json()["detail"]


def test_compare_route_is_rate_limited() -> None:
    client = _client(per_minute=1)
    body = _request(DALLAS_FIPS).model_dump(mode="json")

    statuses = [client.post("/v1/counties/compare", json=body).status_code for _ in range(2)]

    assert statuses == [200, 429]
