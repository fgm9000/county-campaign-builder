"""Prompts for the per-angle ads, the control, the intake and the single rewrite."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from county_campaign_builder.angles import short_county_name
from county_campaign_builder.copy_checks import HEADLINES_PER_SET, CopyKind
from county_campaign_builder.domain import QuestionTopic
from county_campaign_builder.models import AngleBrief

HEADLINE_MAX_CHARS = 30
DESCRIPTION_MAX_CHARS = 90
# Asked of the model so that small overshoots still fit the real limit.
DESCRIPTION_TARGET_CHARS = 80
CAMPAIGN = "a pay-per-lead roof replacement campaign"
NO_RECENT_RULE = (
    "- Do not suggest that a storm happened recently or just now, and do not write as if a "
    "particular storm had already hit."
)
AD_INSURANCE_RULE = "- Never promise or mention a free roof, insurance, claims or deductibles."
INTAKE_INSURANCE_RULE = (
    "- Never promise a free roof, insurance coverage, claim payment or deductible help.\n"
    "- The landing headline never mentions insurance or claims; a question may ask whether "
    "a claim exists."
)


@dataclass(frozen=True)
class FailedCopy:
    """One refused text and what its replacement must respect."""

    item_id: str
    kind: CopyKind
    text: str
    reasons: tuple[str, ...]
    recent_allowed: bool
    subject: str
    angle: str = ""
    # Headlines of the county that passed, which a replacement must not repeat.
    taken: tuple[str, ...] = ()


def _wording_rules(insurance: str = AD_INSURANCE_RULE) -> str:
    return (
        "- Ask or invite. Never state that the reader's roof is damaged, old or failing.\n"
        f"{insurance}\n"
        "- Never say storms are frequent, common, constant or unusual now.\n"
        "- Never promise that a roof resists, withstands or is proof against any weather.\n"
        "- No statistics, dates, prices, percentages, number of days or hours.\n"
        "- Never leave bracketed blanks such as [phone].\n"
        "- Fair Housing: no preference or limitation about who lives in a home."
    )


def _ad_rules(county_name: str, recent_allowed: bool) -> str:
    recent = "" if recent_allowed else f"\n{NO_RECENT_RULE}"
    return (
        f"Rules:\n- Return exactly {HEADLINES_PER_SET} headlines (at most {HEADLINE_MAX_CHARS} "
        "characters each) and 1 description, counting spaces and punctuation.\n"
        f"- Aim for a description of up to {DESCRIPTION_TARGET_CHARS} characters; it is refused "
        f"above {DESCRIPTION_MAX_CHARS}.\n"
        f'- At least one headline must contain "{short_county_name(county_name)}".\n'
        "- The headlines must differ from each other.\n"
        f"{_wording_rules()}{recent}"
    )


def build_angle_prompt(county_name: str, brief: AngleBrief, topic: str) -> str:
    """Ads for one angle: the model sees one fact, written by code."""
    forbidden = "\n".join(f"- {item.en}" for item in brief.do_not_claim)
    return (
        f"You write Google Responsive Search Ad copy for {CAMPAIGN} in {county_name}.\n"
        f"Write for one local angle only: {topic}.\n"
        f"Official record (context only, never quote numbers): {brief.fact}\n"
        f"Recent reports: {brief.recent_note}\n"
        "Every headline and the description must name this weather or storms, and no text may "
        "mention any other kind of weather. Generic roofing lines belong to the control: do not "
        "write them.\n"
        f"Never claim or suggest:\n{forbidden}\n\n"
        f"{_ad_rules(county_name, brief.mentions_recent)}"
    )


def build_control_prompt(county_name: str) -> str:
    """The control knows only the county and the vertical."""
    return (
        f"You write Google Responsive Search Ad copy for {CAMPAIGN} in {county_name}.\n\n"
        f"{_ad_rules(county_name, recent_allowed=False)}"
    )


def build_intake_prompt(county_name: str, topics: Sequence[QuestionTopic]) -> str:
    """Landing page headline and one qualification question per required topic."""
    topic_lines = "\n".join(f"- {item.topic}: {item.why}" for item in topics)
    return (
        f"You prepare the lead form of {CAMPAIGN} in {county_name}.\n\n"
        "Return:\n"
        "- landing_headline: one headline for the top of the landing page.\n"
        f"- questions: exactly {len(topics)} short intake questions, one per topic below, in the "
        "same order.\n"
        f"{topic_lines}\n\n"
        f"Rules:\n{_wording_rules(INTAKE_INSURANCE_RULE)}\n"
        f"{NO_RECENT_RULE}"
    )


def build_rewrite_prompt(county_name: str, failed: Sequence[FailedCopy]) -> str:
    """Rewrite only the refused texts, each with its own reasons and limits."""
    limits = {"headline": HEADLINE_MAX_CHARS, "description": DESCRIPTION_MAX_CHARS}
    blocks: list[str] = []
    only_intake = all(item.kind in ("question", "landing") for item in failed)
    insurance = INTAKE_INSURANCE_RULE if only_intake else AD_INSURANCE_RULE
    for item in failed:
        maximum = f" At most {limits[item.kind]} characters." if item.kind in limits else ""
        recent = "" if item.recent_allowed else " Do not suggest a recent storm."
        if item.angle:
            recent += " Speak of this subject's weather or storms, and of no other weather."
        blocks.append(
            f"- item_id: {item.item_id}\n  type: {item.kind}; subject: {item.subject}.{maximum}"
            f"{recent}\n  refused text: {item.text!r}\n  why: {' '.join(item.reasons)}"
        )
    taken = list(dict.fromkeys(text for item in failed for text in item.taken))
    in_use = ""
    if taken:
        listed = "; ".join(repr(text) for text in taken)
        in_use = f"Headlines already in use, never repeat them: {listed}\n"
    return (
        f"You rewrite refused copy of {CAMPAIGN} in {county_name}.\n"
        "Return one replacement per item_id, and nothing else.\n"
        "The replacements must differ from each other.\n"
        f"{in_use}"
        f'The county can be named as "{short_county_name(county_name)}".\n\n'
        + "\n".join(blocks)
        + f"\n\nRules:\n{_wording_rules(insurance)}"
    )
