"""Unit tests for domain config loading and compliance guardrails."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from county_campaign_builder.domain import (
    ComplianceConfig,
    HumanReviewRule,
    VerticalsConfig,
    detect_human_review_triggers,
    find_fair_housing_violations,
    load_compliance_config,
    load_verticals_config,
    match_qualification_questions,
)


@pytest.fixture
def compliance_config() -> ComplianceConfig:
    return load_compliance_config()


@pytest.fixture
def verticals_config() -> VerticalsConfig:
    return load_verticals_config()


def test_load_compliance_config_default_and_explicit(tmp_path: Path) -> None:
    default_cfg = load_compliance_config()
    assert default_cfg.character_limits.headline == 30
    assert default_cfg.character_limits.description == 90

    custom_path = tmp_path / "compliance.json"
    custom_data = default_cfg.model_dump()
    custom_data["version"] = "custom-1"
    custom_path.write_text(json.dumps(custom_data), encoding="utf-8")

    loaded = load_compliance_config(custom_path)
    assert loaded.version == "custom-1"


def test_load_compliance_config_missing_and_invalid(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_compliance_config(tmp_path / "missing.json")

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not json", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        load_compliance_config(bad_json)

    invalid_schema = tmp_path / "invalid.json"
    invalid_schema.write_text(json.dumps({"version": "1.0"}), encoding="utf-8")
    with pytest.raises(ValidationError):
        load_compliance_config(invalid_schema)


def test_load_verticals_config_default_and_explicit(tmp_path: Path) -> None:
    default_cfg = load_verticals_config()
    assert list(default_cfg.verticals) == ["roofing"]

    custom_path = tmp_path / "verticals.json"
    custom_data = default_cfg.model_dump()
    custom_data["version"] = "custom-2"
    custom_path.write_text(json.dumps(custom_data), encoding="utf-8")

    loaded = load_verticals_config(custom_path)
    assert loaded.version == "custom-2"


def test_load_verticals_config_missing_and_invalid(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_verticals_config(tmp_path / "missing.json")

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("[", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        load_verticals_config(bad_json)

    invalid_schema = tmp_path / "invalid.json"
    invalid_schema.write_text(json.dumps({"version": "1.0"}), encoding="utf-8")
    with pytest.raises(ValidationError):
        load_verticals_config(invalid_schema)


def test_find_fair_housing_violations(compliance_config: ComplianceConfig) -> None:
    clean = "Sell your Dallas County home as-is with a flexible closing date."
    assert find_fair_housing_violations(clean, compliance_config) == []

    familial = "Quiet community, adults only, no kids and not suitable for children."
    familial_hits = find_fair_housing_violations(familial, compliance_config)
    assert any(hit.startswith("fha-familial-status:") for hit in familial_hits)

    race_religion = "Christian neighborhood in a white community."
    race_hits = find_fair_housing_violations(race_religion, compliance_config)
    assert any(hit.startswith("fha-religion-national-origin-race:") for hit in race_hits)

    disability = "Must be able-bodied; no wheelchairs allowed."
    disability_hits = find_fair_housing_violations(disability, compliance_config)
    assert any(hit.startswith("fha-disability:") for hit in disability_hits)

    blockbusting = "This neighborhood is changing fast—sell before values drop."
    blockbusting_hits = find_fair_housing_violations(blockbusting, compliance_config)
    assert any(hit.startswith("fha-blockbusting:") for hit in blockbusting_hits)


def test_detect_human_review_triggers_and_deduplication(
    compliance_config: ComplianceConfig,
) -> None:
    clean = "Request a local property evaluation for your Dallas home."
    assert detect_human_review_triggers(clean, "Headline 1", compliance_config) == []

    offer_text = "Guaranteed cash offer, close in 7 days with no fees."
    offer_items = detect_human_review_triggers(offer_text, "Ad Copy 1", compliance_config)
    assert len(offer_items) == 1
    assert offer_items[0].item == "Ad Copy 1"
    assert offer_items[0].rule_id == "review-offer-terms"

    insurance_text = "Insurance will cover everything so you get a free roof."
    insurance_items = detect_human_review_triggers(
        insurance_text, "Landing Page", compliance_config
    )
    assert len(insurance_items) == 1
    assert insurance_items[0].rule_id == "review-insurance-claims"

    # Explicit duplicate rule_id entries in config are also deduplicated
    dup_rule = HumanReviewRule(
        rule_id="review-offer-terms",
        reason="Duplicate rule id",
        patterns=[r"\bcash buyer\b"],
    )
    custom_patterns = compliance_config.human_review_patterns.model_copy(
        update={"rules": [*compliance_config.human_review_patterns.rules, dup_rule]}
    )
    custom_cfg = compliance_config.model_copy(update={"human_review_patterns": custom_patterns})
    combined = "Guaranteed cash offer from a cash buyer with a free roof."
    combined_items = detect_human_review_triggers(combined, "headline_1", custom_cfg)
    assert [item.rule_id for item in combined_items] == [
        "review-offer-terms",
        "review-insurance-claims",
    ]


def test_match_qualification_questions_all_topics_partial_and_unmatched(
    verticals_config: VerticalsConfig,
) -> None:
    roofing = verticals_config.verticals["roofing"]

    all_questions = [
        "Do you own the home, or do you rent?",
        "How old is the roof?",
        "Have you noticed a leak or damage?",
        "Do you want a replacement or a repair?",
        "Have you opened an insurance claim?",
    ]
    matched, missing = match_qualification_questions(all_questions, roofing)
    assert missing == []
    assert [q.question_index for q in matched] == [1, 2, 3, 4, 5]
    assert [q.topic for q in matched] == [
        "homeowner",
        "roof_age",
        "damage_type",
        "replacement_vs_repair",
        "insurance_claim",
    ]
    assert all(q.why is not None and q.status == "approved" for q in matched)

    partial = ["How old is the roof?", "What is your favorite color?"]
    partial_matched, partial_missing = match_qualification_questions(partial, roofing)
    assert partial_matched[0].topic == "roof_age"
    assert partial_matched[1].topic is None
    assert partial_matched[1].why is None
    assert partial_missing == [
        "homeowner",
        "damage_type",
        "replacement_vs_repair",
        "insurance_claim",
    ]


def test_question_touching_two_topics_takes_the_one_still_unlabelled(
    verticals_config: VerticalsConfig,
) -> None:
    roofing = verticals_config.verticals["roofing"]
    questions = [
        "Have you noticed a leak?",
        "Do you have an open insurance claim for roof damage?",
        "Any other damage?",
    ]

    matched, _ = match_qualification_questions(questions, roofing)

    assert [q.topic for q in matched] == ["damage_type", "insurance_claim", "damage_type"]


@pytest.mark.parametrize(
    "promise",
    [
        "Close in 7–14 Days",
        "Close in as few as 7-14 days. No hidden fees or repair requests.",
        "Close in as little as 7–14 days, or on the timeline that works for you",
        "Fast closing—typically 7-14 days",
        "We close in days, not months.",
        "Cash Offer in 24 Hours",
        "No agent commission (saves 5–6%)",
        "Zero real estate commissions or closing fees",
        "Sell without paying agent fees",
        "Green unit economics guarantee profitability",
        "Launch now with no optimization risk",
    ],
)
def test_offer_promises_seen_in_real_output_go_to_human_review(promise: str) -> None:
    items = detect_human_review_triggers(promise, "headline_1", load_compliance_config())

    assert [item.rule_id for item in items] == ["review-offer-terms"]


@pytest.mark.parametrize(
    "plain",
    [
        "No Costly Repairs Needed",
        "No showings, no open houses, no contingencies",
        "Are you looking to close within 30 days, 60 days, or do you have more flexibility?",
        "Sell on your exact timeline.",
        "Consent is not a condition of purchase. Reply STOP to opt out.",
        "Owner-occupied homes owned free and clear: 42.69%",
    ],
)
def test_plain_wording_is_not_sent_to_human_review(plain: str) -> None:
    assert detect_human_review_triggers(plain, "headline_1", load_compliance_config()) == []
