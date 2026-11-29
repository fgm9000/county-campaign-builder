"""Deterministic auction unit-economics calculations for county campaigns."""

from __future__ import annotations

from county_campaign_builder.county_data import CountyRecord
from county_campaign_builder.models import (
    AccountRequest,
    ConversionScenario,
    CountyAccount,
    CountyCpc,
    NumericRange,
    TrafficLight,
)

# Enough precision for a rate; avoids 0.06 * 1.2 reading as 0.07200000000000001.
RATE_DECIMALS = 6
MAX_RATE = 1.0


def calculate_cpl(cpc: float, cvr: float) -> float:
    """Calculate cost per lead (CPL) from cost per click and conversion rate."""
    if cvr <= 0:
        raise ValueError("Landing conversion rate (CVR) must be greater than zero.")
    if cpc < 0:
        raise ValueError("Cost per click (CPC) cannot be negative.")
    return round(cpc / cvr, 2)


def calculate_max_cpc(bid_per_lead: float, cvr: float) -> float:
    """Calculate the maximum break-even CPC for a given lead bid and CVR."""
    if bid_per_lead < 0:
        raise ValueError("Bid per lead cannot be negative.")
    if cvr < 0:
        raise ValueError("CVR cannot be negative.")
    return round(bid_per_lead * cvr, 2)


def evaluate_traffic_light(
    bid_per_lead: float,
    cpl_best: float,
    cpl_worst: float,
) -> TrafficLight:
    """Classify campaign unit economics into green, yellow, or red against lead bid."""
    if cpl_worst <= bid_per_lead:
        return "green"
    if cpl_best <= bid_per_lead:
        return "yellow"
    return "red"


def conversion_scenarios(rate: float, margin: float) -> tuple[float, float, float]:
    """The advertiser's conversion rate below, at and above the stated margin."""
    low = round(rate * (1 - margin), RATE_DECIMALS)
    high = min(round(rate * (1 + margin), RATE_DECIMALS), MAX_RATE)
    return low, rate, high


def _scenario(request: AccountRequest, cpc: NumericRange, rate: float) -> ConversionScenario:
    """Auction math for one conversion rate, after the acceptance rate."""
    effective = rate * (request.acceptance_rate or MAX_RATE)
    cpl_best = calculate_cpl(cpc.min, effective)
    cpl_worst = calculate_cpl(cpc.max, effective)
    return ConversionScenario(
        conversion_rate=rate,
        verdict=evaluate_traffic_light(request.lead_value_usd, cpl_best, cpl_worst),
        cpl_best_usd=cpl_best,
        cpl_worst_usd=cpl_worst,
        max_cpc_usd=calculate_max_cpc(request.lead_value_usd, effective),
    )


def evaluate_county_account(
    request: AccountRequest, cost: CountyCpc, county: CountyRecord
) -> CountyAccount:
    """Run the three scenarios for one county; red means not even the best case closes."""
    rates = conversion_scenarios(request.conversion_rate, request.conversion_margin)
    low, high = (_scenario(request, cost.cpc_usd, rate) for rate in (rates[0], rates[-1]))
    middle = _scenario(request, cost.cpc_usd, rates[1])
    # Overall: the cheapest click at the highest rate against the dearest at the lowest.
    verdict = evaluate_traffic_light(request.lead_value_usd, high.cpl_best_usd, low.cpl_worst_usd)
    revenue_per_lead = request.lead_value_usd * (request.acceptance_rate or MAX_RATE)
    return CountyAccount(
        county_fips=county.fips,
        county_name=county.county_name,
        owner_occupied=county.owner_occupied,
        cpc_usd=cost.cpc_usd,
        scenarios=[low, middle, high],
        verdict=verdict,
        break_even_cvr=NumericRange(
            min=cost.cpc_usd.min / revenue_per_lead, max=cost.cpc_usd.max / revenue_per_lead
        ),
        best_max_cpc_usd=high.max_cpc_usd,
        blocked=verdict == "red",
    )
