"""The review script: report content, output file and the live guard."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import httpx
import pytest

from county_campaign_builder.recent import StormReportClient

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "review_copy.py"


def _module() -> ModuleType:
    name = "review_copy_script"
    spec = importlib.util.spec_from_file_location(name, SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _offline() -> StormReportClient:
    transport = httpx.MockTransport(lambda _request: httpx.Response(503))
    return StormReportClient(httpx.Client(transport=transport))


def test_report_covers_the_reference_counties(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "phase" / "review.md"

    assert _module().main(["--output", str(output)], _offline()) == 0

    report = output.read_text(encoding="utf-8")
    assert report.startswith("# Copy review (simulated)")
    for county in ("Dallas County", "Pinellas County", "Cook County"):
        assert county in report
    assert "Recent reports are unavailable." in report
    assert "hail damage check your roof" in report
    assert "report written to" in capsys.readouterr().out


def test_report_goes_to_the_screen_without_an_output_file(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _module().main(["--counties", "48113"], _offline()) == 0

    shown = capsys.readouterr().out
    assert "- nothing listed" in shown
    assert "- none" in shown


def test_live_run_without_a_key_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    output = tmp_path / "review.md"

    assert _module().main(["--live", "--output", str(output)]) == 1
    assert not output.exists()
