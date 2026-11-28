"""Weather angles: curated guidance from config and the county facts written by code."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from county_campaign_builder.models import (
    AngleBrief,
    Contract,
    CountySignals,
    LocalizedText,
    RecentActivity,
    RecentEventKind,
    Standout,
    StormEventKind,
)

DEFAULT_ANGLES_PATH = Path(__file__).resolve().parents[2] / "config" / "angles.json"
EVENT_PHRASES: dict[StormEventKind, str] = {
    "hail": "hail of 1 inch or larger",
    "wind": "severe thunderstorm wind",
    "tornado": "a tornado",
    "tropical": "a tropical storm or hurricane",
}
# Recent report kinds that count for each historical angle.
RECENT_KINDS: dict[StormEventKind, tuple[RecentEventKind, ...]] = {
    "hail": ("hail",),
    "wind": ("wind", "wind_damage"),
    "tornado": ("tornado",),
    "tropical": ("tropical",),
}
COUNTY_SUFFIXES = (" County", " Parish", " Borough", " Census Area", " Municipio")


class AngleText(Contract):
    """Curated guidance for one weather angle."""

    label: LocalizedText
    topic: str
    hypothesis: LocalizedText
    caveat: LocalizedText
    do_not_claim: list[LocalizedText]


class AnglesConfig(Contract):
    """Validated content of ``config/angles.json``."""

    version: str
    vertical: str
    caveats: list[LocalizedText]
    angles: dict[StormEventKind, AngleText]
    test_plan: LocalizedText


def load_angles_config(path: Path | None = None) -> AnglesConfig:
    config_path = path if path is not None else DEFAULT_ANGLES_PATH
    return AnglesConfig.model_validate(json.loads(config_path.read_text(encoding="utf-8")))


def short_county_name(county_name: str) -> str:
    """``Dallas County, Texas`` -> ``Dallas``: the form that fits in a headline."""
    name = county_name.split(",", maxsplit=1)[0].strip()
    for suffix in COUNTY_SUFFIXES:
        name = name.removesuffix(suffix)
    return name


def fact_sentence(county_name: str, standout: Standout) -> str:
    """The historical fact behind an angle, written in code from the official record."""
    return (
        f"{county_name}, {standout.period}: {standout.days} days with "
        f"{EVENT_PHRASES[standout.event]}, more than {standout.share_below}% of the "
        f"{standout.peer_counties} {standout.peer_group}. Source: {standout.source}."
    )


def recent_note(angle: StormEventKind, recent: RecentActivity) -> tuple[str, bool]:
    """What the recent layer says about this angle, and whether ads may speak of a recent storm."""
    if not recent.available:
        return "Recent reports are unavailable.", False
    events = [e for e in recent.events if e.event in RECENT_KINDS[angle] and e.days_in_last_90]
    if not events:
        return "No preliminary report of this kind in the last 90 days.", False
    last: date = max(e.last_date for e in events)
    return f"Preliminary report of this kind in the last 90 days, latest on {last}.", True


def build_briefs(signals: CountySignals, config: AnglesConfig) -> list[AngleBrief]:
    """One brief per historical standout, in the order the standouts come."""
    briefs: list[AngleBrief] = []
    for standout in signals.standouts:
        text = config.angles[standout.event]
        note, mentions_recent = recent_note(standout.event, signals.recent)
        briefs.append(
            AngleBrief(
                angle=standout.event,
                label=text.label,
                standout=standout,
                fact=fact_sentence(signals.county_name, standout),
                recent_note=note,
                mentions_recent=mentions_recent,
                hypothesis=text.hypothesis,
                caveat=text.caveat,
                do_not_claim=text.do_not_claim,
            )
        )
    return briefs
