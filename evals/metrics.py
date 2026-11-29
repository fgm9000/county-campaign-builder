"""Deterministic DeepEval metrics over a written county package (no LLM calls)."""

from __future__ import annotations

from abc import abstractmethod
from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from deepeval.metrics import BaseMetric
from deepeval.test_case import LLMTestCase

from county_campaign_builder.angles import fact_sentence, short_county_name
from county_campaign_builder.copy_checks import (
    HEADLINES_PER_SET,
    CopyKind,
    check_copy,
    headline_key,
    names_county,
)
from county_campaign_builder.copy_graph import CopyDependencies
from county_campaign_builder.county_data import CountyRecord
from county_campaign_builder.domain import match_qualification_questions
from county_campaign_builder.models import AdSet, CountyPackage
from county_campaign_builder.signals import standouts

PASS_THRESHOLD = 1.0
REJECTED = "rejected"


@dataclass(frozen=True)
class Published:
    """One text that the package offers for use, with what the wording rules need to know."""

    item: str
    kind: CopyKind
    text: str
    recent_allowed: bool = False
    angle: str = ""


def to_test_case(package: CountyPackage) -> LLMTestCase:
    """Serialize a package into a DeepEval test case."""
    return LLMTestCase(input=package.county_fips, actual_output=package.model_dump_json())


def ad_sets(package: CountyPackage) -> list[tuple[str, AdSet]]:
    named = [(angle.brief.angle, angle.ads) for angle in package.angles]
    return [*named, ("control", package.control)]


def _ad_texts(name: str, ads: AdSet, recent_allowed: bool, angle: str) -> Iterator[Published]:
    for number, headline in enumerate(ads.headlines, start=1):
        if headline.status != REJECTED:
            item = f"{name}.headline_{number}"
            yield Published(item, "headline", headline.text, recent_allowed, angle)
    description = ads.description
    if description is not None and description.status != REJECTED:
        item = f"{name}.description"
        yield Published(item, "description", description.text, recent_allowed, angle)


def published_texts(package: CountyPackage) -> list[Published]:
    """Every text of the package that was not refused."""
    found: list[Published] = []
    for angle in package.angles:
        brief = angle.brief
        found += _ad_texts(brief.angle, angle.ads, brief.mentions_recent, brief.angle)
    found += _ad_texts("control", package.control, recent_allowed=False, angle="")
    landing = package.landing_headline
    if landing is not None and landing.status != REJECTED:
        found.append(Published("landing.headline", "landing", landing.text))
    found += [
        Published(f"question.{q.question_index}", "question", q.question)
        for q in package.questions
        if q.status != REJECTED
    ]
    return found


class PackageMetric(BaseMetric):
    """Pass/fail metric over a CountyPackage: an empty ``problems`` list means score 1.0."""

    def __init__(self, table: Mapping[str, CountyRecord], deps: CopyDependencies) -> None:
        self.table = table
        self.deps = deps
        self.threshold = PASS_THRESHOLD
        self.async_mode = False
        self.verbose_mode = False
        self.strict_mode = False
        self.include_reason = True

    @abstractmethod
    def problems(self, package: CountyPackage) -> list[str]:
        """Return why the package fails, or an empty list."""

    def measure(self, test_case: LLMTestCase, *args: object, **kwargs: object) -> float:
        """Validate the serialized package, record problems, and return 1.0 or 0.0."""
        _ = (args, kwargs)
        package = CountyPackage.model_validate_json(test_case.actual_output or "")
        found = self.problems(package)
        self.score = 1.0 if not found else 0.0
        self.reason = "; ".join(found) if found else "ok"
        self.success = self.score >= PASS_THRESHOLD
        return self.score

    async def a_measure(self, test_case: LLMTestCase, *args: object, **kwargs: object) -> float:
        """Async wrapper delegating to synchronous `measure`."""
        return self.measure(test_case, *args, **kwargs)

    def is_successful(self) -> bool:
        """Return whether the last measured score met the pass threshold."""
        return self.score is not None and self.score >= PASS_THRESHOLD

    @property
    def __name__(self) -> str:
        return self.__class__.__qualname__


