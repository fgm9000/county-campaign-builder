"""Shared test doubles: no test touches the storm report service."""

from __future__ import annotations

import httpx

from county_campaign_builder.recent import StormReportClient

EMPTY_REPORTS = "VALID,MAG,TYPETEXT,UGC\n"


def storm_reports(status: int = 200) -> StormReportClient:
    """A client whose service answers an empty window, or fails with ``status``."""
    transport = httpx.MockTransport(lambda _request: httpx.Response(status, text=EMPTY_REPORTS))
    return StormReportClient(httpx.Client(transport=transport))
