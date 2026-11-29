"""web/examples.json stays in step with the code: numbers, signals and, offline, the copy."""

from __future__ import annotations

import importlib.util
import json
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest

from county_campaign_builder.copy_client import FakeCopyClient
from county_campaign_builder.county_data import (
    COOK_FIPS,
    DALLAS_FIPS,
    PINELLAS_FIPS,
    load_county_table,
)
from county_campaign_builder.economics import evaluate_county_account
from county_campaign_builder.models import (
    AccountComparison,
    AccountRequest,
    CopySource,
    CountyPackage,
    CountySignals,
)
from county_campaign_builder.recent import StormReportClient
from county_campaign_builder.signals import standouts

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLES_PATH = REPO_ROOT / "web" / "examples.json"
TABLE = load_county_table(REPO_ROOT / "data" / "counties.parquet")
COUNTIES = [DALLAS_FIPS, PINELLAS_FIPS, COOK_FIPS]


def _builder() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "build_examples_script", REPO_ROOT / "scripts" / "build_examples.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _saved() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(EXAMPLES_PATH.read_text(encoding="utf-8"))
    return data


class _StandInForRealClient(FakeCopyClient):
    """Offline copy that calls itself live, as the real client does."""

    source: CopySource = "live"


def _reports(status: int) -> StormReportClient:
    header = "VALID,MAG,TYPETEXT,UGC\n"
    transport = httpx.MockTransport(lambda _request: httpx.Response(status, text=header))
    return StormReportClient(httpx.Client(transport=transport))


def test_saved_file_has_the_expected_shape() -> None:
    data = _saved()

    assert set(data) == {
        "version",
        "source",
        "generated_at",
        "request",
        "comparison",
        "signals",
        "packages",
    }
    assert data["version"] == "2.0"
    assert data["source"] in {"simulated", "live"}
    date.fromisoformat(data["generated_at"])


def test_saved_numbers_and_standouts_come_from_the_code() -> None:
    data = _saved()
    request = AccountRequest.model_validate(data["request"])
    comparison = AccountComparison.model_validate(data["comparison"])
    signals = [CountySignals.model_validate(item) for item in data["signals"]]

    assert [c.county_fips for c in request.counties] == COUNTIES
    assert comparison.counties == [
        evaluate_county_account(request, cost, TABLE[cost.county_fips]) for cost in request.counties
    ]
    assert [c.verdict for c in comparison.counties] == ["green", "yellow", "red"]
    for item in signals:
        assert item.standouts == standouts(TABLE[item.county_fips], TABLE)


def test_saved_copy_exists_only_for_counties_that_close() -> None:
    data = _saved()
    packages = [CountyPackage.model_validate(item) for item in data["packages"]]
    signals = {item["county_fips"]: item for item in data["signals"]}

    assert [package.county_fips for package in packages] == [DALLAS_FIPS, PINELLAS_FIPS]
    for package in packages:
        assert package.source == data["source"]
        assert package.signals == CountySignals.model_validate(signals[package.county_fips])


def test_offline_output_is_reproducible() -> None:
    """Saved real-model output cannot be replayed, so only the example numbers are compared."""
    data = _saved()
    regenerated = _builder().build_examples_payload(data["generated_at"])

    if data["source"] == "simulated":
        for item, fresh in zip(data["signals"], regenerated["signals"], strict=True):
            for key in ("window_start", "window_end"):
                fresh["recent"][key] = item["recent"][key]
        for index, package in enumerate(regenerated["packages"]):
            package["signals"] = data["packages"][index]["signals"]
        assert data == regenerated
    else:
        assert data["request"] == regenerated["request"]


def _main(arguments: Sequence[str], reports: StormReportClient | None = None) -> int:
    return int(_builder().main(arguments, reports))


def test_offline_run_writes_simulated_examples(tmp_path: Path) -> None:
    output = tmp_path / "examples.json"

    assert _main(["--output", str(output)]) == 0

    written = json.loads(output.read_text(encoding="utf-8"))
    assert written["source"] == "simulated"
    assert not any(item["recent"]["available"] for item in written["signals"])


@pytest.mark.parametrize("status", [200, 503])
def test_live_examples_need_the_recent_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    module = _builder()
    output = tmp_path / "examples.json"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-used")
    monkeypatch.setattr(module, "AnthropicCopyClient", _StandInForRealClient)
    arguments = ["--live", "--output", str(output)]

    if status == 200:
        assert module.main(arguments, _reports(status)) == 0
        assert json.loads(output.read_text(encoding="utf-8"))["source"] == "live"
    else:
        with pytest.raises(RuntimeError, match="recent storm reports unavailable"):
            module.main(arguments, _reports(status))
        assert not output.exists()


def test_live_flag_without_api_key_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "examples.json"
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    assert _main(["--live", "--output", str(output)]) == 1
    assert not output.exists()


def test_failed_copy_never_reaches_the_examples_file() -> None:
    module = _builder()
    failing = module.offline_dependencies(FakeCopyClient(simulate_error=True))

    with pytest.raises(RuntimeError, match="examples not written"):
        module.build_examples_payload(deps=failing)
