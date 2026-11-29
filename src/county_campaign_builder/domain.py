"""Config contracts and compliance guardrails for the county copy."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path

from county_campaign_builder.models import Contract, HumanReviewItem, QualificationQuestion

DEFAULT_PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_COMPLIANCE_CONFIG_PATH = DEFAULT_PROJECT_ROOT / "config" / "compliance.json"
DEFAULT_VERTICALS_CONFIG_PATH = DEFAULT_PROJECT_ROOT / "config" / "verticals.json"
PLACEHOLDER = re.compile(r"\[[^\[\]\n]{1,60}\]")


class CharacterLimits(Contract):
    """Maximum character counts for ad copy."""

    headline: int
    description: int
    source: str


class FairHousingRule(Contract):
    """Single Fair Housing rule with forbidden regex patterns."""

    rule_id: str
    reference: str
    description: str
    forbidden_patterns: list[str]


class FairHousingConfig(Contract):
    """Fair Housing compliance ruleset and protected classes."""

    source: str
    protected_classes: list[str]
    rules: list[FairHousingRule]


class HumanReviewRule(Contract):
    """Pattern rule that routes unverifiable claims to human review."""

    rule_id: str
    reason: str
    patterns: list[str]


class HumanReviewPatternsConfig(Contract):
    """Collection of human-review trigger rules."""

    description: str
    rules: list[HumanReviewRule]


class CopyRule(Contract):
    """Wording rule for roofing copy: any matching pattern breaks it."""

    rule_id: str
    description: str
    patterns: list[str]


class WeatherWords(Contract):
    """Words an angle may use for its weather, and those that belong to other angles."""

    own: list[str]
    other: list[str]


class RoofingCopyConfig(Contract):
    """Roofing copy rules, grouped by the texts they apply to."""

    source: str
    assertions: list[CopyRule]
    promises: list[CopyRule]
    ad_only: list[CopyRule]
    current_event: list[CopyRule]
    review: list[CopyRule]
    angle_weather: dict[str, WeatherWords]


class ComplianceConfig(Contract):
    """Validated compliance configuration loaded from ``config/compliance.json``."""

    version: str
    disclaimer: str
    character_limits: CharacterLimits
    fair_housing: FairHousingConfig
    human_review_patterns: HumanReviewPatternsConfig
    roofing_copy: RoofingCopyConfig


class QuestionTopic(Contract):
    """Required qualification topic and matching keyword patterns for a vertical."""

    topic: str
    why: str
    keywords: list[str]


class VerticalConfig(Contract):
    """One vertical and the topics its qualification questions must cover."""

    label: str
    required_question_topics: list[QuestionTopic]


class VerticalsConfig(Contract):
    """Validated verticals configuration loaded from ``config/verticals.json``."""

    version: str
    verticals: dict[str, VerticalConfig]


def load_compliance_config(path: Path | None = None) -> ComplianceConfig:
    """Load and validate compliance guardrails from a JSON config file."""
    config_path = path if path is not None else DEFAULT_COMPLIANCE_CONFIG_PATH
    data = json.loads(config_path.read_text(encoding="utf-8"))
    return ComplianceConfig.model_validate(data)


def load_verticals_config(path: Path | None = None) -> VerticalsConfig:
    """Load and validate vertical definitions from a JSON config file."""
    config_path = path if path is not None else DEFAULT_VERTICALS_CONFIG_PATH
    data = json.loads(config_path.read_text(encoding="utf-8"))
    return VerticalsConfig.model_validate(data)


def find_placeholders(text: str) -> list[str]:
    """Report bracketed blanks, such as [contact number], left unfilled by the model."""
    return [f"Contains an unfilled placeholder: {found}." for found in PLACEHOLDER.findall(text)]


def find_fair_housing_violations(text: str, config: ComplianceConfig) -> list[str]:
    """Check text against Fair Housing forbidden patterns and return rule violation strings."""
    violations: list[str] = []
    for rule in config.fair_housing.rules:
        if any(re.search(pattern, text, re.IGNORECASE) for pattern in rule.forbidden_patterns):
            violations.append(f"{rule.rule_id}: {rule.description}")
    return violations


def detect_human_review_triggers(
    text: str,
    item_name: str,
    config: ComplianceConfig,
) -> list[HumanReviewItem]:
    """Detect unverifiable claims requiring human review, deduplicated by rule_id."""
    items: list[HumanReviewItem] = []
    seen_rule_ids: set[str] = set()
    for rule in config.human_review_patterns.rules:
        if rule.rule_id in seen_rule_ids:
            continue
        if any(re.search(pattern, text, re.IGNORECASE) for pattern in rule.patterns):
            seen_rule_ids.add(rule.rule_id)
            items.append(HumanReviewItem(item=item_name, reason=rule.reason, rule_id=rule.rule_id))
    return items


def match_qualification_questions(
    questions: Sequence[str],
    vertical_config: VerticalConfig,
) -> tuple[list[QualificationQuestion], list[str]]:
    """Match qualification questions to vertical topics and return any missing required topics."""
    qualification_questions: list[QualificationQuestion] = []
    matched_topics: set[str] = set()
    labelled: set[str] = set()

    for idx, question_text in enumerate(questions, start=1):
        matching_topics = [
            topic
            for topic in vertical_config.required_question_topics
            if any(re.search(keyword, question_text, re.IGNORECASE) for keyword in topic.keywords)
        ]
        for topic in matching_topics:
            matched_topics.add(topic.topic)
        # A question that touches several topics takes one that no earlier question took.
        fresh = [topic for topic in matching_topics if topic.topic not in labelled]
        first_match = next(iter(fresh or matching_topics), None)
        if first_match is not None:
            labelled.add(first_match.topic)

        qualification_questions.append(
            QualificationQuestion(
                question_index=idx,
                question=question_text,
                topic=first_match.topic if first_match is not None else None,
                why=first_match.why if first_match is not None else None,
            )
        )

    missing_topics = [
        topic.topic
        for topic in vertical_config.required_question_topics
        if topic.topic not in matched_topics
    ]
    return qualification_questions, missing_topics
