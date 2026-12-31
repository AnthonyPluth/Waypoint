from __future__ import annotations

import contextlib
import json
import os
import sys
import time
import urllib.parse
from typing import NotRequired, TextIO, TypedDict

from .. import monitoring
from ..providers import searxng
from ..storage import db
from . import ownservers
from .lounges import Failed, Failure, Lounge, Search, read, ready, search_leaving_out
from .mail import ai

AIRPORTS = ("ATL", "DFW", "DEN", "ORD", "LAX", "JFK", "LAS", "SEA", "SAN", "BNA")
AIRPORT_PAGES = {
    "DFW": "https://www.dfwairport.com/explore/lounges",
    "DEN": "https://www.flydenver.com/relax_types/lounge/",
    "ORD": "https://flychicago.com/ohare/ServicesAmenities/services/Pages/lounges.aspx",
    "SEA": "https://www.portseattle.org/services-amenities/airport-lounges",
    "SAN": "https://www.san.org/?p=1181",
}
SKIPPED_SITES = ("aa.com", "delta.com", "united.com", "upgradedpoints.com", "prioritypass.com", "loungereview.com", "airportloungelist.com")
RESULTS_FILE = "lounge-trial.jsonl"


class Reading(TypedDict):
    airport: str
    method: str
    model: str
    seconds: int
    lounges: NotRequired[list[Lounge]]
    sources: NotRequired[list[str]]
    connected_terminals: NotRequired[list[list[str]] | None]
    failed: NotRequired[Failure]


def skipped(url: str) -> bool:
    host = (urllib.parse.urlsplit(url).hostname or "").lower().rstrip(".")
    return any(host == site or host.endswith(f".{site}") for site in SKIPPED_SITES)


def only_page(url: str) -> Search:
    def listed(address: str, iata: str, network: str | None) -> list[searxng.Result]:
        return [searxng.Result("", url, "")] if network is None else []
    return listed


def chosen_airports(codes: list[str]) -> list[str]:
    chosen = list(dict.fromkeys(code.upper() for code in codes))
    if any(code not in AIRPORTS for code in chosen):
        sys.exit(f"The lounge trial reads only these airports: {', '.join(AIRPORTS)}. Nothing was read.")
    return chosen or list(AIRPORTS)


def what_is_wrong(gaps: ownservers.Gaps) -> str:
    return " ".join([*(f"{each['variable']} {each['problem']}." for each in gaps["invalid"]), *(f"{variable} isn’t set." for variable in gaps["missing"])])


def servers() -> tuple[ai.Config, str]:
    with db.session() as conn:
        found, gaps = ready(conn), ownservers.gaps(conn, ownservers.LOUNGES)
    if found is None:
        sys.exit(f"The lounge trial can’t run. {what_is_wrong(gaps)} Nothing was read.")
    if searxng.made_up(found[1]):
        sys.exit("The SearXNG address is the demo’s made-up one. Nothing was read.")
    return found


def new_results_file() -> TextIO:
    try:
        path = os.path.join(db.data_dir(), RESULTS_FILE)
        with contextlib.suppress(FileNotFoundError):
            os.remove(path)
        return open(path, "x", encoding="utf-8")
    except OSError as e:
        sys.exit(f"The lounge trial can’t write {RESULTS_FILE} in Waypoint’s data folder ({e.strerror or e}). Nothing was read.")


def outcome(row: Reading) -> str:
    if "failed" in row:
        return f"failed ({row['failed']})"
    return "1 lounge" if len(row["lounges"]) == 1 else f"{len(row['lounges'])} lounges"


def read_once(method: str, iata: str, address: str, cfg: ai.Config, search: Search) -> Reading:
    started = time.monotonic()
    row: Reading = {"airport": iata, "method": method, "model": cfg.model, "seconds": 0}
    try:
        row["lounges"], row["sources"], row["connected_terminals"] = read(iata, address, cfg, search)
    except Failed as e:
        row["failed"] = e.kind
    row["seconds"] = round(time.monotonic() - started)
    return row


def main(codes: list[str]) -> None:
    airports = chosen_airports(codes)
    cfg, address = servers()
    readings: list[tuple[str, str, Search]] = [("search", iata, search_leaving_out(skipped)) for iata in airports]
    readings += [("airport page", iata, only_page(AIRPORT_PAGES[iata])) for iata in airports if iata in AIRPORT_PAGES]
    with new_results_file() as results:
        for number, (method, iata, search) in enumerate(readings, 1):
            row = read_once(method, iata, address, cfg, search)
            results.write(json.dumps(row) + "\n")
            results.flush()
            monitoring.log(f"{number} of {len(readings)}: {iata}, {method}: {outcome(row)} in {row['seconds']} s")
    monitoring.log(f"The readings are in {results.name}")


if __name__ == "__main__":
    main(sys.argv[1:])
