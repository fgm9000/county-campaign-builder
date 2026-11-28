"""Drift tests ensuring web/examples.json stays synced with the offline pipeline."""

from __future__ import annotations

import importlib.util
import json
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import pytest

from county_campaign_builder.county_data import CountyRecord
from county_campaign_builder.domain import NUMERIC_ABS_TOLERANCE
from county_campaign_builder.economics import calculate_unit_economics
from county_campaign_builder.graph import create_default_dependencies
from county_campaign_builder.llm import COOK_FIPS, DALLAS_FIPS, PINELLAS_FIPS, FakeModelClient
from county_campaign_builder.models import CampaignComparison, CampaignInput, CountyCampaign
from county_campaign_builder.settings import Settings

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLES_PATH = REPO_ROOT / "web" / "examples.json"
BUILD_EXAMPLES_PATH = REPO_ROOT / "scripts" / "build_examples.py"
APP_JS_PATH = REPO_ROOT / "web" / "app.js"


def _load_examples_json() -> dict[str, Any]:
    raw_text = EXAMPLES_PATH.read_text(encoding="utf-8")
    parsed: object = json.loads(raw_text)
    assert isinstance(parsed, dict)
    return parsed


def _load_build_examples_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("build_examples_script", BUILD_EXAMPLES_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_build_examples_payload() -> Callable[[str | None], dict[str, Any]]:
    fn: object = _load_build_examples_module().build_examples_payload
    assert callable(fn)
    return cast("Callable[[str | None], dict[str, Any]]", fn)


def test_examples_json_exists_and_is_valid_json() -> None:
    assert EXAMPLES_PATH.is_file(), f"Missing generated examples fixture: {EXAMPLES_PATH}"
    data = _load_examples_json()

    assert data.get("version") == "1.0"
    generated_at = data.get("generated_at")
    assert isinstance(generated_at, str)
    date.fromisoformat(generated_at)

    assert data.get("source") in {"simulated", "live"}

    assert set(data.keys()) == {
        "version",
        "source",
        "generated_at",
        "canonical_inputs",
        "comparison",
        "campaigns",
    }
    CampaignComparison.model_validate(data["comparison"])


def test_examples_contains_canonical_counties_and_verdicts() -> None:
    data = _load_examples_json()
    canonical_inputs = data["canonical_inputs"]
    assert isinstance(canonical_inputs, dict)
    assert list(canonical_inputs.keys()) == [DALLAS_FIPS, PINELLAS_FIPS, COOK_FIPS]

    campaigns_raw = data["campaigns"]
    assert isinstance(campaigns_raw, list)
    campaigns = [CountyCampaign.model_validate(item) for item in campaigns_raw]
    assert [c.county_fips for c in campaigns] == [DALLAS_FIPS, PINELLAS_FIPS, COOK_FIPS]

    verdicts = {c.county_fips: c.unit_economics.verdict for c in campaigns}
    assert verdicts == {
        DALLAS_FIPS: "green",
        PINELLAS_FIPS: "yellow",
        COOK_FIPS: "red",
    }

    comparison = CampaignComparison.model_validate(data["comparison"])
    # Real models may pick either county that closes; code never lets a red one through.
    assert comparison.recommended_county_fips in {DALLAS_FIPS, PINELLAS_FIPS}


def test_offline_dallas_has_numeric_correction_trap() -> None:
    payload = _load_build_examples_payload()(None)
    dallas = CountyCampaign.model_validate(payload["campaigns"][0])

    assert payload["source"] == "simulated"
    assert dallas.status == "success"
    median_corrections = [
        corr for corr in dallas.corrections if corr.field == "median_home_value_usd"
    ]
    assert len(median_corrections) == 1
    assert median_corrections[0].llm_value == 350000
    assert median_corrections[0].source_value == 303000

    median_facts = [fact for fact in dallas.facts if fact.field == "median_home_value_usd"]
    assert len(median_facts) == 1
    assert median_facts[0].status == "corrected"
    assert median_facts[0].value == 303000


def test_examples_economics_and_facts_match_code_and_county_table() -> None:
    data = _load_examples_json()
    table = create_default_dependencies(Settings(fake_model=True)).county_table
    for raw in data["campaigns"]:
        campaign = CountyCampaign.model_validate(raw)
        inputs = CampaignInput.model_validate(data["canonical_inputs"][campaign.county_fips])
        assert campaign.unit_economics == calculate_unit_economics(
            inputs.bid_per_lead_usd, inputs.cpc_usd, inputs.landing_cvr
        )
        county = table[campaign.county_fips]
        for fact in campaign.facts:
            if fact.status != "unverified":
                official = getattr(county, fact.field)
                assert fact.value == pytest.approx(official, abs=NUMERIC_ABS_TOLERANCE)


def test_examples_json_matches_regenerated_payload_with_zero_drift() -> None:
    """Offline output must be reproducible; saved real-model output cannot be replayed."""
    disk_raw = EXAMPLES_PATH.read_text(encoding="utf-8")
    disk_data: object = json.loads(disk_raw)
    assert isinstance(disk_data, dict)
    assert disk_raw == json.dumps(disk_data, indent=2) + "\n"

    disk_generated_at = disk_data.get("generated_at")
    assert isinstance(disk_generated_at, str)

    regenerated = _load_build_examples_payload()(disk_generated_at)
    if disk_data["source"] == "simulated":
        assert disk_data == regenerated
    else:
        assert disk_data["canonical_inputs"] == regenerated["canonical_inputs"]


def test_live_flag_records_the_real_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    module = _load_build_examples_module()
    output = tmp_path / "examples.json"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-used")
    monkeypatch.setattr(module, "AnthropicModelClient", _StandInForRealClient)

    assert module.main(["--live", "--output", str(output)]) == 0

    assert json.loads(output.read_text(encoding="utf-8"))["source"] == "live"


def test_live_flag_without_api_key_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "examples.json"
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    assert _load_build_examples_module().main(["--live", "--output", str(output)]) == 1

    assert not output.exists()


def test_failed_county_never_reaches_the_examples_file() -> None:
    module = _load_build_examples_module()
    failing = replace(module.offline_dependencies(), county_table={})

    with pytest.raises(RuntimeError, match="examples not written"):
        module.build_examples_payload(deps=failing)


def test_metric_insights_use_county_table_field_names() -> None:
    source = APP_JS_PATH.read_text(encoding="utf-8")
    block = source.split("const METRIC_INSIGHTS = {", 1)[1].split("\n};", 1)[0]
    keys = set(re.findall(r"^  (\w+): \{", block, flags=re.MULTILINE))

    assert keys and keys <= set(CountyRecord.model_fields)


class _StandInForRealClient:
    """Behaves like the offline model without being an instance of it."""

    def __init__(self) -> None:
        self._inner = FakeModelClient()

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)
