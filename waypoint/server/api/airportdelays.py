from __future__ import annotations

from datetime import UTC, datetime

from ...domain import airportdelays
from ..contract import AirportDelayList
from .trips import viewer


def api_airport_delays(conn, _q, _b) -> AirportDelayList:
    return airportdelays.overview(conn, viewer(conn), datetime.now(UTC))
