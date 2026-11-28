"""County account: the auction math with the advertiser's own numbers, and the red block."""

from __future__ import annotations

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from county_campaign_builder.api import create_app
from county_campaign_builder.county_data import CountyRecord
from county_campaign_builder.domain import VerticalConfig
from county_campaign_builder.economics import conversion_scenarios, evaluate_county_account
from county_campaign_builder.graph import CampaignDependencies, create_default_dependencies
from county_campaign_builder.limits import StrictRateLimiter
from county_campaign_builder.llm import (
    COOK_FIPS,
    DALLAS_FIPS,
    PINELLAS_FIPS,
    FakeModelClient,
    TriggerInterpretationOutput,
)
from county_campaign_builder.models import AccountRequest, CountyCpc, NumericRange
from county_campaign_builder.settings import Settings

CPC = {DALLAS_FIPS: (2.0, 4.0), PINELLAS_FIPS: (4.5, 9.0), COOK_FIPS: (11.0, 15.0)}


class _SpyModel(FakeModelClient):
    """Counts how often the pipeline reaches the model."""

    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def interpret_triggers(
        self,
        county: CountyRecord,
        vertical_config: VerticalConfig,
    ) -> TriggerInterpretationOutput:
        self.calls += 1
        return super().interpret_triggers(county, vertical_config)


@pytest.fixture(scope="module")
def deps() -> CampaignDependencies:
    return create_default_dependencies(Settings(fake_model=True))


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


def _client(deps: CampaignDependencies, per_minute: int = 100) -> TestClient:
    app = create_app(
        settings=Settings(fake_model=True),
        deps=deps,
        compare_limiter=StrictRateLimiter(per_minute, 1000),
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
    deps: CampaignDependencies,
    fips: str,
    verdicts: tuple[str, str, str],
    overall: str,
    break_even: tuple[float, float],
) -> None:
    request = _request(fips)

    account = evaluate_county_account(request, request.counties[0], deps.county_table[fips])

    assert tuple(s.verdict for s in account.scenarios) == verdicts
    assert [s.max_cpc_usd for s in account.scenarios] == [6.0, 7.5, 9.0]
    assert account.verdict == overall
    assert account.blocked is (overall == "red")
    assert (account.break_even_cvr.min, account.break_even_cvr.max) == pytest.approx(break_even)
    assert account.best_max_cpc_usd == 9.0
    assert account.owner_occupied == deps.county_table[fips].owner_occupied


def test_acceptance_rate_lowers_what_a_click_can_cost(deps: CampaignDependencies) -> None:
    request = _request(PINELLAS_FIPS, acceptance=0.7)

    account = evaluate_county_account(
        request, request.counties[0], deps.county_table[PINELLAS_FIPS]
    )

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


def test_compare_route_returns_counties_in_order_without_calling_the_model(
    deps: CampaignDependencies,
) -> None:
    spy = _SpyModel()
    client = _client(replace(deps, model=spy))
    body = _request(COOK_FIPS, DALLAS_FIPS).model_dump(mode="json")

    response = client.post("/v1/counties/compare", json=body)

    assert response.status_code == 200
    data = response.json()
    assert [c["county_fips"] for c in data["counties"]] == [COOK_FIPS, DALLAS_FIPS]
    assert [c["blocked"] for c in data["counties"]] == [True, False]
    assert (data["acceptance_rate"], data["acceptance_assumed"]) == (1.0, True)
    assert spy.calls == 0


def test_compare_route_rejects_unknown_county(deps: CampaignDependencies) -> None:
    body = _request(DALLAS_FIPS).model_dump(mode="json")
    body["counties"][0]["county_fips"] = "99999"

    response = _client(deps).post("/v1/counties/compare", json=body)

    assert response.status_code == 422
    assert "99999" in response.json()["detail"]


def test_compare_route_is_rate_limited(deps: CampaignDependencies) -> None:
    client = _client(deps, per_minute=1)
    body = _request(DALLAS_FIPS).model_dump(mode="json")

    statuses = [client.post("/v1/counties/compare", json=body).status_code for _ in range(2)]

    assert statuses == [200, 429]


@pytest.mark.parametrize("path", ["/v1/campaigns", "/v1/campaigns/stream"])
@pytest.mark.parametrize("multi", [False, True])
def test_red_county_is_refused_before_the_model_is_called(
    deps: CampaignDependencies, path: str, multi: bool
) -> None:
    spy = _SpyModel()
    body: dict[str, object] = {
        "vertical": "motivated_seller",
        "bid_per_lead_usd": 125.0,
        "cpc_usd": {"min": 11.0, "max": 15.0},
        "landing_cvr": {"min": 0.048, "max": 0.072},
    }
    body |= {"county_fips_list": [COOK_FIPS]} if multi else {"county_fips": COOK_FIPS}

    response = _client(replace(deps, model=spy)).post(path, json=body)

    assert response.status_code == 422
    assert response.json()["detail"].startswith("county_does_not_close")
    assert "8.8%" in response.json()["detail"]
    assert spy.calls == 0
