"""Write the copy of the reference counties and report what a person has to check.

    python scripts/review_copy.py                      # offline stand-in copy
    python scripts/review_copy.py --live --output FILE # real models, billed, ANTHROPIC_API_KEY

The report is for reviewing the wording rules (spec 004, SC-004 and SC-005). Both modes read the
recent storm reports from the public service.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from county_campaign_builder.copy_checks import repeated_headlines
from county_campaign_builder.copy_client import AnthropicCopyClient, FakeCopyClient
from county_campaign_builder.copy_graph import (
    CopyDependencies,
    create_copy_dependencies,
    write_county_copy,
)
from county_campaign_builder.county_data import (
    COOK_FIPS,
    DALLAS_FIPS,
    PINELLAS_FIPS,
    load_county_table,
)
from county_campaign_builder.models import AdSet, CountyPackage, CountySignals
from county_campaign_builder.recent import StormReportClient
from county_campaign_builder.settings import Settings
from county_campaign_builder.signals import standouts

REFERENCE_COUNTIES = (DALLAS_FIPS, PINELLAS_FIPS, COOK_FIPS)


def write_packages(
    counties: Sequence[str], deps: CopyDependencies, storm_reports: StormReportClient
) -> list[CountyPackage]:
    """One package per county, written without the advertiser's account gate."""
    table = load_county_table(PROJECT_ROOT / "data" / "counties.parquet")
    packages: list[CountyPackage] = []
    for fips in counties:
        county = table[fips]
        signals = CountySignals(
            county_fips=county.fips,
            county_name=county.county_name,
            owner_occupied=county.owner_occupied,
            standouts=standouts(county, table),
            recent=storm_reports.activity(county),
        )
        packages.append(write_county_copy(signals, deps))
        print(f"written: {county.county_name}")
    return packages


def _ad_lines(ads: AdSet) -> list[str]:
    assets = [*ads.headlines, *([ads.description] if ads.description else [])]
    return [
        f"- [{asset.status}] ({len(asset.text)}) {asset.text}"
        + (f" — {asset.rejection_reason}" if asset.rejection_reason else "")
        for asset in assets
    ]


def _county_lines(package: CountyPackage) -> list[str]:
    lines = [f"## {package.county_name}", ""]
    for angle in package.angles:
        lines += [
            f"### {angle.brief.angle}",
            angle.brief.fact,
            angle.brief.recent_note,
            "",
            *_ad_lines(angle.ads),
            "",
        ]
    lines += ["### control", "", *_ad_lines(package.control), "", "### landing and questions", ""]
    if package.landing_headline is not None:
        landing = package.landing_headline
        lines.append(f"- [{landing.status}] {landing.text}")
    lines += [f"- [{q.status}] {q.question}" for q in package.questions]
    lines += ["", "### needs a person", ""]
    lines += [
        f"- {note.rule_id} · {note.item}: {note.reason}" for note in package.needs_human_review
    ] or ["- nothing listed"]
    return [*lines, ""]


def build_report(packages: Sequence[CountyPackage]) -> str:
    source = ", ".join(sorted({package.source for package in packages}))
    lines = [f"# Copy review ({source})", ""]
    for package in packages:
        lines += _county_lines(package)
    lines += ["## Angle headlines repeated across counties", ""]
    lines += [f"- {note.item}: {note.reason}" for note in repeated_headlines(packages)] or [
        "- none"
    ]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None, storm_reports: StormReportClient | None = None) -> int:
    parser = argparse.ArgumentParser(description="Review the copy of the reference counties.")
    parser.add_argument("--live", action="store_true", help="call the real models (billed)")
    parser.add_argument("--output", type=Path, help="write the report to this file")
    parser.add_argument("--counties", nargs="+", default=list(REFERENCE_COUNTIES))
    options = parser.parse_args(argv)
    if options.live and not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY is not set; nothing was written.", file=sys.stderr)
        return 1

    client = AnthropicCopyClient() if options.live else FakeCopyClient()
    deps = create_copy_dependencies(Settings(fake_model=True), client)
    packages = write_packages(options.counties, deps, storm_reports or StormReportClient())
    report = build_report(packages)
    if options.output is None:
        print(report)
        return 0
    options.output.parent.mkdir(parents=True, exist_ok=True)
    options.output.write_text(report, encoding="utf-8")
    print(f"report written to {options.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
