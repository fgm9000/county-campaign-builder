"""County copy workflow: fan-out per angle, single rewrite, review list, route and clients."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

import anthropic
import pytest
from anthropic.types import Message, TextBlock, Usage
from fastapi.testclient import TestClient
from pydantic import SecretStr

from county_campaign_builder.api import create_app
from county_campaign_builder.copy_checks import REPEATED_RULE_ID, repeated_headlines
from county_campaign_builder.copy_client import (
    AdSetDraft,
    AnthropicCopyClient,
    FakeCopyClient,
    IntakeDraft,
)
from county_campaign_builder.copy_graph import (
    CopyDependencies,
    create_copy_dependencies,
    write_county_copy,
)
from county_campaign_builder.copy_prompt import (
    FailedCopy,
    build_angle_prompt,
    build_control_prompt,
    build_intake_prompt,
    build_rewrite_prompt,
)
from county_campaign_builder.county_data import load_county_table
from county_campaign_builder.domain import QuestionTopic
from county_campaign_builder.limits import StrictRateLimiter
from county_campaign_builder.llm import (
    HAIKU_MODEL,
    SONNET_MODEL,
    LlmError,
    RegeneratedAssetItem,
    RegenerateOutput,
)
from county_campaign_builder.models import (
    AngleBrief,
    CountyPackage,
    CountySignals,
    RecentActivity,
)
from county_campaign_builder.recent import StormReportClient
from county_campaign_builder.settings import Settings
from county_campaign_builder.signals import standouts

REPO_ROOT = Path(__file__).resolve().parents[1]
TABLE = load_county_table(REPO_ROOT / "data" / "counties.parquet")
SETTINGS = Settings(fake_model=True)
DALLAS, PINELLAS, COOK = "48113", "12103", "17031"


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


class _Scripted(FakeCopyClient):
    """Fake client with chosen drafts and rewrite answers, recording the calls."""

    def __init__(
        self,
        ads: dict[str, AdSetDraft] | None = None,
        intake: IntakeDraft | None = None,
        answers: dict[str, str] | None = None,
    ) -> None:
        super().__init__()
        self.ads = ads or {}
        self.intake = intake
        self.answers = answers
        self.ad_calls: list[str] = []
        self.rewrites: list[list[FailedCopy]] = []

    def write_ads(self, county_name: str, brief: AngleBrief | None, topic: str) -> AdSetDraft:
        key = brief.angle if brief else "control"
        self.ad_calls.append(key)
        return self.ads.get(key) or super().write_ads(county_name, brief, topic)

    def write_intake(self, county_name: str, topics: Sequence[QuestionTopic]) -> IntakeDraft:
        return self.intake or super().write_intake(county_name, topics)

    def rewrite(self, county_name: str, failed: Sequence[FailedCopy]) -> RegenerateOutput:
        self.rewrites.append(list(failed))
        if self.answers is None:
            return super().rewrite(county_name, failed)
        return RegenerateOutput(
            assets=[
                RegeneratedAssetItem(item_id=item_id, text=text)
                for item_id, text in self.answers.items()
            ]
        )


def _deps(client: FakeCopyClient) -> CopyDependencies:
    return create_copy_dependencies(SETTINGS, client)


def _write(client: FakeCopyClient, fips: str = DALLAS) -> CountyPackage:
    return write_county_copy(_signals(fips), _deps(client))


def _rules(package: CountyPackage) -> set[tuple[str, str]]:
    return {(note.rule_id, note.item) for note in package.needs_human_review}


def _draft(
    *headlines: str, description: str = "Hail questions? Ask a Dallas roofer."
) -> AdSetDraft:
    return AdSetDraft(headlines=list(headlines), description=description)


@pytest.mark.parametrize(
    ("fips", "angles"),
    [(DALLAS, ["hail"]), (PINELLAS, ["tropical", "tornado"]), (COOK, ["wind", "hail", "tornado"])],
)
def test_each_standout_gets_its_own_branch_plus_control(fips: str, angles: list[str]) -> None:
    client = _Scripted()

    package = _write(client, fips)

    assert [angle.brief.angle for angle in package.angles] == angles
    assert sorted(client.ad_calls) == sorted([*angles, "control"])
    assert client.rewrites == []
    assert package.source == "simulated"
    assert len(package.questions) == 5
    assert {question.status for question in package.questions} == {"approved"}
    assert package.needs_human_review == []
    for ads in [*(angle.ads for angle in package.angles), package.control]:
        assert len(ads.headlines) == 3
        assert ads.description is not None


def test_county_without_standouts_still_gets_control_and_intake() -> None:
    signals = _signals(DALLAS).model_copy(update={"standouts": []})

    package = write_county_copy(signals, _deps(FakeCopyClient()))

    assert package.angles == []
    assert len(package.control.headlines) == 3
    assert package.landing_headline is not None


def test_refused_headline_is_rewritten_once() -> None:
    client = _Scripted(
        ads={"hail": _draft("Dallas Hail Help", "Your Roof Was Damaged", "Ask About Hail")},
        answers={"hail.headline_2": "Hail? Ask a Roofer", "control.description": "ignored"},
    )

    package = _write(client)

    hail = package.angles[0].ads
    assert [h.status for h in hail.headlines] == ["approved", "regenerated", "approved"]
    assert hail.headlines[1].text == "Hail? Ask a Roofer"
    assert package.control.description is not None
    assert package.control.description.status == "approved"
    assert len(client.rewrites) == 1
    assert [item.item_id for item in client.rewrites[0]] == ["hail.headline_2"]
    assert "roof-damage-assertion" in client.rewrites[0][0].reasons[0]
    assert package.needs_human_review == []


@pytest.mark.parametrize("answers", [{"hail.headline_2": "Free Roof Now"}, {}])
def test_text_that_still_fails_is_rejected_and_listed(answers: dict[str, str]) -> None:
    client = _Scripted(
        ads={"hail": _draft("Dallas Hail Help", "Insurance Claim Help", "Ask About Hail")},
        answers=answers,
    )

    package = _write(client)

    refused = package.angles[0].ads.headlines[1]
    assert refused.status == "rejected"
    assert refused.rejection_reason
    assert ("asset-rejected", "hail.headline_2") in _rules(package)


def test_headline_repeated_between_angle_and_control_is_rewritten() -> None:
    client = _Scripted(
        ads={"control": _draft("Dallas Roof Help", "Ask About Hail Roofing", "Call a Roofer")}
    )

    package = _write(client)

    assert [item.item_id for item in client.rewrites[0]] == ["control.headline_2"]
    assert package.control.headlines[1].status == "regenerated"
    assert package.angles[0].ads.headlines[2].status == "approved"


def test_ad_set_without_the_county_name_is_rewritten_then_flagged() -> None:
    unnamed = _draft("Hail Roof Help", "Ask About Hail", "Hail? Call a Roofer")
    fixed = _write(_Scripted(ads={"hail": unnamed}))
    still_unnamed = _write(
        _Scripted(ads={"hail": unnamed}, answers={"hail.headline_3": "Hail? Talk to a Roofer"})
    )

    assert "Dallas" in fixed.angles[0].ads.headlines[2].text
    assert fixed.needs_human_review == []
    assert still_unnamed.angles[0].ads.headlines[2].status == "regenerated"
    assert ("headline-without-county-name", "hail") in _rules(still_unnamed)


def test_refused_headline_does_not_count_as_naming_the_county() -> None:
    only_refused_names_it = _draft("Hail Roof Help", "Free Roof For Dallas", "Hail? Call a Roofer")
    client = _Scripted(ads={"hail": only_refused_names_it}, answers={})

    package = _write(client)

    asked = {item.item_id: item.reasons for item in client.rewrites[0]}
    assert list(asked) == ["hail.headline_2"]
    assert any("must name the county" in reason for reason in asked["hail.headline_2"])
    assert package.angles[0].ads.headlines[1].status == "rejected"
    assert ("headline-without-county-name", "hail") in _rules(package)


def test_rewrite_is_told_which_headlines_are_taken() -> None:
    client = _Scripted(
        ads={"hail": _draft("Dallas Hail Help", "Your Roof Was Damaged", "Ask About Hail")}
    )

    _write(client)

    assert "Dallas Hail Help" in client.rewrites[0][0].taken
    assert "Your Roof Was Damaged" not in client.rewrites[0][0].taken
    prompt = build_rewrite_prompt("Dallas County, Texas", client.rewrites[0])
    assert "The replacements must differ from each other." in prompt
    assert "never repeat them: 'Dallas Hail Help'; 'Ask About Hail'" in prompt


def test_missing_headlines_and_extra_ones() -> None:
    package = _write(
        _Scripted(
            ads={
                "hail": _draft("Dallas Hail Help"),
                "control": _draft("Dallas Roofing", "New Roof Options", "Call a Roofer", "Extra"),
            }
        )
    )

    assert ("asset-missing", "hail") in _rules(package)
    assert len(package.control.headlines) == 3


def test_refused_question_leaves_its_topic_uncovered() -> None:
    intake = IntakeDraft(
        landing_headline="Roof Replacement Help",
        questions=[
            "Do you own the home, or do you rent?",
            "How old is the roof we replace in your free new roof plan?",
        ],
    )

    package = _write(_Scripted(intake=intake, answers={}))

    assert [q.status for q in package.questions] == ["approved", "rejected"]
    assert ("missing-qualification-topic", "qualification_topic:roof_age") in _rules(package)
    assert ("asset-rejected", "question.2") in _rules(package)


def test_review_only_wording_reaches_the_review_list() -> None:
    client = _Scripted(
        ads={"hail": _draft("Dallas Hail Help", "Ask About Hail", "Free Hail Roof Inspection")}
    )

    package = _write(client)

    assert package.angles[0].ads.headlines[2].status == "approved"
    assert ("review-free-service", "hail.headline_3") in _rules(package)


def test_model_failure_propagates() -> None:
    with pytest.raises(LlmError):
        _write(FakeCopyClient(simulate_error=True))


def test_fake_headline_fits_for_long_county_names() -> None:
    draft = FakeCopyClient().write_ads("Prince of Wales-Hyder Census Area, Alaska", None, "")

    assert all(len(text) <= 30 for text in draft.headlines)


def test_repeated_angle_headlines_are_reported_across_counties() -> None:
    packages = [_write(FakeCopyClient(), fips) for fips in (DALLAS, COOK)]

    found = repeated_headlines(packages)

    assert {note.rule_id for note in found} == {REPEATED_RULE_ID}
    assert "hail damage check your roof" in {note.item for note in found}
    assert repeated_headlines(packages[:1]) == []


def test_prompts_give_each_branch_only_what_it_may_use() -> None:
    brief = _write(FakeCopyClient()).angles[0].brief
    angle = build_angle_prompt("Dallas County, Texas", brief, "hail and roof replacement")
    recent = build_angle_prompt(
        "Dallas County, Texas", brief.model_copy(update={"mentions_recent": True}), "hail"
    )
    control = build_control_prompt("Dallas County, Texas")

    assert brief.fact in angle
    assert all(item.en in angle for item in brief.do_not_claim)
    assert "no text may mention any other kind of weather" in angle
    assert "Never claim or suggest" not in control
    assert "Do not suggest that a storm happened recently" in angle
    assert "Do not suggest that a storm happened recently" not in recent
    assert "Official record" not in control
    assert "hail" not in control.lower()
    assert '"Dallas"' in control


def test_intake_and_rewrite_prompts() -> None:
    topics = _deps(FakeCopyClient()).vertical.required_question_topics
    intake = build_intake_prompt("Dallas County, Texas", topics)
    failed = [
        FailedCopy("hail.headline_1", "headline", "Bad", ("Too long.",), False, "hail", "hail"),
        FailedCopy("question.1", "question", "Bad?", ("Asserts.",), True, "question"),
    ]
    rewrite = build_rewrite_prompt("Dallas County, Texas", failed)

    assert all(topic.topic in intake for topic in topics)
    assert "hail.headline_1" in rewrite
    assert "At most 30 characters." in rewrite
    assert rewrite.count("Do not suggest a recent storm.") == 1
    assert rewrite.count("of no other weather.") == 1


def test_anthropic_copy_client_uses_one_model_per_task(monkeypatch: pytest.MonkeyPatch) -> None:
    brief = _write(FakeCopyClient()).angles[0].brief
    replies = [
        _draft("A", "B", "C").model_dump_json(),
        _draft("D", "E", "F").model_dump_json(),
        IntakeDraft(landing_headline="L", questions=["Q?"]).model_dump_json(),
        RegenerateOutput(assets=[]).model_dump_json(),
    ]
    calls: list[tuple[str, str]] = []

    def fake_create(*, model: str, messages: list[dict[str, str]], **_: Any) -> Message:
        calls.append((model, messages[0]["content"]))
        return Message(
            id="msg",
            content=[TextBlock(type="text", text=replies.pop(0))],
            model=model,
            role="assistant",
            stop_reason="end_turn",
            type="message",
            usage=Usage(input_tokens=1, output_tokens=1),
        )

    sdk = anthropic.Anthropic(api_key="test-api-key")
    monkeypatch.setattr(sdk.messages, "create", fake_create)
    client = AnthropicCopyClient(client=sdk)

    assert client.write_ads("Dallas County, Texas", brief, "hail").headlines[0] == "A"
    assert client.write_ads("Dallas County, Texas", None, "").headlines[0] == "D"
    assert client.write_intake("Dallas County, Texas", []).landing_headline == "L"
    assert client.rewrite("Dallas County, Texas", []).assets == []
    assert client.source == "live"
    assert [model for model, _ in calls] == [SONNET_MODEL, SONNET_MODEL, HAIKU_MODEL, SONNET_MODEL]
    assert "Official record" in calls[0][1]
    assert "Official record" not in calls[1][1]


def test_dependencies_pick_the_client_from_settings() -> None:
    live = Settings(
        fake_model=False,
        anthropic_api_key=SecretStr("test-api-key"),
        live_access_code=SecretStr("test-code"),
    )

    assert isinstance(create_copy_dependencies(live).client, AnthropicCopyClient)
    assert isinstance(create_copy_dependencies(SETTINGS).client, FakeCopyClient)


def _api(client: FakeCopyClient, settings: Settings = SETTINGS) -> TestClient:
    app = create_app(
        settings=settings,
        storm_reports=_StubReports(),
        copy_deps=_deps(client),
        rate_limiter=StrictRateLimiter(per_minute=100, daily_quota=100),
    )
    return TestClient(app)


class _StubReports(StormReportClient):
    def activity(self, county: Any) -> RecentActivity:
        return _signals(county.fips).recent


def _body(*counties: tuple[str, float, float]) -> dict[str, Any]:
    return {
        "lead_value_usd": 125,
        "conversion_rate": 0.06,
        "counties": [
            {"county_fips": fips, "cpc_usd": {"min": low, "max": high}}
            for fips, low, high in counties
        ],
    }


def test_route_writes_one_county() -> None:
    response = _api(FakeCopyClient()).post("/v1/counties/ads", json=_body((DALLAS, 2, 4)))

    assert response.status_code == 200
    package = CountyPackage.model_validate(response.json())
    assert package.county_fips == DALLAS
    assert [angle.brief.angle for angle in package.angles] == ["hail"]


@pytest.mark.parametrize(
    ("counties", "fragment"),
    [
        (((DALLAS, 2.0, 4.0), (COOK, 2.0, 4.0)), "exactly one county"),
        ((("99999", 2.0, 4.0),), "not found"),
        (((COOK, 11.0, 15.0),), "county_does_not_close"),
    ],
)
def test_route_refuses_before_calling_the_model(
    counties: tuple[tuple[str, float, float], ...], fragment: str
) -> None:
    client = _Scripted()

    response = _api(client).post("/v1/counties/ads", json=_body(*counties))

    assert response.status_code == 422
    assert fragment in response.json()["detail"]
    assert client.ad_calls == []


def test_route_hides_model_failures() -> None:
    response = _api(FakeCopyClient(simulate_error=True)).post(
        "/v1/counties/ads", json=_body((DALLAS, 2, 4))
    )

    assert response.status_code == 502
    assert response.json() == {"detail": "copy_failed"}


def test_live_route_needs_the_access_code() -> None:
    live = Settings(
        fake_model=False,
        anthropic_api_key=SecretStr("test-api-key"),
        live_access_code=SecretStr("test-code"),
    )
    api = _api(FakeCopyClient(), live)
    body = _body((DALLAS, 2, 4))

    assert api.post("/v1/counties/ads", json=body).status_code == 401
    allowed = api.post("/v1/counties/ads", json=body, headers={"X-Access-Code": "test-code"})
    assert allowed.status_code == 200
