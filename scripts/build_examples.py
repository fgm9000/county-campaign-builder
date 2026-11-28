"""Generate the static demo fixtures in web/examples.json.

Runs the three canonical demo counties (Dallas, Pinellas, Cook) and serializes the
campaign outputs and cross-county comparison for the static web playground.

By default a scripted stand-in model runs offline (``source: "simulated"``). With
``--live`` the real Anthropic models run (``source: "live"``); the SDK reads
``ANTHROPIC_API_KEY`` from the environment and the run is billed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from county_campaign_builder.graph import (
    CampaignDependencies,
    _summarize_campaign,
    create_default_dependencies,
    run_campaign,
    verify_comparison_recommendation,
)
from county_campaign_builder.llm import (
    COOK_FIPS,
    DALLAS_FIPS,
    PINELLAS_FIPS,
    AnthropicModelClient,
    FakeModelClient,
)
from county_campaign_builder.models import (
    CampaignComparison,
    CampaignInput,
    CountyCampaign,
    NumericRange,
)
from county_campaign_builder.settings import Settings

EXAMPLES_VERSION = "1.0"
SOURCE_SIMULATED = "simulated"
SOURCE_LIVE = "live"
API_KEY_VARIABLE = "ANTHROPIC_API_KEY"
WEB_DIR = REPO_ROOT / "web"
EXAMPLES_PATH = WEB_DIR / "examples.json"

CANONICAL_INPUTS: tuple[CampaignInput, ...] = (
    CampaignInput(
        county_fips=DALLAS_FIPS,
        vertical="motivated_seller",
        bid_per_lead_usd=125.0,
        cpc_usd=NumericRange(min=2.0, max=4.0),
        landing_cvr=NumericRange(min=0.05, max=0.10),
    ),
    CampaignInput(
        county_fips=PINELLAS_FIPS,
        vertical="motivated_seller",
        bid_per_lead_usd=125.0,
        cpc_usd=NumericRange(min=4.5, max=9.0),
        landing_cvr=NumericRange(min=0.06, max=0.10),
    ),
    CampaignInput(
        county_fips=COOK_FIPS,
        vertical="motivated_seller",
        bid_per_lead_usd=125.0,
        cpc_usd=NumericRange(min=11.0, max=15.0),
        landing_cvr=NumericRange(min=0.05, max=0.08),
    ),
)


def offline_dependencies() -> CampaignDependencies:
    """Runtime dependencies backed by the scripted stand-in model."""
    return create_default_dependencies(Settings(fake_model=True))


def build_examples_payload(
    generated_at: str | None = None,
    deps: CampaignDependencies | None = None,
) -> dict[str, Any]:
    """Run the 3 canonical counties and assemble the examples.json payload."""
    deps = deps or offline_dependencies()
    campaigns: list[CountyCampaign] = [run_campaign(item, deps) for item in CANONICAL_INPUTS]
    failed = [c for c in campaigns if c.status != "success"]
    if failed:
        details = "; ".join(f"{c.county_fips}: {c.error_message}" for c in failed)
        raise RuntimeError(f"county pipeline failed, examples not written: {details}")

    summaries = [_summarize_campaign(campaign) for campaign in campaigns]
    comp_output = deps.model.compare_counties(summaries)
    comparison: CampaignComparison = verify_comparison_recommendation(campaigns, comp_output)

    resolved_date = (
        generated_at if generated_at is not None else datetime.now(UTC).date().isoformat()
    )

    return {
        "version": EXAMPLES_VERSION,
        "source": SOURCE_SIMULATED if isinstance(deps.model, FakeModelClient) else SOURCE_LIVE,
        "generated_at": resolved_date,
        "canonical_inputs": {
            item.county_fips: {
                "county_fips": item.county_fips,
                "vertical": item.vertical,
                "bid_per_lead_usd": item.bid_per_lead_usd,
                "cpc_usd": item.cpc_usd.model_dump(mode="json"),
                "landing_cvr": item.landing_cvr.model_dump(mode="json"),
            }
            for item in CANONICAL_INPUTS
        },
        "comparison": comparison.model_dump(mode="json"),
        "campaigns": [campaign.model_dump(mode="json") for campaign in campaigns],
    }


def write_examples(
    output_path: Path = EXAMPLES_PATH,
    deps: CampaignDependencies | None = None,
) -> Path:
    """Serialize the canonical examples payload to ``output_path`` with 2-space indent."""
    payload = build_examples_payload(deps=deps)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return output_path


def main(argv: Sequence[str] | None = None) -> int:
    """Generate ``web/examples.json``; ``--live`` calls the real models."""
    parser = argparse.ArgumentParser(description="Generate the playground examples.")
    parser.add_argument("--live", action="store_true", help="call the real models (billed)")
    parser.add_argument("--output", type=Path, default=EXAMPLES_PATH)
    options = parser.parse_args(argv)

    deps = offline_dependencies()
    if options.live:
        if not os.environ.get(API_KEY_VARIABLE):
            print(f"{API_KEY_VARIABLE} is not set; nothing was written.", file=sys.stderr)
            return 1
        deps = replace(deps, model=AnthropicModelClient())

    written = write_examples(options.output, deps)
    print(f"wrote {written}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
