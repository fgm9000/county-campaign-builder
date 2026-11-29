"""HTTP API: county routes, access control, rate limiting, and JSON logs."""

import hmac
import json
import logging
import time
from collections.abc import Mapping
from typing import Annotated, NoReturn

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse

from county_campaign_builder.copy_graph import (
    CopyDependencies,
    create_copy_dependencies,
    write_county_copy,
)
from county_campaign_builder.county_data import CountyRecord, load_county_table
from county_campaign_builder.economics import evaluate_county_account
from county_campaign_builder.limits import StrictRateLimiter, client_ip
from county_campaign_builder.models import (
    AccountComparison,
    AccountRequest,
    CountyAccount,
    CountyPackage,
    CountySignals,
)
from county_campaign_builder.recent import StormReportClient
from county_campaign_builder.settings import Settings
from county_campaign_builder.signals import standouts

LOGGER_NAME = "county_campaign_builder"
ACCESS_CODE_HEADER = "X-Access-Code"
HTTP_UNAUTHORIZED = 401
HTTP_UNPROCESSABLE = 422
HTTP_TOO_MANY_REQUESTS = 429
HTTP_BAD_GATEWAY = 502
COPY_ERROR_MESSAGE = "copy_failed"
# Failed access codes use a dedicated per-IP limiter so brute-force guesses cannot consume the
# global daily quota of legitimate live traffic.
MAX_FAILED_CODES_PER_MINUTE = 5
FAILED_CODES_DAILY_CAP = 1_000_000
# The comparison calls no model, so it needs no access code; the limit only protects the server.
MAX_COMPARISONS_PER_MINUTE = 30
COMPARISONS_DAILY_CAP = 5_000

logger = logging.getLogger(LOGGER_NAME)


def log_event(
    event: str,
    status_code: int,
    mode: str,
    started: float | None = None,
    county_fips: str | None = None,
    review_items: int | None = None,
) -> None:
    """Emit one single-line structured JSON log record without PII or raw secrets."""
    payload: dict[str, object] = {
        "event": event,
        "status_code": status_code,
        "mode": mode,
    }
    if started is not None:
        payload["latency_ms"] = round((time.monotonic() - started) * 1000)
    if county_fips is not None:
        payload["county_fips"] = county_fips
    if review_items is not None:
        payload["human_review_items"] = review_items
    logger.info(json.dumps(payload))


def _does_not_close(needed_cvr: float, covered_cpc: float) -> str:
    return (
        "county_does_not_close: with these numbers the landing page would need at "
        f"least {needed_cvr:.1%} conversion; the best case covers clicks up to "
        f"${covered_cpc:.2f}."
    )


class RequestGuard:
    """Route protections: live access code, per-IP rate limits, county and account checks."""

    def __init__(
        self,
        settings: Settings,
        limiter: StrictRateLimiter,
        failure_limiter: StrictRateLimiter,
        compare_limiter: StrictRateLimiter,
    ) -> None:
        self._compare_limiter = compare_limiter
        self.mode = "fake" if settings.fake_model else "live"
        self._is_live = not settings.fake_model
        code = settings.live_access_code
        self._expected_code = code.get_secret_value().encode("utf-8") if code else None
        self._limiter = limiter
        self._failure_limiter = failure_limiter

    def authorize(
        self,
        request: Request,
        x_access_code: Annotated[str | None, Header()] = None,
    ) -> None:
        """FastAPI dependency: enforce live access code and per-IP/daily rate limits."""
        peer = request.client.host if request.client else None
        key = client_ip(request.headers.get("x-forwarded-for"), peer)
        if self._is_live and not self._code_is_valid(x_access_code):
            self._reject_bad_code(key)
        decision = self._limiter.check(key)
        if not decision.is_allowed:
            self._raise_rate_limited(decision.retry_after_seconds)

    def authorize_comparison(self, request: Request) -> None:
        """FastAPI dependency for the model-free comparison: per-IP rate limit only."""
        peer = request.client.host if request.client else None
        key = client_ip(request.headers.get("x-forwarded-for"), peer)
        decision = self._compare_limiter.check(key)
        if not decision.is_allowed:
            self._raise_rate_limited(decision.retry_after_seconds)

    def check_account(self, account: CountyAccount) -> None:
        """Refuse generation for a county that does not close even in the best case."""
        if not account.blocked:
            return
        log_event("county_refused", HTTP_UNPROCESSABLE, self.mode, county_fips=account.county_fips)
        raise HTTPException(
            status_code=HTTP_UNPROCESSABLE,
            detail=_does_not_close(account.break_even_cvr.min, account.best_max_cpc_usd),
        )

    def check_counties(
        self,
        fips_list: list[str],
        county_table: Mapping[str, CountyRecord],
    ) -> None:
        """Reject any FIPS code that is not in the county table."""
        for fips in fips_list:
            if fips not in county_table:
                log_event("fips_rejected", HTTP_UNPROCESSABLE, self.mode, county_fips=fips)
                raise HTTPException(
                    status_code=HTTP_UNPROCESSABLE,
                    detail=f"FIPS code '{fips}' not found in county table.",
                )

    def _reject_bad_code(self, key: str) -> NoReturn:
        decision = self._failure_limiter.check(key)
        if not decision.is_allowed:
            self._raise_rate_limited(decision.retry_after_seconds)
        log_event("access_denied", HTTP_UNAUTHORIZED, self.mode)
        raise HTTPException(
            status_code=HTTP_UNAUTHORIZED,
            detail="invalid or missing access code",
        )

    def _raise_rate_limited(self, retry_after_seconds: int) -> NoReturn:
        log_event("rate_limited", HTTP_TOO_MANY_REQUESTS, self.mode)
        raise HTTPException(
            status_code=HTTP_TOO_MANY_REQUESTS,
            detail="rate limit exceeded",
            headers={"Retry-After": str(retry_after_seconds)},
        )

    def _code_is_valid(self, provided: str | None) -> bool:
        if provided is None or self._expected_code is None:
            return False
        return hmac.compare_digest(provided.encode("utf-8"), self._expected_code)


