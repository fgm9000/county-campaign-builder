"""Pure wording checks for roofing copy: what is refused and what a person must confirm."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Literal

from county_campaign_builder.domain import (
    ComplianceConfig,
    CopyRule,
    detect_human_review_triggers,
    find_fair_housing_violations,
    find_placeholders,
)
from county_campaign_builder.models import CountyPackage, HumanReviewItem

CopyKind = Literal["headline", "description", "landing", "question"]
HEADLINES_PER_SET = 3
REPEATED_RULE_ID = "headline-repeated-across-counties"
MIXED_RULE_ID = "roof-angle-mixed-weather"
OFF_ANGLE_RULE_ID = "roof-angle-missing-weather"


def _broken(text: str, rules: Sequence[CopyRule]) -> list[str]:
    return [
        f"{rule.rule_id}: {rule.description}"
        for rule in rules
        if any(re.search(pattern, text, re.IGNORECASE) for pattern in rule.patterns)
    ]


def _mentions(text: str, patterns: Sequence[str]) -> bool:
    return any(re.search(pattern, text, re.IGNORECASE) for pattern in patterns)


def _weather_problems(
    text: str, kind: CopyKind, angle: str, compliance: ComplianceConfig
) -> list[str]:
    """An angle speaks of its own weather in every headline, and of no other anywhere."""
    words = compliance.roofing_copy.angle_weather.get(angle)
    if words is None or kind not in ("headline", "description"):
        return []
    problems: list[str] = []
    if _mentions(text, words.other):
        problems.append(f"{MIXED_RULE_ID}: Speak only of the {angle} angle weather.")
    if kind == "headline" and not _mentions(text, words.own):
        problems.append(f"{OFF_ANGLE_RULE_ID}: Name the {angle} angle weather or storms.")
    return problems


def check_copy(
    text: str,
    kind: CopyKind,
    recent_allowed: bool,
    compliance: ComplianceConfig,
    angle: str = "",
) -> list[str]:
    """Reasons to refuse a text; an empty list means it passes."""
    problems: list[str] = []
    limits = compliance.character_limits
    maximum = {"headline": limits.headline, "description": limits.description}.get(kind)
    if maximum is not None and len(text) > maximum:
        problems.append(f"Exceeds {maximum} character limit ({len(text)} chars).")
    if not text:
        problems.append("Text is empty.")
    problems += find_fair_housing_violations(text, compliance)
    problems += find_placeholders(text)
    rules = compliance.roofing_copy
    problems += _broken(text, rules.promises)
    if kind != "question":
        # Questions are where damage, insurance and timing get confirmed; ads only invite.
        problems += _broken(text, rules.assertions)
        problems += _broken(text, rules.ad_only)
        if not recent_allowed:
            problems += _broken(text, rules.current_event)
    return problems + _weather_problems(text, kind, angle, compliance)


def review_items(text: str, item: str, compliance: ComplianceConfig) -> list[HumanReviewItem]:
    """Claims that pass the code but that only a person can confirm."""
    found = detect_human_review_triggers(text, item, compliance)
    for rule in compliance.roofing_copy.review:
        if _broken(text, [rule]):
            found.append(HumanReviewItem(item=item, reason=rule.description, rule_id=rule.rule_id))
    return found


def headline_key(text: str) -> str:
    """Compare headlines ignoring case, punctuation and spacing."""
    return " ".join(re.findall(r"[a-z0-9]+", text.casefold()))


def names_county(text: str, short_name: str) -> bool:
    return headline_key(short_name) in headline_key(text)


def repeated_headlines(packages: Sequence[CountyPackage]) -> list[HumanReviewItem]:
    """Angle headlines that appear in more than one county."""
    seen: dict[str, set[str]] = {}
    for package in packages:
        for angle in package.angles:
            for headline in angle.ads.headlines:
                seen.setdefault(headline_key(headline.text), set()).add(package.county_name)
    return [
        HumanReviewItem(
            item=key,
            reason=f"Same angle headline in: {'; '.join(sorted(counties))}.",
            rule_id=REPEATED_RULE_ID,
        )
        for key, counties in seen.items()
        if len(counties) > 1
    ]
