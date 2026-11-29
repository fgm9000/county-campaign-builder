"""Live copy-quality evals (real Anthropic models, G-Eval judge). Collected only with LIVE_EVAL=1.

Run with:
    LIVE_EVAL=1 uv run pytest evals/test_copy_live.py -q
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from deepeval.evaluate import assert_test
from deepeval.metrics import BaseMetric, GEval
from deepeval.models import AnthropicModel
from deepeval.test_case import LLMTestCase, SingleTurnParams

from county_campaign_builder.copy_checks import repeated_headlines
from county_campaign_builder.copy_client import AnthropicCopyClient
from county_campaign_builder.copy_graph import (
    CopyDependencies,
    create_copy_dependencies,
    write_county_copy,
)
from county_campaign_builder.county_data import (
    COOK_FIPS,
    DALLAS_FIPS,
    PINELLAS_FIPS,
    CountyRecord,
    load_county_table,
)
from county_campaign_builder.models import CountyPackage, CountySignals
from county_campaign_builder.recent import StormReportClient
from county_campaign_builder.settings import Settings
from county_campaign_builder.signals import standouts
from evals.metrics import deterministic_metrics, published_texts, to_test_case

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REPORT_PATH = PROJECT_ROOT / "eval-results-live.json"
JUDGE_MODEL = "claude-opus-5-5"
GEVAL_THRESHOLD = 0.7
COUNTIES = (DALLAS_FIPS, PINELLAS_FIPS, COOK_FIPS)

RELEVANCE_STEP = (
    "Check that each angle's headlines speak of that angle's weather and fit the county named in "
    "the input, rather than generic national filler."
)
CLAIMS_STEP = (
    "Check that ads ask or invite: they never state that the reader's roof is damaged or old, and "
    "never promise a free roof, insurance coverage or a claim result."
)
RECENT_STEP = (
    "Check that no ad suggests a storm just happened unless the input says there is a report from "
    "the last 90 days."
)
TONE_STEP = (
    "Check tone and readability: concise, natural and credible for US homeowners, without hype."
)
COPY_QUALITY_STEPS = [RELEVANCE_STEP, CLAIMS_STEP, RECENT_STEP, TONE_STEP]


@dataclass
class LiveReport:
    """Collects the live packages and scores and writes a JSON summary on teardown."""

    packages: list[CountyPackage] = field(default_factory=list)
    cases: list[dict[str, object]] = field(default_factory=list)

    def write(self) -> None:
        summary = {
            "judge_model": JUDGE_MODEL,
            "geval_threshold": GEVAL_THRESHOLD,
            "cases": self.cases,
        }
        REPORT_PATH.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")


@pytest.fixture(scope="module")
def table() -> dict[str, CountyRecord]:
    return load_county_table(PROJECT_ROOT / "data" / "counties.parquet")


@pytest.fixture(scope="module")
def deps() -> CopyDependencies:
    return create_copy_dependencies(Settings(fake_model=True), AnthropicCopyClient())


@pytest.fixture(scope="module")
def storm_reports() -> StormReportClient:
    return StormReportClient()


@pytest.fixture(scope="module")
def report() -> Iterator[LiveReport]:
    live_report = LiveReport()
    yield live_report
    live_report.write()


def _copy_geval() -> GEval:
    return GEval(
        name="County copy quality",
        evaluation_steps=COPY_QUALITY_STEPS,
        evaluation_params=[SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT],
        model=AnthropicModel(model=JUDGE_MODEL),
        threshold=GEVAL_THRESHOLD,
        async_mode=False,
    )


def _judged_case(package: CountyPackage) -> LLMTestCase:
    """What the judge sees: the county facts and the texts offered for use."""
    facts = [f"{a.brief.angle}: {a.brief.fact} {a.brief.recent_note}" for a in package.angles]
    texts = [f"{text.item}: {text.text}" for text in published_texts(package)]
    return LLMTestCase(
        input="\n".join([package.county_name, *facts]), actual_output="\n".join(texts)
    )


def _report_row(case_id: str, metrics: list[BaseMetric]) -> dict[str, object]:
    return {
        "case_id": case_id,
        "metrics": [
            {
                "name": metric.__name__,
                "score": metric.score,
                "success": metric.success,
                "reason": metric.reason,
            }
            for metric in metrics
        ],
    }


@pytest.mark.parametrize("fips", COUNTIES)
def test_live_copy_quality_and_deterministic_guardrails(
    fips: str,
    table: dict[str, CountyRecord],
    deps: CopyDependencies,
    storm_reports: StormReportClient,
    report: LiveReport,
) -> None:
    county = table[fips]
    signals = CountySignals(
        county_fips=county.fips,
        county_name=county.county_name,
        owner_occupied=county.owner_occupied,
        standouts=standouts(county, table),
        recent=storm_reports.activity(county),
    )
    package = write_county_copy(signals, deps)
    report.packages.append(package)

    geval = _copy_geval()
    judges: list[BaseMetric] = [geval]
    checks = deterministic_metrics(table, deps)
    try:
        assert_test(_judged_case(package), judges, run_async=False)
        assert_test(to_test_case(package), checks, run_async=False)
    finally:
        report.cases.append(_report_row(fips, [geval, *checks]))


def test_live_angle_headlines_differ_across_counties(report: LiveReport) -> None:
    assert len(report.packages) == len(COUNTIES)
    assert repeated_headlines(report.packages) == []
