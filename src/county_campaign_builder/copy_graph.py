"""LangGraph workflow for one county: one branch per angle, one for the control, one intake."""

from __future__ import annotations

import operator
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Annotated, NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send

from county_campaign_builder.angles import (
    AnglesConfig,
    build_briefs,
    load_angles_config,
    short_county_name,
)
from county_campaign_builder.copy_checks import HEADLINES_PER_SET, CopyKind
from county_campaign_builder.copy_client import (
    AdSetDraft,
    AnthropicCopyClient,
    CopyClient,
    FakeCopyClient,
    IntakeDraft,
)
from county_campaign_builder.copy_prompt import FailedCopy
from county_campaign_builder.copy_review import Slot, review_slots
from county_campaign_builder.domain import (
    ComplianceConfig,
    VerticalConfig,
    load_compliance_config,
    load_verticals_config,
    match_qualification_questions,
)
from county_campaign_builder.models import (
    AdDescription,
    AdHeadline,
    AdSet,
    AngleBrief,
    AnglePackage,
    CountyPackage,
    CountySignals,
    HumanReviewItem,
    LandingHeadline,
    QualificationQuestion,
    normalize_nfc,
)
from county_campaign_builder.settings import Settings

CONTROL = "control"
LANDING = "landing"
QUESTION = "question"


@dataclass(frozen=True)
class CopyDependencies:
    client: CopyClient
    compliance: ComplianceConfig
    angles: AnglesConfig
    vertical: VerticalConfig


class AdBranch(TypedDict):
    """Payload of one ``Send``: the county and the angle, None for the control."""

    county_name: str
    brief: AngleBrief | None


class IntakeBranch(TypedDict):
    county_name: str


class CopyState(TypedDict):
    signals: CountySignals
    drafts: Annotated[list[tuple[str, AdSetDraft]], operator.add]
    intake: NotRequired[IntakeDraft]
    package: NotRequired[CountyPackage]


def create_copy_dependencies(
    settings: Settings, client: CopyClient | None = None
) -> CopyDependencies:
    """Dependencies from settings and the config files of the project."""
    config_dir: Path = settings.project_root / "config"
    if client is None:
        key = settings.anthropic_api_key
        client = (
            FakeCopyClient()
            if settings.fake_model or key is None
            else AnthropicCopyClient(key.get_secret_value())
        )
    angles = load_angles_config(config_dir / "angles.json")
    verticals = load_verticals_config(config_dir / "verticals.json")
    return CopyDependencies(
        client=client,
        compliance=load_compliance_config(config_dir / "compliance.json"),
        angles=angles,
        vertical=verticals.verticals[angles.vertical],
    )


def _slot(
    group: str, item_id: str, kind: CopyKind, text: str, template: FailedCopy | None = None
) -> Slot:
    """A text about to be checked; ``template`` carries what the ad set allows."""
    base = template or FailedCopy(item_id, kind, "", (), recent_allowed=False, subject=group)
    copy = replace(base, item_id=item_id, kind=kind, text=normalize_nfc(text))
    return Slot(group=group, copy=copy)


def _ad_slots(
    group: str, draft: AdSetDraft, brief: AngleBrief | None, deps: CopyDependencies
) -> list[Slot]:
    shared = FailedCopy(
        item_id=group,
        kind="headline",
        text="",
        reasons=(),
        recent_allowed=brief.mentions_recent if brief else False,
        subject=deps.angles.angles[brief.angle].topic if brief else "roof replacement (control)",
        angle=brief.angle if brief else "",
    )
    slots = [
        _slot(group, f"{group}.headline_{number}", "headline", text, shared)
        for number, text in enumerate(draft.headlines[:HEADLINES_PER_SET], start=1)
    ]
    description = _slot(group, f"{group}.description", "description", draft.description, shared)
    return [*slots, description]


def _asset_fields(slot: Slot) -> dict[str, object]:
    return {
        "text": slot.text,
        "status": slot.status,
        "rejection_reason": " ".join(slot.copy.reasons) or None,
    }


def _ad_set(group: str, slots: Sequence[Slot]) -> AdSet:
    mine = [slot for slot in slots if slot.group == group]
    return AdSet(
        headlines=[
            AdHeadline.model_validate(_asset_fields(s)) for s in mine if s.copy.kind == "headline"
        ],
        description=next(
            (
                AdDescription.model_validate(_asset_fields(s))
                for s in mine
                if s.copy.kind == "description"
            ),
            None,
        ),
    )


