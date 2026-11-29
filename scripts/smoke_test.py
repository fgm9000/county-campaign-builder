"""Post-deploy smoke test CLI for county-campaign-builder Cloud Run and local instances.

Checks the model-free routes, the access code, the refusal of a county that does not close and one
real copy request (billed in live mode).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from typing import Final, Protocol

import httpx

DEFAULT_TIMEOUT_SECONDS: Final[float] = 90.0
ACCESS_CODE_HEADER: Final[str] = "X-Access-Code"
COMPARE_PATH: Final[str] = "/v1/counties/compare"
ADS_PATH: Final[str] = "/v1/counties/ads"
# Dallas closes with these numbers; Cook does not close even in the best case.
VIABLE_COUNTY: Final[dict[str, object]] = {
    "county_fips": "48113",
    "cpc_usd": {"min": 2.0, "max": 4.0},
}
BLOCKED_COUNTY: Final[dict[str, object]] = {
    "county_fips": "17031",
    "cpc_usd": {"min": 11.0, "max": 15.0},
}


class SmokeTestError(RuntimeError):
    """Raised when a smoke test check fails."""


class HttpClient(Protocol):
    """Minimal structural interface shared by ``httpx.Client`` and ``TestClient``."""

    def get(self, url: str) -> httpx.Response:
        """Send an HTTP GET request."""

    def post(
        self,
        url: str,
        *,
        json: dict[str, object] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        """Send an HTTP POST request."""


def account_request(*counties: dict[str, object]) -> dict[str, object]:
    """The example advertiser numbers applied to the given counties."""
    return {"lead_value_usd": 125.0, "conversion_rate": 0.06, "counties": list(counties)}


def _expect(response: httpx.Response, status: int, context: str) -> dict[str, object]:
    """Require a status code and a JSON object body."""
    if response.status_code != status:
        raise SmokeTestError(f"{context} returned {response.status_code}, expected {status}")
    try:
        decoded = response.json()
    except ValueError as exc:
        raise SmokeTestError(f"{context}: response body is not valid JSON: {exc}") from exc
    if not isinstance(decoded, dict):
        raise SmokeTestError(f"{context}: expected JSON object, got {type(decoded).__name__}")
    return {str(key): value for key, value in decoded.items()}


def check_health(client: HttpClient) -> str:
    body = _expect(client.get("/health"), 200, "/health")
    if body.get("status") != "ok":
        raise SmokeTestError(f"/health returned status={body.get('status')!r}, expected 'ok'")
    return "[ok] /health -> 200"


def check_compare(client: HttpClient) -> str:
    request = account_request(VIABLE_COUNTY, BLOCKED_COUNTY)
    body = _expect(client.post(COMPARE_PATH, json=request), 200, COMPARE_PATH)
    counties = body.get("counties")
    blocked = (
        [item.get("blocked") for item in counties if isinstance(item, dict)]
        if isinstance(counties, list)
        else []
    )
    if blocked != [False, True]:
        raise SmokeTestError(f"{COMPARE_PATH}: expected only the second county to be blocked")
    return f"[ok] {COMPARE_PATH} -> 200 (blocked county detected)"


def check_signals(client: HttpClient) -> str:
    path = f"/v1/counties/{VIABLE_COUNTY['county_fips']}/signals"
    body = _expect(client.get(path), 200, path)
    recent = body.get("recent")
    if not isinstance(body.get("standouts"), list) or not isinstance(recent, dict):
        raise SmokeTestError(f"{path}: missing standouts or recent activity")
    # The report service is external: report it, do not fail the deploy over it.
    return f"[ok] {path} -> 200 (recent reports available: {recent.get('available')})"


def check_unauthenticated_rejected(client: HttpClient) -> str:
    response = client.post(ADS_PATH, json=account_request(VIABLE_COUNTY))
    _expect(response, 401, f"{ADS_PATH} without access code")
    return f"[ok] {ADS_PATH} (unauthenticated) -> 401"


def check_blocked_refused(client: HttpClient, headers: dict[str, str]) -> str:
    response = client.post(ADS_PATH, json=account_request(BLOCKED_COUNTY), headers=headers)
    body = _expect(response, 422, f"{ADS_PATH} for a blocked county")
    if not str(body.get("detail", "")).startswith("county_does_not_close"):
        raise SmokeTestError(f"{ADS_PATH}: blocked county refused for another reason")
    return f"[ok] {ADS_PATH} (blocked county) -> 422"


def check_copy(client: HttpClient, headers: dict[str, str], live_mode: bool) -> str:
    response = client.post(ADS_PATH, json=account_request(VIABLE_COUNTY), headers=headers)
    body = _expect(response, 200, ADS_PATH)
    if body.get("county_fips") != VIABLE_COUNTY["county_fips"]:
        raise SmokeTestError(f"{ADS_PATH}: unexpected county {body.get('county_fips')!r}")
    if not isinstance(body.get("angles"), list) or not isinstance(body.get("control"), dict):
        raise SmokeTestError(f"{ADS_PATH}: missing angles or control")
    expected = "live" if live_mode else "simulated"
    if body.get("source") != expected:
        raise SmokeTestError(f"{ADS_PATH}: source={body.get('source')!r}, expected {expected!r}")
    return f"[ok] {ADS_PATH} -> 200 (source={expected})"


def _run_checks(client: HttpClient, code: str | None, live_mode: bool) -> list[str]:
    headers = {ACCESS_CODE_HEADER: code} if code else {}
    summary = [check_health(client), check_compare(client), check_signals(client)]
    if live_mode:
        summary.append(check_unauthenticated_rejected(client))
    summary.append(check_blocked_refused(client, headers))
    summary.append(check_copy(client, headers, live_mode))
    return summary


def run_smoke_tests(
    url: str,
    code: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    *,
    live_mode: bool = True,
    client: HttpClient | None = None,
) -> list[str]:
    """Execute the full smoke test sequence and return human-readable status lines."""
    if timeout <= 0:
        raise SmokeTestError(f"timeout must be positive, got {timeout}")
    if live_mode and not code:
        raise SmokeTestError("--code is required when live mode is enabled")
    try:
        if client is not None:
            return _run_checks(client, code, live_mode)
        if not url.startswith(("http://", "https://")):
            raise SmokeTestError(f"--url must start with http:// or https://, got {url!r}")
        with httpx.Client(base_url=url.rstrip("/"), timeout=timeout) as managed:
            return _run_checks(managed, code, live_mode)
    except httpx.HTTPError as exc:
        raise SmokeTestError(f"HTTP request failed: {exc}") from exc


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the smoke test runner."""
    parser = argparse.ArgumentParser(
        description="Run post-deploy smoke checks against a county-campaign-builder instance."
    )
    parser.add_argument("--url", required=True, help="Base URL of the target service.")
    parser.add_argument("--code", default=None, help="Access code for the copy route.")
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=f"HTTP request timeout in seconds (default: {DEFAULT_TIMEOUT_SECONDS}).",
    )
    parser.add_argument(
        "--fake-mode",
        action="store_true",
        help="For servers running with FAKE_MODEL=1: no 401 check, simulated copy expected.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point; returns 0 when all smoke checks pass and 1 on any failure."""
    args = parse_args(argv)
    try:
        summary = run_smoke_tests(
            url=args.url,
            code=args.code,
            timeout=args.timeout,
            live_mode=not args.fake_mode,
        )
    except SmokeTestError as exc:
        print(f"[fail] {exc}", file=sys.stderr)
        return 1
    for line in summary:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
