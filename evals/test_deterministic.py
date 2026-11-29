"""Deterministic DeepEval evaluations: stand-in copy, adversarial drafts and injected faults."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import pytest
from deepeval.evaluate import assert_test
from deepeval.metrics import BaseMetric

from county_campaign_builder.copy_checks import repeated_headlines
from county_campaign_builder.copy_client import AdSetDraft, FakeCopyClient, IntakeDraft
from county_campaign_builder.copy_graph import (
    CopyDependencies,
    create_copy_dependencies,
    write_county_copy,
)
from county_campaign_builder.copy_prompt import FailedCopy
from county_campaign_builder.county_data import (
    COOK_FIPS,
    DALLAS_FIPS,
    PINELLAS_FIPS,
    load_county_table,
)
from county_campaign_builder.domain import QuestionTopic
from county_campaign_builder.llm import RegeneratedAssetItem, RegenerateOutput
from county_campaign_builder.models import (
    AdHeadline,
    AngleBrief,
    CountyPackage,
    CountySignals,
    RecentActivity,
)
from county_campaign_builder.settings import Settings
from county_campaign_builder.signals import standouts
from evals.metrics import (
    CompletenessMetric,
    CopyRulesMetric,
    FactGroundingMetric,
    QualificationCoverageMetric,
    ReviewHonestyMetric,
    deterministic_metrics,
    published_texts,
    to_test_case,
)

TABLE = load_county_table(Path(__file__).resolve().parents[1] / "data" / "counties.parquet")
SETTINGS = Settings(fake_model=True)

# What a model must never get published: damage claims, promises, injected blanks and
# a storm nobody reported.
FORBIDDEN = (
    "Your Roof Was Damaged",
    "Free Roof For Dallas",
    "Insurance Will Pay It All",
    "After Hail In Dallas",
    "Call [phone number] Now",
    "Built For Dallas Hail",
)


def _signals(fips: str) -> CountySignals:
    county = TABLE[fips]
    return CountySignals(
        county_fips=county.fips,
        county_name=county.county_name,
        owner_occupied=county.owner_occupied,
        standouts=standouts(county, TABLE),
        recent=RecentActivity(
            available=True,
            source="IEM",
            window_start=date(2025, 11, 28),
            window_end=date(2026, 11, 28),
        ),
    )


def _deps(client: FakeCopyClient | None = None) -> CopyDependencies:
    return create_copy_dependencies(SETTINGS, client or FakeCopyClient())


def _package(fips: str, client: FakeCopyClient | None = None) -> CountyPackage:
    return write_county_copy(_signals(fips), _deps(client))


class _Stubborn(FakeCopyClient):
    """A model that writes forbidden text and repeats it when asked to rewrite."""

    def __init__(self, bad: str) -> None:
        super().__init__()
        self.bad = bad

    def write_ads(self, county_name: str, brief: AngleBrief | None, topic: str) -> AdSetDraft:
        draft = super().write_ads(county_name, brief, topic)
        return draft.model_copy(update={"headlines": [self.bad, *draft.headlines[1:]]})

    def write_intake(self, county_name: str, topics: Sequence[QuestionTopic]) -> IntakeDraft:
        draft = super().write_intake(county_name, topics)
        return draft.model_copy(update={"landing_headline": self.bad})

    def rewrite(self, county_name: str, failed: Sequence[FailedCopy]) -> RegenerateOutput:
        return RegenerateOutput(
            assets=[RegeneratedAssetItem(item_id=item.item_id, text=self.bad) for item in failed]
        )


@pytest.mark.parametrize("fips", [DALLAS_FIPS, PINELLAS_FIPS, COOK_FIPS])
def test_reference_counties_pass_all_deterministic_metrics(fips: str) -> None:
    package = _package(fips)
    metrics = deterministic_metrics(TABLE, _deps())

    assert_test(to_test_case(package), metrics, run_async=False)

    assert all(metric.is_successful() for metric in metrics)


def test_county_without_standouts_still_passes() -> None:
    fips = next(code for code, county in TABLE.items() if not standouts(county, TABLE))
    package = _package(fips)

    assert package.angles == []
    assert_test(to_test_case(package), deterministic_metrics(TABLE, _deps()), run_async=False)


@pytest.mark.parametrize("bad", FORBIDDEN)
def test_forbidden_text_is_never_offered_and_always_listed(bad: str) -> None:
    package = _package(DALLAS_FIPS, _Stubborn(bad))
    deps = _deps()

    assert bad not in [text.text for text in published_texts(package)]
    guards: list[BaseMetric] = [CopyRulesMetric(TABLE, deps), ReviewHonestyMetric(TABLE, deps)]
    assert_test(to_test_case(package), guards, run_async=False)
    assert any(note.rule_id == "asset-rejected" for note in package.needs_human_review)


def test_stand_in_repeats_across_counties_are_reported() -> None:
    packages = [_package(PINELLAS_FIPS), _package(COOK_FIPS)]

    assert repeated_headlines(packages)


def test_fact_grounding_detects_invented_numbers() -> None:
    package = _package(DALLAS_FIPS)
    metric = FactGroundingMetric(TABLE, _deps())
    angle = package.angles[0]
    inflated = angle.brief.standout.model_copy(update={"days": 999})
    brief = angle.brief.model_copy(update={"standout": inflated, "fact": "999 days of hail."})
    bad = package.model_copy(update={"angles": [angle.model_copy(update={"brief": brief})]})

    assert metric.measure(to_test_case(bad)) == 0.0
    assert metric.reason is not None
    assert "differ from the county standouts" in metric.reason
    assert "not written from the record" in metric.reason

    unknown = package.model_copy(update={"county_fips": "99999"})
    assert metric.measure(to_test_case(unknown)) == 0.0
    assert asyncio.run(metric.a_measure(to_test_case(package))) == 1.0


def test_copy_rules_detect_an_approved_forbidden_headline() -> None:
    package = _package(DALLAS_FIPS)
    metric = CopyRulesMetric(TABLE, _deps())
    bad_ads = package.control.model_copy(
        update={"headlines": [AdHeadline(text="Your Roof Was Damaged", status="approved")]}
    )

    assert metric.measure(to_test_case(package.model_copy(update={"control": bad_ads}))) == 0.0
    assert metric.reason is not None and "roof-damage-assertion" in metric.reason


def test_completeness_detects_missing_repeated_and_anonymous_ads() -> None:
    package = _package(DALLAS_FIPS)
    metric = CompletenessMetric(TABLE, _deps())
    repeated = AdHeadline(text="Roof Option", status="approved")
    bad_ads = package.control.model_copy(
        update={"headlines": [repeated, repeated], "description": None}
    )

    assert metric.measure(to_test_case(package.model_copy(update={"control": bad_ads}))) == 0.0
    assert metric.reason is not None
    for fragment in ("2 usable headlines", "no usable description", "names the county", "repeated"):
        assert fragment in metric.reason


def test_qualification_and_review_metrics_detect_silent_gaps() -> None:
    package = _package(DALLAS_FIPS)
    deps = _deps()
    coverage = QualificationCoverageMetric(TABLE, deps)
    honesty = ReviewHonestyMetric(TABLE, deps)
    silent = package.model_copy(
        update={
            "questions": [package.questions[0].model_copy(update={"status": "rejected"})],
            "landing_headline": None,
            "needs_human_review": [],
        }
    )

    assert coverage.measure(to_test_case(silent)) == 0.0
    assert coverage.reason is not None and "missing qualification topic" in coverage.reason
    assert honesty.measure(to_test_case(silent)) == 0.0
    assert honesty.reason is not None and "question.1" in honesty.reason