def _questions(
    slots: Sequence[Slot], vertical: VerticalConfig
) -> tuple[list[QualificationQuestion], list[HumanReviewItem]]:
    """Questions with their topics; a refused question does not cover its topic."""
    mine = [slot for slot in slots if slot.group == QUESTION]
    matched, _ = match_qualification_questions([slot.text for slot in mine], vertical)
    questions = [
        question.model_copy(
            update={
                "status": slot.status,
                "rejection_reason": " ".join(slot.copy.reasons) or None,
            }
        )
        for question, slot in zip(matched, mine, strict=True)
    ]
    usable = [slot.text for slot in mine if slot.status != "rejected"]
    _, missing = match_qualification_questions(usable, vertical)
    notes = [
        HumanReviewItem(
            item=f"qualification_topic:{topic}",
            reason=f"Required qualification topic '{topic}' was not covered.",
            rule_id="missing-qualification-topic",
        )
        for topic in missing
    ]
    return questions, notes


def _missing_headlines(groups: Sequence[str], slots: Sequence[Slot]) -> list[HumanReviewItem]:
    notes: list[HumanReviewItem] = []
    for group in groups:
        count = sum(s.group == group and s.copy.kind == "headline" for s in slots)
        if count < HEADLINES_PER_SET:
            notes.append(
                HumanReviewItem(
                    item=group,
                    reason=f"Expected {HEADLINES_PER_SET} headlines, got {count}.",
                    rule_id="asset-missing",
                )
            )
    return notes


def _build_package(state: CopyState, deps: CopyDependencies) -> CountyPackage:
    signals = state["signals"]
    intake = state["intake"]
    briefs = build_briefs(signals, deps.angles)
    drafts = dict(state["drafts"])
    groups: list[tuple[str, AngleBrief | None]] = [(b.angle, b) for b in briefs]
    groups.append((CONTROL, None))
    slots = [s for key, brief in groups for s in _ad_slots(key, drafts[key], brief, deps)]
    slots.append(_slot(LANDING, "landing.headline", "landing", intake.landing_headline))
    slots += [
        _slot(QUESTION, f"{QUESTION}.{number}", "question", text)
        for number, text in enumerate(intake.questions, start=1)
    ]
    checked, notes = review_slots(
        slots,
        short_county_name(signals.county_name),
        deps.compliance,
        lambda failed: deps.client.rewrite(signals.county_name, failed),
    )
    questions, topic_notes = _questions(checked, deps.vertical)
    landing = next(slot for slot in checked if slot.group == LANDING)
    return CountyPackage(
        county_fips=signals.county_fips,
        county_name=signals.county_name,
        source=deps.client.source,
        signals=signals,
        angles=[AnglePackage(brief=brief, ads=_ad_set(brief.angle, checked)) for brief in briefs],
        control=_ad_set(CONTROL, checked),
        landing_headline=LandingHeadline.model_validate(_asset_fields(landing)),
        questions=questions,
        caveats=deps.angles.caveats,
        test_plan=deps.angles.test_plan,
        needs_human_review=[
            *notes,
            *_missing_headlines([key for key, _ in groups], checked),
            *topic_notes,
        ],
    )


def compile_copy_graph(
    deps: CopyDependencies,
) -> CompiledStateGraph[CopyState, None, CopyState, CopyState]:
    """Fan out the writing, then review everything of the county together."""

    def fan_out(state: CopyState) -> list[Send]:
        signals = state["signals"]
        name = signals.county_name
        briefs = [*build_briefs(signals, deps.angles), None]
        branches = [Send("write_ads", AdBranch(county_name=name, brief=b)) for b in briefs]
        return [*branches, Send("write_intake", IntakeBranch(county_name=name))]

    def write_ads(state: AdBranch) -> dict[str, list[tuple[str, AdSetDraft]]]:
        brief = state["brief"]
        topic = deps.angles.angles[brief.angle].topic if brief else ""
        draft = deps.client.write_ads(state["county_name"], brief, topic)
        return {"drafts": [(brief.angle if brief else CONTROL, draft)]}

    def write_intake(state: IntakeBranch) -> dict[str, IntakeDraft]:
        topics = deps.vertical.required_question_topics
        return {"intake": deps.client.write_intake(state["county_name"], topics)}

    def review(state: CopyState) -> dict[str, CountyPackage]:
        return {"package": _build_package(state, deps)}

    builder: StateGraph[CopyState, None, CopyState, CopyState] = StateGraph(CopyState)
    builder.add_node("write_ads", write_ads)
    builder.add_node("write_intake", write_intake)
    builder.add_node("review", review)
    destinations: list[str] = ["write_ads", "write_intake"]
    builder.add_conditional_edges(START, fan_out, destinations)
    builder.add_edge("write_ads", "review")
    builder.add_edge("write_intake", "review")
    builder.add_edge("review", END)
    return builder.compile()


def write_county_copy(signals: CountySignals, deps: CopyDependencies) -> CountyPackage:
    """Write and check the whole package of one county; model failures propagate."""
    final = compile_copy_graph(deps).invoke({"signals": signals, "drafts": []})
    return CountyPackage.model_validate(final["package"])
