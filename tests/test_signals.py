"""Standouts: storm days compared with counties of similar size."""

from __future__ import annotations

from pathlib import Path

import pytest

from county_campaign_builder.county_data import CountyRecord, load_county_table
from county_campaign_builder.signals import MAX_STANDOUTS, standouts

REPO_ROOT = Path(__file__).resolve().parents[1]
TABLE = load_county_table(REPO_ROOT / "data" / "counties.parquet")


def _county(fips: str, households: int | None = 200_000, **days: int) -> CountyRecord:
    base = TABLE["48113"].model_dump()
    base.update(
        fips=fips,
        households=households,
        hail_days_1in=0,
        severe_wind_days=0,
        tornado_days=0,
        tropical_days=0,
    )
    base.update(days)
    return CountyRecord.model_validate(base)


def _table(*extra: CountyRecord) -> dict[str, CountyRecord]:
    quiet = [_county(f"{90000 + n}") for n in range(20)]
    return {county.fips: county for county in (*quiet, *extra)}


@pytest.mark.parametrize(
    ("fips", "expected"),
    [
        ("48113", [("hail", 34)]),
        ("12103", [("tropical", 9), ("tornado", 10)]),
        ("17031", [("wind", 64), ("hail", 21), ("tornado", 7)]),
    ],
)
def test_reference_counties_have_their_own_standouts(
    fips: str, expected: list[tuple[str, int]]
) -> None:
    found = standouts(TABLE[fips], TABLE)

    assert [(item.event, item.days) for item in found] == expected
    assert {item.peer_counties for item in found} == {282}
    assert {item.period for item in found} == {"2020-2024"}


def test_standouts_are_ordered_capped_and_ignore_zero() -> None:
    busy = _county("11111", hail_days_1in=1, severe_wind_days=2, tornado_days=3, tropical_days=4)

    found = standouts(busy, _table(busy))

    assert len(found) == MAX_STANDOUTS
    assert standouts(_county("22222"), _table()) == []


def test_county_is_compared_only_with_its_size_group() -> None:
    small = _county("33333", households=500, hail_days_1in=1)
    bigger_with_more_hail = [
        _county(f"{80000 + n}", households=50_000, hail_days_1in=9) for n in range(5)
    ]
    quiet_small = [_county(f"{70000 + n}", households=900) for n in range(20)]
    table = {c.fips: c for c in (small, *bigger_with_more_hail, *quiet_small)}

    found = standouts(small, table)

    assert [(item.event, item.peer_counties) for item in found] == [("hail", 21)]
    assert found[0].peer_group == "counties under 10,000 households"


def test_county_without_household_count_has_no_standouts() -> None:
    unknown = _county("44444", households=None, hail_days_1in=5)

    assert standouts(unknown, _table(unknown)) == []


def test_negative_household_count_is_rejected() -> None:
    broken = _county("55555", households=-1, hail_days_1in=5)

    with pytest.raises(ValueError, match="cannot be negative"):
        standouts(broken, _table(broken))
