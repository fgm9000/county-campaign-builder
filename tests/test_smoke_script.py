"""The smoke test script, run against the app in memory and against broken answers."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from county_campaign_builder.api import create_app
from county_campaign_builder.copy_client import FakeCopyClient
from county_campaign_builder.copy_graph import create_copy_dependencies
from county_campaign_builder.settings import Settings
from tests.support import storm_reports

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "smoke_test.py"
CODE = "smoke-access-code"
URL = "https://smoke.example.run.app"


def _module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("smoke_test_script", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _app_client(settings: Settings) -> TestClient:
    copy_deps = create_copy_dependencies(Settings(fake_model=True), FakeCopyClient())
    return TestClient(
        create_app(settings=settings, storm_reports=storm_reports(), copy_deps=copy_deps)
    )


def test_every_check_passes_against_a_fake_server() -> None:
    client = _app_client(Settings(fake_model=True))

    summary = _module().run_smoke_tests(URL, live_mode=False, client=client)

    assert len(summary) == 5
    assert all(line.startswith("[ok]") for line in summary)
    assert "source=simulated" in summary[-1]


def test_live_mode_also_checks_the_access_code() -> None:
    live = Settings(
        fake_model=False,
        anthropic_api_key=SecretStr("test-api-key"),
        live_access_code=SecretStr(CODE),
    )
    module = _module()

    # The stand-in copy answers "simulated", so a live run must refuse it at the last check.
    with pytest.raises(module.SmokeTestError, match="expected 'live'"):
        module.run_smoke_tests(URL, CODE, client=_app_client(live))


def _answering(*responses: httpx.Response) -> httpx.Client:
    queued = iter(responses)
    transport = httpx.MockTransport(lambda _request: next(queued))
    return httpx.Client(base_url=URL, transport=transport)


HEALTHY = httpx.Response(200, json={"status": "ok"})
COMPARED = httpx.Response(200, json={"counties": [{"blocked": False}, {"blocked": True}]})
SIGNALS = httpx.Response(200, json={"standouts": [], "recent": {"available": False}})
REFUSED = httpx.Response(422, json={"detail": "county_does_not_close: no"})


@pytest.mark.parametrize(
    ("responses", "message"),
    [
        ((httpx.Response(500),), "returned 500"),
        ((httpx.Response(200, text="<html>"),), "not valid JSON"),
        ((httpx.Response(200, json=[]),), "expected JSON object"),
        ((httpx.Response(200, json={"status": "down"}),), "expected 'ok'"),
        ((HEALTHY, httpx.Response(200, json={})), "blocked"),
        ((HEALTHY, COMPARED, httpx.Response(200, json={})), "missing standouts"),
        (
            (HEALTHY, COMPARED, SIGNALS, httpx.Response(422, json={"detail": "other"})),
            "another reason",
        ),
        (
            (HEALTHY, COMPARED, SIGNALS, REFUSED, httpx.Response(200, json={})),
            "unexpected county",
        ),
        (
            (
                HEALTHY,
                COMPARED,
                SIGNALS,
                REFUSED,
                httpx.Response(200, json={"county_fips": "48113"}),
            ),
            "missing angles",
        ),
    ],
)
def test_broken_answers_fail_the_run(responses: tuple[httpx.Response, ...], message: str) -> None:
    module = _module()

    with pytest.raises(module.SmokeTestError, match=message):
        module.run_smoke_tests(URL, live_mode=False, client=_answering(*responses))


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"url": URL, "timeout": 0}, "timeout must be positive"),
        ({"url": URL}, "--code is required"),
        ({"url": "ftp://x", "live_mode": False}, "must start with"),
    ],
)
def test_unusable_arguments(arguments: dict[str, Any], message: str) -> None:
    module = _module()

    with pytest.raises(module.SmokeTestError, match=message):
        module.run_smoke_tests(**arguments)


def test_network_failure_is_reported(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(self: httpx.Client, url: str) -> httpx.Response:
        raise httpx.ConnectError(f"refused {url}")

    monkeypatch.setattr(httpx.Client, "get", refuse)

    assert _module().main(["--url", URL, "--fake-mode"]) == 1
    assert "HTTP request failed" in capsys.readouterr().err


def test_main_prints_each_check(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _module()
    monkeypatch.setattr(module, "run_smoke_tests", lambda **_kwargs: ["[ok] one"])

    assert module.main(["--url", URL, "--code", CODE]) == 0
    assert capsys.readouterr().out == "[ok] one\n"
