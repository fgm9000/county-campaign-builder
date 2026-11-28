"""Model clients for the county copy: the protocol, an offline stand-in and Anthropic."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from county_campaign_builder.angles import short_county_name
from county_campaign_builder.copy_prompt import (
    HEADLINE_MAX_CHARS,
    FailedCopy,
    build_angle_prompt,
    build_control_prompt,
    build_intake_prompt,
    build_rewrite_prompt,
)
from county_campaign_builder.domain import QuestionTopic
from county_campaign_builder.llm import (
    AnthropicModelClient,
    LlmError,
    RegeneratedAssetItem,
    RegenerateOutput,
)
from county_campaign_builder.models import AngleBrief, Contract, CopySource


class AdSetDraft(Contract):
    headlines: list[str]
    description: str


class IntakeDraft(Contract):
    landing_headline: str
    questions: list[str]


class CopyClient(Protocol):
    """What the county copy graph needs from a model."""

    source: CopySource

    def write_ads(self, county_name: str, brief: AngleBrief | None, topic: str) -> AdSetDraft:
        """Ads for one angle, or the control when ``brief`` is None."""

    def write_intake(self, county_name: str, topics: Sequence[QuestionTopic]) -> IntakeDraft:
        """Landing page headline and qualification questions."""

    def rewrite(self, county_name: str, failed: Sequence[FailedCopy]) -> RegenerateOutput:
        """One replacement per refused text."""


# Stand-in copy. ``{name}`` is the short county name; the second headline option is the fallback
# for long names.
_FAKE_HEADLINES: dict[str, tuple[tuple[str, str], str, str, str]] = {
    "hail": (
        ("{name} Hail Roof Check", "{name} Hail"),
        "Hail Damage? Check Your Roof",
        "Ask About Hail Roofing",
        "Worried about hail? Ask for a roof inspection in {name}.",
    ),
    "wind": (
        ("{name} Wind Roof Check", "{name} Wind"),
        "Missing Shingles? Ask Us",
        "Ask About Wind Roofing",
        "Wind and shingles on your mind? Request a roof inspection in {name}.",
    ),
    "tornado": (
        ("{name} Storm-Ready Roof", "{name} Storm"),
        "Is Your Roof Tornado-Ready?",
        "Plan Ahead for Tornadoes",
        "Review your roof before the next storm. Talk to a {name} roofer.",
    ),
    "tropical": (
        ("{name} Hurricane Prep", "{name} Storm"),
        "Is Your Roof Storm-Ready?",
        "Get Set Before Storms",
        "Preparing for storms? Request a roof inspection in {name}.",
    ),
    "control": (
        ("{name} Roof Replacement", "{name} Roofing"),
        "Compare New Roof Options",
        "Talk to a Local Roofer",
        "Request a roof replacement estimate from a {name} roofing team.",
    ),
}
_FAKE_QUESTIONS: dict[str, str] = {
    "homeowner": "Do you own the home, or do you rent?",
    "roof_age": "About how old is the roof, or when was it installed?",
    "damage_type": "Have you noticed hail damage, wind damage, missing shingles or a leak?",
    "replacement_vs_repair": "Are you looking for a full replacement or a repair?",
    "insurance_claim": "Have you opened an insurance claim for the roof?",
}


class FakeCopyClient:
    """Deterministic offline copy, labelled as simulated."""

    source: CopySource = "simulated"

    def __init__(self, *, simulate_error: bool = False) -> None:
        self._simulate_error = simulate_error

    def _raise_if_error(self) -> None:
        if self._simulate_error:
            raise LlmError("Simulated LLM client failure.")

    def write_ads(self, county_name: str, brief: AngleBrief | None, topic: str) -> AdSetDraft:
        self._raise_if_error()
        name = short_county_name(county_name)
        key = brief.angle if brief is not None else "control"
        (long_form, short_form), second, third, description = _FAKE_HEADLINES[key]
        first = long_form.format(name=name)
        if len(first) > HEADLINE_MAX_CHARS:
            first = short_form.format(name=name)
        return AdSetDraft(
            headlines=[first, second, third], description=description.format(name=name)
        )

    def write_intake(self, county_name: str, topics: Sequence[QuestionTopic]) -> IntakeDraft:
        self._raise_if_error()
        return IntakeDraft(
            landing_headline=f"Roof Replacement Help in {county_name}",
            questions=[_FAKE_QUESTIONS[item.topic] for item in topics],
        )

    def rewrite(self, county_name: str, failed: Sequence[FailedCopy]) -> RegenerateOutput:
        self._raise_if_error()
        name = short_county_name(county_name)
        replacements = {
            "headline": "{name} Roof Option {number}",
            "description": "Request a roof inspection in {name}. Talk with a local roofing team.",
            "landing": "Roof Replacement Help in {name}",
            "question": "Could you tell us more about your roof?",
        }
        assets: list[RegeneratedAssetItem] = []
        for number, item in enumerate(failed, start=1):
            template = replacements[item.kind]
            if item.angle and item.kind == "headline":
                template = "{name} Storm Roof {number}"
            text = template.format(name=name, number=number)
            assets.append(RegeneratedAssetItem(item_id=item.item_id, text=text))
        return RegenerateOutput(assets=assets)


class AnthropicCopyClient(AnthropicModelClient):
    """Live copy: Sonnet writes and rewrites ads, Haiku writes the intake."""

    source: CopySource = "live"

    def write_ads(self, county_name: str, brief: AngleBrief | None, topic: str) -> AdSetDraft:
        prompt = (
            build_control_prompt(county_name)
            if brief is None
            else build_angle_prompt(county_name, brief, topic)
        )
        return self._invoke_structured(
            model=self._sonnet_model, prompt=prompt, response_model=AdSetDraft
        )

    def write_intake(self, county_name: str, topics: Sequence[QuestionTopic]) -> IntakeDraft:
        return self._invoke_structured(
            model=self._haiku_model,
            prompt=build_intake_prompt(county_name, topics),
            response_model=IntakeDraft,
        )

    def rewrite(self, county_name: str, failed: Sequence[FailedCopy]) -> RegenerateOutput:
        return self._invoke_structured(
            model=self._sonnet_model,
            prompt=build_rewrite_prompt(county_name, failed),
            response_model=RegenerateOutput,
        )
