"""Break-even landing CVR (CPC / bid) shown by the static web playground."""

from __future__ import annotations

import importlib.util
import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import cast

import pytest

from county_campaign_builder.llm import COOK_FIPS, DALLAS_FIPS, PINELLAS_FIPS

REPO_ROOT = Path(__file__).resolve().parents[1]
RUNNER_PATH = REPO_ROOT / "scripts" / "eval_break_even.py"
EXAMPLES_PATH = REPO_ROOT / "web" / "examples.json"
CPC_RANGE = {"min": 11.0, "max": 15.0}
VALUES_FN = "breakEvenCvrValues"
OUTCOME_FN = "profitableRange"

Evaluate = Callable[[str, Sequence[Sequence[object]]], list[dict[str, object] | None]]


def _load_evaluate() -> Evaluate:
    spec = importlib.util.spec_from_file_location("eval_break_even_script", RUNNER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    fn: object = module.evaluate_break_even
    assert callable(fn)
    return cast("Evaluate", fn)


@pytest.mark.parametrize(
    ("fips", "expected"),
    [
        (DALLAS_FIPS, ("1.6%", "3.2%", "$125", "$2", "$4")),
        (PINELLAS_FIPS, ("3.6%", "7.2%", "$125", "$4.50", "$9")),
        (COOK_FIPS, ("8.8%", "12.0%", "$125", "$11", "$15")),
    ],
)
def test_break_even_cvr_for_benchmark_county(
    fips: str, expected: tuple[str, str, str, str, str]
) -> None:
    inputs = json.loads(EXAMPLES_PATH.read_text(encoding="utf-8"))["canonical_inputs"][fips]

    result = _load_evaluate()(VALUES_FN, [[inputs["bid_per_lead_usd"], inputs["cpc_usd"]]])

    keys = ("cvrMin", "cvrMax", "bid", "cpcMin", "cpcMax")
    assert result == [dict(zip(keys, expected, strict=True))]


def test_break_even_cvr_is_hidden_without_a_positive_bid() -> None:
    calls: list[list[object]] = [
        [0, CPC_RANGE],
        [-125, CPC_RANGE],
        [None, CPC_RANGE],
        [],
    ]

    assert _load_evaluate()(VALUES_FN, calls) == [None] * len(calls)


def test_break_even_cvr_is_hidden_without_a_complete_cpc_range() -> None:
    calls: list[list[object]] = [[125], [125, {"min": 11.0}], [125, {"max": 15.0}]]

    assert _load_evaluate()(VALUES_FN, calls) == [None] * len(calls)


@pytest.mark.parametrize(
    ("verdict", "max_cpc", "cpc", "cvr", "expected"),
    [
        ("green", 6.25, (2.0, 4.0), 0.05, ("estimateGreen", "5.0%", "$2", "$4", "$6.25")),
        ("yellow", 7.5, (4.5, 9.0), 0.06, ("estimateYellow", "6.0%", "$4.50", "$9", "$7.50")),
        ("red", 8.12, (11.0, 15.0), 0.065, ("estimateRed", "6.5%", "$11", "$15", "$8.12")),
    ],
)
def test_profitable_range_follows_the_server_verdict(
    verdict: str,
    max_cpc: float,
    cpc: tuple[float, float],
    cvr: float,
    expected: tuple[str, str, str, str, str],
) -> None:
    econ = {"verdict": verdict, "max_cpc_usd": max_cpc}
    call = [econ, {"min": cpc[0], "max": cpc[1]}, {"min": cvr, "max": cvr}]

    result = _load_evaluate()(OUTCOME_FN, [call])

    key, *values = expected
    named = dict(zip(("cvr", "cpcMin", "cpcMax", "maxCpc"), values, strict=True))
    assert result == [{"key": key, "values": named}]


def test_profitable_range_is_hidden_for_ranges_and_unusable_economics() -> None:
    single = {"min": 0.05, "max": 0.05}
    usable = {"verdict": "green", "max_cpc_usd": 6.25}
    calls: list[list[object]] = [
        [usable, CPC_RANGE, {"min": 0.05, "max": 0.1}],
        [usable, CPC_RANGE],
        [usable, None, single],
        [{"verdict": "red", "max_cpc_usd": 0.0}, CPC_RANGE, single],
        [{"verdict": "unknown", "max_cpc_usd": 6.25}, CPC_RANGE, single],
        [None, CPC_RANGE, single],
    ]

    assert _load_evaluate()(OUTCOME_FN, calls) == [None] * len(calls)


def test_break_even_runner_reports_node_errors() -> None:
    with pytest.raises(RuntimeError, match="node failed"):
        _load_evaluate()("missingFunction", [[]])


def test_break_even_runner_reports_missing_node(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("shutil.which", lambda _name: None)

    with pytest.raises(RuntimeError, match="Node.js is required"):
        _load_evaluate()(VALUES_FN, [])