def _county_signals(
    county: CountyRecord,
    county_table: Mapping[str, CountyRecord],
    storm_reports: StormReportClient,
) -> CountySignals:
    return CountySignals(
        county_fips=county.fips,
        county_name=county.county_name,
        owner_occupied=county.owner_occupied,
        standouts=standouts(county, county_table),
        recent=storm_reports.activity(county),
    )


def _register_account_routes(
    app: FastAPI,
    county_table: Mapping[str, CountyRecord],
    guard: RequestGuard,
    storm_reports: StormReportClient,
) -> None:
    @app.get("/v1/counties/{county_fips}/signals")
    def county_signals(
        county_fips: str,
        _: Annotated[None, Depends(guard.authorize_comparison)],
    ) -> CountySignals:
        guard.check_counties([county_fips], county_table)
        return _county_signals(county_table[county_fips], county_table, storm_reports)

    @app.post("/v1/counties/compare")
    def compare_accounts(
        body: AccountRequest,
        _: Annotated[None, Depends(guard.authorize_comparison)],
    ) -> AccountComparison:
        guard.check_counties([c.county_fips for c in body.counties], county_table)
        return AccountComparison(
            acceptance_rate=body.acceptance_rate or 1.0,
            acceptance_assumed=body.acceptance_rate is None,
            counties=[
                evaluate_county_account(body, cost, county_table[cost.county_fips])
                for cost in body.counties
            ],
        )


def _register_copy_route(
    app: FastAPI,
    county_table: Mapping[str, CountyRecord],
    copy_deps: CopyDependencies,
    guard: RequestGuard,
    storm_reports: StormReportClient,
) -> None:
    @app.post("/v1/counties/ads", response_model=None)
    def write_ads(
        body: AccountRequest,
        _: Annotated[None, Depends(guard.authorize)],
    ) -> CountyPackage | JSONResponse:
        if len(body.counties) != 1:
            raise HTTPException(
                status_code=HTTP_UNPROCESSABLE, detail="send exactly one county per request"
            )
        cost = body.counties[0]
        guard.check_counties([cost.county_fips], county_table)
        county = county_table[cost.county_fips]
        guard.check_account(evaluate_county_account(body, cost, county))
        signals = _county_signals(county, county_table, storm_reports)
        started = time.monotonic()
        try:
            package = write_county_copy(signals, copy_deps)
        except Exception:
            log_event("copy_failed", HTTP_BAD_GATEWAY, guard.mode, started, county.fips)
            return JSONResponse({"detail": COPY_ERROR_MESSAGE}, status_code=HTTP_BAD_GATEWAY)
        log_event("copy_ok", 200, guard.mode, started, county.fips, len(package.needs_human_review))
        return package


def _register_basic_routes(app: FastAPI) -> None:
    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse("/docs")

    @app.get("/health")
    @app.get("/healthz", include_in_schema=False)
    def health() -> dict[str, str]:
        return {"status": "ok"}


def create_app(
    settings: Settings | None = None,
    rate_limiter: StrictRateLimiter | None = None,
    failure_limiter: StrictRateLimiter | None = None,
    compare_limiter: StrictRateLimiter | None = None,
    storm_reports: StormReportClient | None = None,
    copy_deps: CopyDependencies | None = None,
    county_table: Mapping[str, CountyRecord] | None = None,
) -> FastAPI:
    """Application factory; configures CORS, access control, rate limits, and county routes."""
    resolved_settings = settings if settings is not None else Settings()
    table = county_table
    if table is None:
        table = load_county_table(resolved_settings.project_root / "data" / "counties.parquet")
    limiter = rate_limiter or StrictRateLimiter(
        per_minute=resolved_settings.rate_limit_per_minute,
        daily_quota=resolved_settings.daily_quota,
    )
    failures = failure_limiter or StrictRateLimiter(
        per_minute=MAX_FAILED_CODES_PER_MINUTE,
        daily_quota=FAILED_CODES_DAILY_CAP,
    )
    comparisons = compare_limiter or StrictRateLimiter(
        per_minute=MAX_COMPARISONS_PER_MINUTE,
        daily_quota=COMPARISONS_DAILY_CAP,
    )
    guard = RequestGuard(resolved_settings, limiter, failures, comparisons)
    app = FastAPI(title="county-campaign-builder")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", ACCESS_CODE_HEADER],
        expose_headers=["Retry-After"],
    )
    _register_basic_routes(app)
    reports = storm_reports or StormReportClient()
    _register_account_routes(app, table, guard, reports)
    writer = copy_deps or create_copy_dependencies(resolved_settings)
    _register_copy_route(app, table, writer, guard, reports)
    return app


def configure_logging() -> None:
    """Send single-line JSON log records to stderr without duplicating handlers."""
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)


def create_app_from_env() -> FastAPI:
    """Entry point for ``uvicorn --factory``: read settings from the environment."""
    configure_logging()
    return create_app()
