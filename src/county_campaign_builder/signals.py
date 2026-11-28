"""What is unusual about a county: storm days compared with counties of similar size."""

from __future__ import annotations

from collections.abc import Mapping

from county_campaign_builder.county_data import CountyRecord
from county_campaign_builder.models import Standout, StormEventKind

# Peer groups by number of households: [low, high).
PEER_BANDS: tuple[tuple[int, int | None, str], ...] = (
    (0, 10_000, "counties under 10,000 households"),
    (10_000, 100_000, "counties with 10,000 to 99,999 households"),
    (100_000, None, "counties with 100,000 households or more"),
)
# A county stands out when it has more days than this share of its peers.
STANDOUT_SHARE = 90.0
MAX_STANDOUTS = 3
HISTORY_SOURCE = "NOAA Storm Events"
DAY_COLUMNS: Mapping[StormEventKind, str] = {
    "hail": "hail_days_1in",
    "wind": "severe_wind_days",
    "tornado": "tornado_days",
    "tropical": "tropical_days",
}


def _band(households: int) -> tuple[int, int | None, str]:
    for low, high, label in PEER_BANDS:
        if households >= low and (high is None or households < high):
            return low, high, label
    raise ValueError("households cannot be negative")


def _peers(county: CountyRecord, table: Mapping[str, CountyRecord]) -> list[CountyRecord]:
    if county.households is None:
        return []
    low, high, _ = _band(county.households)
    return [
        other
        for other in table.values()
        if other.households is not None
        and other.households >= low
        and (high is None or other.households < high)
    ]


def standouts(county: CountyRecord, table: Mapping[str, CountyRecord]) -> list[Standout]:
    """Up to three storm kinds where the county is above 90% of its peers; zero never counts."""
    peers = _peers(county, table)
    if not peers or county.households is None:
        return []
    label = _band(county.households)[2]
    found: list[Standout] = []
    for kind, column in DAY_COLUMNS.items():
        days = int(getattr(county, column))
        below = sum(int(getattr(peer, column)) < days for peer in peers)
        share = 100.0 * below / len(peers)
        if days > 0 and share > STANDOUT_SHARE:
            found.append(
                Standout(
                    event=kind,
                    days=days,
                    share_below=round(share, 1),
                    peer_group=label,
                    peer_counties=len(peers),
                    period=county.years_covered,
                    source=HISTORY_SOURCE,
                )
            )
    found.sort(key=lambda item: item.share_below, reverse=True)
    return found[:MAX_STANDOUTS]
