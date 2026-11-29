"""Unit tests for deterministic auction unit-economics calculations."""

from __future__ import annotations

import pytest

from county_campaign_builder.economics import (
    calculate_cpl,
    calculate_max_cpc,
    evaluate_traffic_light,
)


def test_calculate_cpl_normal_and_rounding() -> None:
    assert calculate_cpl(4.0, 0.08) == 50.0
    assert calculate_cpl(5.0, 0.03) == 166.67
    assert calculate_cpl(0.0, 0.10) == 0.0


@pytest.mark.parametrize("bad_cvr", [0.0, -0.05])
def test_calculate_cpl_rejects_non_positive_cvr(bad_cvr: float) -> None:
    with pytest.raises(ValueError, match="greater than zero"):
        calculate_cpl(3.0, bad_cvr)


def test_calculate_cpl_rejects_negative_cpc() -> None:
    with pytest.raises(ValueError, match="cannot be negative"):
        calculate_cpl(-0.01, 0.05)


def test_calculate_max_cpc_normal_and_validation() -> None:
    assert calculate_max_cpc(85.0, 0.05) == 4.25
    assert calculate_max_cpc(120.0, 0.0633) == 7.6
    assert calculate_max_cpc(0.0, 0.05) == 0.0
    assert calculate_max_cpc(85.0, 0.0) == 0.0

    with pytest.raises(ValueError, match="Bid per lead cannot be negative"):
        calculate_max_cpc(-1.0, 0.05)

    with pytest.raises(ValueError, match="CVR cannot be negative"):
        calculate_max_cpc(85.0, -0.01)


def test_evaluate_traffic_light_all_verdicts_and_boundaries() -> None:
    assert evaluate_traffic_light(bid_per_lead=100.0, cpl_best=40.0, cpl_worst=80.0) == "green"
    assert evaluate_traffic_light(bid_per_lead=80.0, cpl_best=40.0, cpl_worst=80.0) == "green"

    assert evaluate_traffic_light(bid_per_lead=75.0, cpl_best=40.0, cpl_worst=80.0) == "yellow"
    assert evaluate_traffic_light(bid_per_lead=40.0, cpl_best=40.0, cpl_worst=80.0) == "yellow"

    assert evaluate_traffic_light(bid_per_lead=39.99, cpl_best=40.0, cpl_worst=80.0) == "red"
