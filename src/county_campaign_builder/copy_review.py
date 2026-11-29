"""Check every written text, rewrite the refused ones once and list what a person must see."""

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, replace

from county_campaign_builder.copy_checks import check_copy, headline_key, names_county, review_items
from county_campaign_builder.copy_prompt import FailedCopy
from county_campaign_builder.domain import ComplianceConfig
from county_campaign_builder.llm import RegenerateOutput
from county_campaign_builder.models import AssetStatus, HumanReviewItem, normalize_nfc

NO_COUNTY_RULE_ID = "headline-without-county-name"
NO_COUNTY_REASON = "At least one headline of this set must name the county."

Rewriter = Callable[[Sequence[FailedCopy]], RegenerateOutput]


@dataclass(frozen=True)
class Slot:
    """One text on its way into the package; ``group`` is the ad set or the intake part."""

    group: str
    copy: FailedCopy
    status: AssetStatus = "approved"

    @property
    def text(self) -> str:
        return self.copy.text


def _groups_without_county(
    slots: Sequence[Slot], short_name: str, refused: Collection[str]
) -> list[Slot]:
    """Per ad set where no usable headline names the county, the one that should name it.

    A refused headline does not count. It is also the one to replace, so that good headlines stay;
    without one, the last headline is chosen.
    """
    headlines: dict[str, list[Slot]] = {}
    for slot in slots:
        if slot.copy.kind == "headline":
            headlines.setdefault(slot.group, []).append(slot)
    chosen: list[Slot] = []
    for group in headlines.values():
        usable = [slot for slot in group if slot.copy.item_id not in refused]
        if not any(names_county(slot.text, short_name) for slot in usable):
            unusable = [slot for slot in group if slot.copy.item_id in refused]
            chosen.append((unusable or group)[-1])
    return chosen


def _refusals(slots: Sequence[Slot], compliance: ComplianceConfig) -> dict[str, list[str]]:
    """Blocking problems per item: wording rules, limits and repeated headlines."""
    problems: dict[str, list[str]] = {}
    seen: set[str] = set()
    for slot in slots:
        item = slot.copy
        found = check_copy(item.text, item.kind, item.recent_allowed, compliance, angle=item.angle)
        if item.kind == "headline":
            key = headline_key(item.text)
            if key in seen:
                found.append("Repeats another headline of this county.")
            seen.add(key)
        if found:
            problems[item.item_id] = found
    return problems


def _requests(
    slots: Sequence[Slot], short_name: str, compliance: ComplianceConfig
) -> list[FailedCopy]:
    problems = _refusals(slots, compliance)
    for slot in _groups_without_county(slots, short_name, set(problems)):
        problems.setdefault(slot.copy.item_id, []).append(NO_COUNTY_REASON)
    taken = tuple(
        slot.text
        for slot in slots
        if slot.copy.kind == "headline" and slot.copy.item_id not in problems
    )
    return [
        replace(
            slot.copy,
            reasons=tuple(problems[slot.copy.item_id]),
            taken=taken if slot.copy.kind == "headline" else (),
        )
        for slot in slots
        if slot.copy.item_id in problems
    ]


def review_slots(
    slots: Sequence[Slot], short_name: str, compliance: ComplianceConfig, rewrite: Rewriter
) -> tuple[list[Slot], list[HumanReviewItem]]:
    """Rewrite refused texts once; what still fails stays in the package marked as rejected."""
    requests = _requests(slots, short_name, compliance)
    answers: dict[str, str] = {}
    if requests:
        wanted = {item.item_id for item in requests}
        answers = {
            asset.item_id: normalize_nfc(asset.text)
            for asset in rewrite(requests).assets
            if asset.item_id in wanted
        }
    rewritten = [
        replace(
            slot, copy=replace(slot.copy, text=answers[slot.copy.item_id]), status="regenerated"
        )
        if slot.copy.item_id in answers
        else slot
        for slot in slots
    ]
    refused = _refusals(rewritten, compliance)
    final = [
        replace(slot, status="rejected", copy=replace(slot.copy, reasons=tuple(reasons)))
        if (reasons := refused.get(slot.copy.item_id))
        else slot
        for slot in rewritten
    ]
    return final, _notes(final, short_name, compliance)


def _notes(
    slots: Sequence[Slot], short_name: str, compliance: ComplianceConfig
) -> list[HumanReviewItem]:
    notes: list[HumanReviewItem] = []
    for slot in slots:
        item = slot.copy
        notes += review_items(item.text, item.item_id, compliance)
        if slot.status == "rejected":
            notes.append(
                HumanReviewItem(
                    item=item.item_id, reason=" ".join(item.reasons), rule_id="asset-rejected"
                )
            )
    rejected = {slot.copy.item_id for slot in slots if slot.status == "rejected"}
    notes += [
        HumanReviewItem(item=slot.group, reason=NO_COUNTY_REASON, rule_id=NO_COUNTY_RULE_ID)
        for slot in _groups_without_county(slots, short_name, rejected)
    ]
    return notes
