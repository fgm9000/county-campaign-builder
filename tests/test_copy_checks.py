"""Roofing wording rules and the curated angle guidance."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from county_campaign_builder.angles import (
    build_briefs,
    load_angles_config,
    recent_note,
    short_county_name,
)
from county_campaign_builder.copy_checks import (
    CopyKind,
    check_copy,
    headline_key,
    names_county,
    review_items,
)
from county_campaign_builder.county_data import load_county_table
from county_campaign_builder.domain import (
    load_compliance_config,
    load_verticals_config,
    match_qualification_questions,
)
from county_campaign_builder.models import (
    CountySignals,
    RecentActivity,
    RecentEvent,
    RecentEventKind,
)
from county_campaign_builder.signals import DAY_COLUMNS, standouts

REPO_ROOT = Path(__file__).resolve().parents[1]
TABLE = load_county_table(REPO_ROOT / "data" / "counties.parquet")
COMPLIANCE = load_compliance_config()
ANGLES = load_angles_config()


def _recent(*events: tuple[RecentEventKind, int, date], available: bool = True) -> RecentActivity:
    return RecentActivity(
        available=available,
        source="IEM",
        window_start=date(2025, 11, 28),
        window_end=date(2026, 11, 28),
        events=[
            RecentEvent(event=kind, days=2, last_date=last, days_in_last_90=fresh)
            for kind, fresh, last in events
        ],
    )


@pytest.mark.parametrize(
    ("text", "rule_id"),
    [
        ("Your Roof Was Damaged", "roof-damage-assertion"),
        ("Fix Your Damaged Roof", "roof-damage-assertion"),
        ("Replace Your Old Roof", "roof-damage-assertion"),
        ("Your Shingles Need Work", "roof-damage-assertion"),
        ("You Have Roof Damage", "roof-damage-assertion"),
        ("Get a Free Roof", "roof-free-or-coverage-promise"),
        ("Insurance Will Cover It", "roof-free-or-coverage-promise"),
        ("We Waive Your Deductible", "roof-free-or-coverage-promise"),
        ("Insurance Claim Help", "roof-insurance-topic"),
        ("Frequent Hail? Call Us", "roof-frequency-claim"),
        ("Winds Are Common Here", "roof-frequency-claim"),
        ("Storm Winds Hit Cook County", "roof-unsupported-current-storm"),
        ("Recent Hail? Check In", "roof-unsupported-current-storm"),
        ("Repairs After the Storm", "roof-unsupported-current-storm"),
    ],
)
def test_headline_wording_that_is_refused(text: str, rule_id: str) -> None:
    problems = check_copy(text, "headline", False, COMPLIANCE)

    assert any(problem.startswith(rule_id) for problem in problems), problems


@pytest.mark.parametrize(
    "text",
    [
        "Hail Damage? Check Your Roof",
        "Is Your Roof Storm-Ready?",
        "Does Your Roof Need Repair?",
        "Do Your Shingles Need Work?",
        "Hit by Hail? Ask a Roofer",
        "Prepare for Tornado Season",
        "Dallas Roof Replacement",
    ],
)
def test_headlines_that_ask_or_invite_pass(text: str) -> None:
    assert check_copy(text, "headline", False, COMPLIANCE) == []


def test_recent_storm_wording_needs_a_recent_report() -> None:
    text = "Hail Hit Dallas. Ask Us"

    assert check_copy(text, "headline", True, COMPLIANCE) == []
    assert check_copy(text, "headline", False, COMPLIANCE)


def test_questions_may_confirm_damage_and_insurance_but_not_promise() -> None:
    asked = "Have you opened an insurance claim after the recent storm?"
    damage = "Do you know if your roof has storm damage?"

    assert check_copy(asked, "question", False, COMPLIANCE) == []
    assert check_copy(damage, "question", False, COMPLIANCE) == []
    assert check_copy(damage, "landing", False, COMPLIANCE)
    assert check_copy("Insurance will pay, right?", "question", False, COMPLIANCE)


@pytest.mark.parametrize(
    ("text", "kind", "fragment"),
    [
        ("x" * 31, "headline", "30 character limit"),
        ("x" * 91, "description", "90 character limit"),
        ("", "description", "empty"),
        ("Call [phone] today", "landing", "placeholder"),
        ("Perfect for singles", "landing", "fha-familial-status"),
    ],
)
def test_general_limits_still_apply(text: str, kind: CopyKind, fragment: str) -> None:
    assert any(fragment in problem for problem in check_copy(text, kind, False, COMPLIANCE))


def test_free_inspection_passes_but_goes_to_review() -> None:
    text = "Request a free roof inspection"

    assert check_copy(text, "description", False, COMPLIANCE) == []
    found = review_items(text, "hail.description", COMPLIANCE)
    assert "review-free-service" in {item.rule_id for item in found}
    assert review_items("Ask a roofer", "x", COMPLIANCE) == []


@pytest.mark.parametrize(
    ("angle", "kind", "text", "rule_id"),
    [
        ("hail", "headline", "After Hail, Check Your Roof", "roof-unsupported-current-storm"),
        ("hail", "headline", "Roof Check After Hail", "roof-unsupported-current-storm"),
        ("tornado", "headline", "Built For Florida Tornadoes", "roof-resistance-promise"),
        ("tornado", "headline", "Tornado-Proof Roofing", "roof-resistance-promise"),
        ("", "description", "Roofs that withstand any storm.", "roof-resistance-promise"),
        (
            "tropical",
            "description",
            "Protect your home with a roof built for Florida weather.",
            "roof-resistance-promise",
        ),
        ("hail", "headline", "Dallas Roof Replacement", "roof-angle-missing-weather"),
        ("tornado", "headline", "Check Your Roof This Year", "roof-angle-missing-weather"),
        ("wind", "description", "Thunder, wind and hail take a toll.", "roof-angle-mixed-weather"),
        ("hail", "headline", "Hail and Wind Roofing", "roof-angle-mixed-weather"),
        (
            "wind",
            "description",
            "Schedule a roof inspection after severe thunderstorm winds in Cook County.",
            "roof-unsupported-current-storm",
        ),
        ("tornado", "headline", "Tornado-Tested Cook Roofs?", "roof-resistance-promise"),
        (
            "hail",
            "description",
            "Request a quote for roof replacement in Dallas County.",
            "roof-angle-missing-weather",
        ),
        (
            "hail",
            "description",
            "Find out if hail left damage. Ask a Dallas roofer.",
            "roof-unsupported-current-storm",
        ),
        (
            "wind",
            "description",
            "Check what storms may have caused in Cook County.",
            "roof-unsupported-current-storm",
        ),
        ("wind", "headline", "Wind-Rated Shingles", "roof-resistance-promise"),
    ],
)
def test_texts_found_in_the_first_live_review_are_refused(
    angle: str, kind: CopyKind, text: str, rule_id: str
) -> None:
    problems = check_copy(text, kind, False, COMPLIANCE, angle=angle)

    assert any(problem.startswith(rule_id) for problem in problems), problems


@pytest.mark.parametrize(
    ("angle", "kind", "text"),
    [
        ("wind", "headline", "Wind Lift Your Shingles?"),
        ("tornado", "headline", "Ready for the Next Tornado?"),
        ("tropical", "headline", "Hurricane Wind Roof Check"),
        ("hail", "description", "Hail on your mind? Request a quote in Dallas County."),
        ("", "headline", "Dallas Roof Replacement"),
        ("tornado", "headline", "Check Up After Storm Season"),
        ("", "description", "Look after your roof before storms arrive."),
    ],
)
def test_angle_texts_that_stay_on_their_weather_pass(angle: str, kind: CopyKind, text: str) -> None:
    assert check_copy(text, kind, False, COMPLIANCE, angle=angle) == []


@pytest.mark.parametrize(
    "text",
    [
        "Expert Roofers Near You",
        "Trusted local contractors.",
        "Quality roof replacement",
        "Request a no-obligation quote",
        "Impact-resistant shingles",
    ],
)
def test_unverifiable_claims_pass_but_go_to_review(text: str) -> None:
    found = review_items(text, "control.headline_1", COMPLIANCE)

    assert "review-unverifiable-claim" in {item.rule_id for item in found}


def test_headline_comparison_ignores_case_and_punctuation() -> None:
    assert headline_key("Storm-Ready Roof?") == headline_key("storm ready roof")
    assert names_county("St Louis Roof Help", "St. Louis")
    assert not names_county("Local Roof Help", "Dallas")


@pytest.mark.parametrize(
    ("county_name", "short"),
    [
        ("Dallas County, Texas", "Dallas"),
        ("Orleans Parish, Louisiana", "Orleans"),
        ("Nome Census Area, Alaska", "Nome"),
        ("Baltimore city, Maryland", "Baltimore city"),
    ],
)
def test_short_county_name(county_name: str, short: str) -> None:
    assert short_county_name(county_name) == short


def test_every_storm_kind_has_curated_guidance() -> None:
    assert set(ANGLES.angles) == set(DAY_COLUMNS)
    assert set(COMPLIANCE.roofing_copy.angle_weather) == set(DAY_COLUMNS)
    assert len(ANGLES.caveats) == 4


def test_recent_note_only_allows_fresh_reports_of_the_same_kind() -> None:
    fresh = _recent(
        ("wind", 1, date(2026, 9, 20)),
        ("wind_damage", 2, date(2026, 9, 11)),
        ("hail", 0, date(2026, 6, 7)),
    )

    note, allowed = recent_note("wind", fresh)
    assert allowed is True
    assert "2026-09-20" in note
    assert recent_note("hail", fresh)[1] is False
    assert recent_note("tornado", fresh)[1] is False
    unavailable = recent_note("wind", _recent(available=False))
    assert unavailable == ("Recent reports are unavailable.", False)


def test_briefs_follow_the_standouts_with_a_fact_written_by_code() -> None:
    county = TABLE["48113"]
    signals = CountySignals(
        county_fips=county.fips,
        county_name=county.county_name,
        owner_occupied=county.owner_occupied,
        standouts=standouts(county, TABLE),
        recent=_recent(),
    )

    briefs = build_briefs(signals, ANGLES)

    assert [brief.angle for brief in briefs] == ["hail"]
    assert briefs[0].fact == (
        "Dallas County, Texas, 2020-2024: 34 days with hail of 1 inch or larger, more than 98.2% "
        "of the 282 counties with 100,000 households or more. Source: NOAA Storm Events."
    )
    assert briefs[0].mentions_recent is False


def test_homeowner_question_covers_the_homeowner_topic() -> None:
    roofing = load_verticals_config().verticals["roofing"]
    question = "Are you the homeowner or authorized to make decisions about your roof?"

    _, missing = match_qualification_questions([question], roofing)

    assert "homeowner" not in missing


def test_season_wording_passes_but_goes_to_review() -> None:
    text = "Hurricane Season in Pinellas"

    assert check_copy(text, "headline", False, COMPLIANCE, angle="tropical") == []
    found = review_items(text, "tropical.headline_1", COMPLIANCE)
    assert [item.rule_id for item in found] == ["review-season-timing"]
