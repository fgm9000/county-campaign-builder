"""Recent storm days from the Iowa Environmental Mesonet Local Storm Reports.

Preliminary reports, kept apart from the historical layer. The free-text ``REMARK`` column is third
party content: it is never read into the application.
"""

from __future__ import annotations

import csv
import io
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import httpx

from county_campaign_builder.county_data import CountyRecord
from county_campaign_builder.models import RecentActivity, RecentEvent, RecentEventKind

SERVICE_URL = "https://mesonet.agron.iastate.edu/cgi-bin/request/gis/lsr.py"
RECENT_SOURCE = "Iowa Environmental Mesonet, NWS Local Storm Reports (preliminary)"
USER_AGENT = "county-campaign-builder"
TIMEOUT_SECONDS = 30.0
WINDOW_DAYS = 365
FRESH_DAYS = 90
HAIL_MIN_INCHES = 1.0
# Larger values are treated as data entry errors: the record US hailstone is 8 inches.
HAIL_MAX_INCHES = 8.0
# Reports give wind gusts in miles per hour; 58 mph is the severe threshold (about 50 knots).
GUST_MIN_MPH = 58.0
GUST_MAX_MPH = 250.0
REQUIRED_COLUMNS = frozenset({"VALID", "MAG", "TYPETEXT", "UGC"})
EVENT_ORDER: tuple[RecentEventKind, ...] = (
    "hail",
    "wind",
    "wind_damage",
    "tornado",
    "tropical",
)
TYPE_KINDS: dict[str, RecentEventKind] = {
    "HAIL": "hail",
    "TSTM WND GST": "wind",
    "TSTM WND DMG": "wind_damage",
    "TORNADO": "tornado",
    "TROPICAL CYCLONE": "tropical",
}
# State FIPS prefix and postal code, as used by the NWS county codes.
_STATE_PAIRS = (
    "01:AL 02:AK 04:AZ 05:AR 06:CA 08:CO 09:CT 10:DE 11:DC 12:FL 13:GA 15:HI 16:ID "
    "17:IL 18:IN 19:IA 20:KS 21:KY 22:LA 23:ME 24:MD 25:MA 26:MI 27:MN 28:MS 29:MO "
    "30:MT 31:NE 32:NV 33:NH 34:NJ 35:NM 36:NY 37:NC 38:ND 39:OH 40:OK 41:OR 42:PA "
    "44:RI 45:SC 46:SD 47:TN 48:TX 49:UT 50:VT 51:VA 53:WA 54:WV 55:WI 56:WY 72:PR "
)
STATE_POSTAL = dict(pair.split(":") for pair in _STATE_PAIRS.split())


@dataclass(frozen=True)
class StormReport:
    """The only fields of a report the application keeps."""

    day: date
    county_code: str
    kind: RecentEventKind
    magnitude: float | None


@dataclass(frozen=True)
class StateReports:
    reports: tuple[StormReport, ...]
    discarded: tuple[str, ...]
    fetched_at: datetime


class RecentDataError(RuntimeError):
    """The recent layer could not be read."""


def county_code(fips: str) -> str | None:
    """NWS county code used by the reports, such as TXC113 for FIPS 48113."""
    postal = STATE_POSTAL.get(fips[:2])
    return f"{postal}C{fips[2:]}" if postal else None


def _plausible(kind: RecentEventKind, magnitude: float | None) -> bool | None:
    """True counts, False is below the threshold, None is an implausible magnitude."""
    if kind == "hail":
        if magnitude is None:
            return False
        return None if magnitude > HAIL_MAX_INCHES else magnitude >= HAIL_MIN_INCHES
    if kind == "wind":
        if magnitude is None:
            return False
        return None if magnitude > GUST_MAX_MPH else magnitude >= GUST_MIN_MPH
    return True


def _magnitude(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def parse_reports(text: str, fetched_at: datetime) -> StateReports:
    """Parse the service CSV, keeping qualifying storm reports and noting discarded ones."""
    reader = csv.DictReader(io.StringIO(text))
    if not set(reader.fieldnames or ()) >= REQUIRED_COLUMNS:
        raise RecentDataError("unexpected response from the storm report service")
    reports: list[StormReport] = []
    discarded: list[str] = []
    for row in reader:
        kind = TYPE_KINDS.get(row["TYPETEXT"] or "")
        if kind is None:
            continue
        magnitude = _magnitude(row["MAG"] or "")
        verdict = _plausible(kind, magnitude)
        if verdict is None:
            discarded.append(row["UGC"] or "")
            continue
        if not verdict:
            continue
        try:
            day = datetime.strptime((row["VALID"] or "")[:8], "%Y%m%d").date()
        except ValueError:
            continue
        reports.append(StormReport(day, row["UGC"] or "", kind, magnitude))
    return StateReports(tuple(reports), tuple(discarded), fetched_at)


def _events(reports: list[StormReport], today: date) -> list[RecentEvent]:
    """Distinct days per kind, with the last date and how many fall in the fresh window."""
    events = []
    for kind in EVENT_ORDER:
        days = sorted({r.day for r in reports if r.kind == kind})
        if days:
            fresh = sum((today - day).days <= FRESH_DAYS for day in days)
            events.append(
                RecentEvent(event=kind, days=len(days), last_date=days[-1], days_in_last_90=fresh)
            )
    return events


class StormReportClient:
    """Queries one state at a time and keeps the answer for the rest of the day."""

    def __init__(
        self,
        client: httpx.Client | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._client = client or httpx.Client(
            timeout=TIMEOUT_SECONDS, headers={"User-Agent": USER_AGENT}
        )
        self._clock = clock
        self._cache: dict[tuple[str, date], StateReports] = {}
        self._lock = threading.Lock()

    def _state_reports(self, postal: str, now: datetime) -> StateReports:
        key = (postal, now.date())
        with self._lock:
            cached = self._cache.get(key)
        if cached is not None:
            return cached
        start = now - timedelta(days=WINDOW_DAYS)
        params = {
            "state": postal,
            "sts": start.strftime("%Y-%m-%dT00:00Z"),
            "ets": now.strftime("%Y-%m-%dT%H:%MZ"),
            "fmt": "csv",
        }
        try:
            response = self._client.get(SERVICE_URL, params=params)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise RecentDataError(f"storm report service failed ({type(exc).__name__})") from exc
        result = parse_reports(response.text, now)
        with self._lock:
            self._cache = {k: v for k, v in self._cache.items() if k[1] == now.date()}
            self._cache[key] = result
        return result

    def activity(self, county: CountyRecord) -> RecentActivity:
        """Storm days of the last 12 months for one county; never raises for service failures."""
        now = self._clock()
        window_start = (now - timedelta(days=WINDOW_DAYS)).date()
        unavailable = RecentActivity(
            available=False,
            source=RECENT_SOURCE,
            window_start=window_start,
            window_end=now.date(),
        )
        code = county_code(county.fips)
        if code is None:
            return unavailable
        try:
            state = self._state_reports(code[:2], now)
        except RecentDataError:
            return unavailable
        mine = [r for r in state.reports if r.county_code == code]
        return unavailable.model_copy(
            update={
                "available": True,
                "events": _events(mine, now.date()),
                "discarded_reports": state.discarded.count(code),
                "queried_at": state.fetched_at,
            }
        )
