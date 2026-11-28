"""HTTP API: campaign endpoints (JSON and SSE), access control, rate limiting, and JSON logs."""

import hmac
import json
import logging
import queue
import threading
import time
from collections.abc import Iterator, Mapping
from contextlib import suppress
from dataclasses import replace
from typing import Annotated, NoReturn

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse

from county_campaign_builder.copy_graph import (
    CopyDependencies,
    create_copy_dependencies,
    write_county_copy,
)
from county_campaign_builder.county_data import CountyRecord
from county_campaign_builder.economics import calculate_unit_economics, evaluate_county_account
from county_campaign_builder.graph import (
    CampaignDependencies,
    create_default_dependencies,
    run_campaign,
    run_multi_campaign,
)
from county_campaign_builder.limits import StrictRateLimiter, client_ip
from county_campaign_builder.models import (
    AccountComparison,
    AccountRequest,
    CampaignComparison,
    CampaignInput,
    CountyAccount,
    CountyCampaign,
    CountyPackage,
    CountySignals,
    MultiCountyInput,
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
STREAM_ERROR_MESSAGE = "campaign_failed"
# Failed access codes use a dedicated per-IP limiter so brute-force guesses cannot consume the
# global daily quota of legitimate live traffic.
MAX_FAILED_CODES_PER_MINUTE = 5
FAILED_CODES_DAILY_CAP = 1_000_000
# The comparison calls no model, so it needs no access code; the limit only protects the server.
MAX_COMPARISONS_PER_MINUTE = 30
COMPARISONS_DAILY_CAP = 5_000

CampaignRequest = CampaignInput | MultiCountyInput
CampaignResponse = CountyCampaign | CampaignComparison

logger = logging.getLogger(LOGGER_NAME)


def log_event(
    event: str,
    status_code: int,
    mode: str,
    started: float | None = None,
    request: CampaignRequest | None = None,
    result: CampaignResponse | None = None,
) -> None:
    """Emit one single-line structured JSON log record without PII or raw secrets."""
    payload: dict[str, object] = {
        "event": event,
        "status_code": status_code,
        "mode": mode,
    }
    if started is not None:
        payload["latency_ms"] = round((time.monotonic() - started) * 1000)
    if request is not None:
        county_fips: str | list[str] = (
            request.county_fips
            if isinstance(request, CampaignInput)
            else list(request.county_fips_list)
        )
        payload.update({"county_fips": county_fips, "vertical": request.vertical})
    if isinstance(result, CountyCampaign):
        payload.update(
            {
                "campaign_status": result.status,
                "facts": len(result.facts),
                "corrections": len(result.corrections),
                "human_review_items": len(result.needs_human_review),
                "verdict": result.unit_economics.verdict,
            }
        )
        if result.error_message:
            payload["error_message"] = result.error_message
    elif isinstance(result, CampaignComparison):
        payload["campaigns"] = len(result.campaigns)
    logger.info(json.dumps(payload))


def _does_not_close(needed_cvr: float, covered_cpc: float) -> str:
    return (
        "county_does_not_close: with these numbers the landing page would need at "
        f"least {needed_cvr:.1%} conversion; the best case covers clicks up to "
        f"${covered_cpc:.2f}."
    )


class RequestGuard:
    """Protections for campaign routes: live access code, per-IP rate limit, and FIPS check."""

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

    def check_viable(self, body: CampaignRequest) -> None:
        """Refuse generation when not even the best case covers the lead value."""
        econ = calculate_unit_economics(body.bid_per_lead_usd, body.cpc_usd, body.landing_cvr)
        if econ.verdict != "red":
            return
        log_event("county_refused", HTTP_UNPROCESSABLE, self.mode, request=body)
        needed = body.cpc_usd.min / body.bid_per_lead_usd
        raise HTTPException(
            status_code=HTTP_UNPROCESSABLE,
            detail=_does_not_close(needed, body.bid_per_lead_usd * body.landing_cvr.max),
        )

    def check_account(self, account: CountyAccount) -> None:
        """Refuse generation for a county that does not close even in the best case."""
        if not account.blocked:
            return
        log_event("county_refused", HTTP_UNPROCESSABLE, self.mode)
        raise HTTPException(
            status_code=HTTP_UNPROCESSABLE,
            detail=_does_not_close(account.break_even_cvr.min, account.best_max_cpc_usd),
        )

    def check_fips(
        self,
        body: CampaignRequest,
        county_table: Mapping[str, CountyRecord],
    ) -> None:
        """Validate that every requested FIPS code exists in the authoritative county table."""
        fips_list = [body.county_fips] if isinstance(body, CampaignInput) else body.county_fips_list
        self.check_counties(fips_list, county_table, body)

    def check_counties(
        self,
        fips_list: list[str],
        county_table: Mapping[str, CountyRecord],
        body: CampaignRequest | None = None,
    ) -> None:
        """Reject any FIPS code that is not in the county table."""
        for fips in fips_list:
            if fips not in county_table:
                log_event("fips_rejected", HTTP_UNPROCESSABLE, self.mode, request=body)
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


def _frame(event: str, data: str) -> str:
    return f"event: {event}\ndata: {data}\n\n"


def _progress_frame(fips: str, stage: str) -> str:
    return _frame("progress", json.dumps({"fips": fips, "stage": stage}))


def _execute_campaign(body: CampaignRequest, deps: CampaignDependencies) -> CampaignResponse:
    if isinstance(body, CampaignInput):
        return run_campaign(body, deps)
    return run_multi_campaign(body, deps)


def _has_fatal_pipeline_failure(result: CampaignResponse) -> bool:
    if isinstance(result, CountyCampaign):
        return result.status == "failed"
    return bool(result.campaigns) and all(c.status == "failed" for c in result.campaigns)


def _stream_frames(
    deps: CampaignDependencies,
    body: CampaignRequest,
    mode: str,
) -> Iterator[str]:
    """Run the pipeline on a worker thread and emit each stage as soon as it is reported."""
    started = time.monotonic()
    frames: queue.Queue[str | None] = queue.Queue()
    outcome: list[CampaignResponse] = []

    def _report(fips: str, stage: str) -> None:
        frames.put(_progress_frame(fips, stage))

    def _run() -> None:
        try:
            with suppress(Exception):
                outcome.append(_execute_campaign(body, replace(deps, on_stage=_report)))
        finally:
            frames.put(None)

    threading.Thread(target=_run, daemon=True).start()
    while (frame := frames.get()) is not None:
        yield frame

    result = outcome[0] if outcome else None
    if result is None or _has_fatal_pipeline_failure(result):
        log_event("campaign_failed", 200, mode, started, body, result)
        yield _frame("error", json.dumps({"error": STREAM_ERROR_MESSAGE}))
        return

    log_event("campaign_ok", 200, mode, started, body, result)
    yield _frame("done", result.model_dump_json())


def _county_signals(
    county: CountyRecord, deps: CampaignDependencies, storm_reports: StormReportClient
) -> CountySignals:
    return CountySignals(
        county_fips=county.fips,
        county_name=county.county_name,
        owner_occupied=county.owner_occupied,
        standouts=standouts(county, deps.county_table),
        recent=storm_reports.activity(county),
    )


def _register_account_routes(
    app: FastAPI,
    deps: CampaignDependencies,
    guard: RequestGuard,
    storm_reports: StormReportClient,
) -> None:
    @app.get("/v1/counties/{county_fips}/signals")
    def county_signals(
        county_fips: str,
        _: Annotated[None, Depends(guard.authorize_comparison)],
    ) -> CountySignals:
        guard.check_counties([county_fips], deps.county_table)
        return _county_signals(deps.county_table[county_fips], deps, storm_reports)

    @app.post("/v1/counties/compare")
    def compare_accounts(
        body: AccountRequest,
        _: Annotated[None, Depends(guard.authorize_comparison)],
    ) -> AccountComparison:
        guard.check_counties([c.county_fips for c in body.counties], deps.county_table)
        return AccountComparison(
            acceptance_rate=body.acceptance_rate or 1.0,
            acceptance_assumed=body.acceptance_rate is None,
            counties=[
                evaluate_county_account(body, cost, deps.county_table[cost.county_fips])
                for cost in body.counties
            ],
        )


def _register_copy_route(
    app: FastAPI,
    deps: CampaignDependencies,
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
        guard.check_counties([cost.county_fips], deps.county_table)
        county = deps.county_table[cost.county_fips]
        guard.check_account(evaluate_county_account(body, cost, county))
        signals = _county_signals(county, deps, storm_reports)
        started = time.monotonic()
        try:
            package = write_county_copy(signals, copy_deps)
        except Exception:
            log_event("copy_failed", HTTP_BAD_GATEWAY, guard.mode, started)
            return JSONResponse({"detail": STREAM_ERROR_MESSAGE}, status_code=HTTP_BAD_GATEWAY)
        log_event("copy_ok", 200, guard.mode, started)
        return package


def _register_basic_routes(app: FastAPI) -> None:
    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse("/docs")

    @app.get("/health")
    @app.get("/healthz", include_in_schema=False)
    def health() -> dict[str, str]:
        return {"status": "ok"}


def _register_campaign_routes(
    app: FastAPI,
    deps: CampaignDependencies,
    guard: RequestGuard,
) -> None:
    guarded = Depends(guard.authorize)

    @app.post("/v1/campaigns", response_model=None)
    def create_campaign(
        body: CampaignRequest,
        _: Annotated[None, guarded],
    ) -> CampaignResponse | JSONResponse:
        guard.check_fips(body, deps.county_table)
        guard.check_viable(body)
        started = time.monotonic()
        try:
            result = _execute_campaign(body, deps)
        except Exception:
            log_event("campaign_failed", HTTP_BAD_GATEWAY, guard.mode, started, body)
            return JSONResponse(
                {"detail": STREAM_ERROR_MESSAGE},
                status_code=HTTP_BAD_GATEWAY,
            )
        log_event("campaign_ok", 200, guard.mode, started, body, result)
        return result

    @app.post("/v1/campaigns/stream", response_class=StreamingResponse)
    def stream_campaign_events(
        body: CampaignRequest,
        _: Annotated[None, guarded],
    ) -> StreamingResponse:
        guard.check_fips(body, deps.county_table)
        guard.check_viable(body)
        return StreamingResponse(
            _stream_frames(deps, body, guard.mode),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )


def create_app(
    settings: Settings | None = None,
    deps: CampaignDependencies | None = None,
    rate_limiter: StrictRateLimiter | None = None,
    failure_limiter: StrictRateLimiter | None = None,
    compare_limiter: StrictRateLimiter | None = None,
    storm_reports: StormReportClient | None = None,
    copy_deps: CopyDependencies | None = None,
) -> FastAPI:
    """Application factory; configures CORS, access control, rate limits, and campaign routes."""
    resolved_settings = settings if settings is not None else Settings()
    resolved_deps = deps if deps is not None else create_default_dependencies(resolved_settings)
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
    _register_account_routes(app, resolved_deps, guard, reports)
    writer = copy_deps or create_copy_dependencies(resolved_settings)
    _register_copy_route(app, resolved_deps, writer, guard, reports)
    _register_campaign_routes(app, resolved_deps, guard)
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