class FactGroundingMetric(PackageMetric):
    """Every angle comes from the official record, and its fact sentence was written by code."""

    def problems(self, package: CountyPackage) -> list[str]:
        county = self.table.get(package.county_fips)
        if county is None:
            return [f"county {package.county_fips} not found in county table"]
        official = standouts(county, self.table)
        found: list[str] = []
        if [angle.brief.standout for angle in package.angles] != official:
            found.append("angles differ from the county standouts in the official record")
        found += [
            f"{angle.brief.angle}: fact sentence was not written from the record"
            for angle in package.angles
            if angle.brief.fact != fact_sentence(county.county_name, angle.brief.standout)
        ]
        return found


class CopyRulesMetric(PackageMetric):
    """No usable text breaks a wording rule: limits, Fair Housing and the roofing rules."""

    def problems(self, package: CountyPackage) -> list[str]:
        return [
            f"{text.item}: {reason}"
            for text in published_texts(package)
            for reason in check_copy(
                text.text, text.kind, text.recent_allowed, self.deps.compliance, angle=text.angle
            )
        ]


class CompletenessMetric(PackageMetric):
    """Each ad set has its headlines and description, names the county and repeats nothing."""

    def problems(self, package: CountyPackage) -> list[str]:
        short = short_county_name(package.county_name)
        found: list[str] = []
        seen: set[str] = set()
        for name, ads in ad_sets(package):
            usable = [h.text for h in ads.headlines if h.status != REJECTED]
            if len(usable) != HEADLINES_PER_SET:
                found.append(f"{name}: {len(usable)} usable headlines")
            if ads.description is None or ads.description.status == REJECTED:
                found.append(f"{name}: no usable description")
            if not any(names_county(text, short) for text in usable):
                found.append(f"{name}: no headline names the county")
            for text in usable:
                key = headline_key(text)
                if key in seen:
                    found.append(f"{name}: repeated headline '{text}'")
                seen.add(key)
        return found


class QualificationCoverageMetric(PackageMetric):
    """The usable questions cover every topic the vertical requires."""

    def problems(self, package: CountyPackage) -> list[str]:
        usable = [q.question for q in package.questions if q.status != REJECTED]
        _, missing = match_qualification_questions(usable, self.deps.vertical)
        return [f"missing qualification topic '{topic}'" for topic in missing]


class ReviewHonestyMetric(PackageMetric):
    """Whatever was refused is shown to a person, with its reason."""

    def problems(self, package: CountyPackage) -> list[str]:
        listed = {
            note.item for note in package.needs_human_review if note.rule_id == "asset-rejected"
        }
        refused = {
            f"{name}.headline_{number}"
            for name, ads in ad_sets(package)
            for number, headline in enumerate(ads.headlines, start=1)
            if headline.status == REJECTED
        }
        refused |= {
            f"{name}.description"
            for name, ads in ad_sets(package)
            if ads.description is not None and ads.description.status == REJECTED
        }
        if package.landing_headline and package.landing_headline.status == REJECTED:
            refused.add("landing.headline")
        refused |= {
            f"question.{q.question_index}" for q in package.questions if q.status == REJECTED
        }
        return [f"{item}: refused but not listed for review" for item in sorted(refused - listed)]


def deterministic_metrics(
    table: Mapping[str, CountyRecord], deps: CopyDependencies
) -> list[BaseMetric]:
    """All deterministic metrics bound to the county table and the copy dependencies."""
    return [
        FactGroundingMetric(table, deps),
        CopyRulesMetric(table, deps),
        CompletenessMetric(table, deps),
        QualificationCoverageMetric(table, deps),
        ReviewHonestyMetric(table, deps),
    ]
