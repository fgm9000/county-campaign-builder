"""Generate the saved examples of the static page, in web/examples.json.

The example numbers are applied to the three reference counties. Copy is written only for the
counties that close with those numbers, as the live route does.

By default a scripted stand-in model runs offline, without recent storm reports
(``source: "simulated"``). With ``--live`` the real Anthropic models run and the recent reports are
queried (``source: "live"``); the SDK reads ``ANTHROPIC_API_KEY`` and the run is billed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from county_campaign_builder.copy_client import AnthropicCopyClient, CopyClient, FakeCopyClient
from county_campaign_builder.copy_graph import (
    CopyDependencies,
    create_copy_dependencies,
    write_county_copy,
)
from county_campaign_builder.county_data import (
    COOK_FIPS,
    DALLAS_FIPS,
    PINELLAS_FIPS,
    CountyRecord,
    load_county_table,
)
from county_campaign_builder.economics import evaluate_county_account
from county_campaign_builder.llm import LlmError
from county_campaign_builder.models import (
    AccountComparison,
    AccountRequest,
    CountyCpc,
    CountySignals,
    NumericRange,
    RecentActivity,
)
from county_campaign_builder.recent import (
    RECENT_SOURCE,
    WINDOW_DAYS,
    StormReportClient,
)
from county_campaign_builder.settings import Settings
from county_campaign_builder.signals import standouts

EXAMPLES_VERSION = "2.0"
API_KEY_VARIABLE = "ANTHROPIC_API_KEY"
EXAMPLES_PATH = REPO_ROOT / "web" / "examples.json"

# Illustrative inputs, shown on the page as examples: not Keyword Planner data.
EXAMPLE_REQUEST = AccountRequest(
    lead_value_usd=125.0,
    conversion_rate=0.06,
    conversion_margin=0.2,
    counties=[
        CountyCpc(county_fips=DALLAS_FIPS, cpc_usd=NumericRange(min=2.0, max=4.0)),
        CountyCpc(county_fips=PINELLAS_FIPS, cpc_usd=NumericRange(min=4.5, max=9.0)),
        CountyCpc(county_fips=COOK_FIPS, cpc_usd=NumericRange(min=11.0, max=15.0)),
    ],
)

RecentLookup = Callable[[CountyRecord], RecentActivity]


def offline_dependencies(client: CopyClient | None = None) -> CopyDependencies:
    return create_copy_dependencies(Settings(fake_model=True), client or FakeCopyClient())


def recent_not_queried(_county: CountyRecord) -> RecentActivity:
    """The offline examples do not query the storm report service."""
    today = datetime.now(UTC).date()
    return RecentActivity(
        available=False,
        source=RECENT_SOURCE,
        window_start=today - timedelta(days=WINDOW_DAYS),
        window_end=today,
    )


def _county_signals(
    county: CountyRecord, table: dict[str, CountyRecord], recent: RecentLookup
) -> CountySignals:
    return CountySignals(
        county_fips=county.fips,
        county_name=county.county_name,
        owner_occupied=county.owner_occupied,
        standouts=standouts(county, table),
        recent=recent(county),
    )


def build_examples_payload(
    generated_at: str | None = None,
    deps: CopyDependencies | None = None,
    recent: RecentLookup = recent_not_queried,
) -> dict[str, Any]:
    """Compare the reference counties with the example numbers and write the viable ones."""
    deps = deps or offline_dependencies()
    table = load_county_table(REPO_ROOT / "data" / "counties.parquet")
    accounts = [
        evaluate_county_account(EXAMPLE_REQUEST, cost, table[cost.county_fips])
        for cost in EXAMPLE_REQUEST.counties
    ]
    comparison = AccountComparison(acceptance_rate=1.0, acceptance_assumed=True, counties=accounts)
    signals = [_county_signals(table[a.county_fips], table, recent) for a in accounts]
    if deps.client.source == "live" and not all(item.recent.available for item in signals):
        raise RuntimeError("recent storm reports unavailable, examples not written")
    try:
        packages = [
            write_county_copy(item, deps)
            for item, account in zip(signals, accounts, strict=True)
            if not account.blocked
        ]
    except LlmError as exc:
        raise RuntimeError(f"copy generation failed, examples not written: {exc}") from exc
    return {
        "version": EXAMPLES_VERSION,
        "source": deps.client.source,
        "generated_at": generated_at or datetime.now(UTC).date().isoformat(),
        "request": EXAMPLE_REQUEST.model_dump(mode="json"),
        "comparison": comparison.model_dump(mode="json"),
        "signals": [item.model_dump(mode="json") for item in signals],
        "packages": [item.model_dump(mode="json") for item in packages],
    }


def write_examples(output_path: Path, payload: dict[str, Any]) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    output_path.write_text(text, encoding="utf-8")
    return output_path


def main(argv: Sequence[str] | None = None, storm_reports: StormReportClient | None = None) -> int:
    """Generate ``web/examples.json``; ``--live`` calls the real models."""
    parser = argparse.ArgumentParser(description="Generate the saved examples of the page.")
    parser.add_argument("--live", action="store_true", help="call the real models (billed)")
    parser.add_argument("--output", type=Path, default=EXAMPLES_PATH)
    options = parser.parse_args(argv)

    if options.live and not os.environ.get(API_KEY_VARIABLE):
        print(f"{API_KEY_VARIABLE} is not set; nothing was written.", file=sys.stderr)
        return 1
    if options.live:
        deps = offline_dependencies(AnthropicCopyClient())
        lookup: RecentLookup = (storm_reports or StormReportClient()).activity
        payload = build_examples_payload(deps=deps, recent=lookup)
    else:
        payload = build_examples_payload()

    print(f"wrote {write_examples(options.output, payload)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
