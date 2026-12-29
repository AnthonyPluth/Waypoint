from __future__ import annotations

from typing import TypedDict

from .. import monitoring
from ..storage import db
from ..storage import settings_keys as sk
from .mail import ai

AI = (sk.AI_OLLAMA_URL, sk.AI_OLLAMA_MODEL)
LOUNGES = (*AI, sk.LOUNGES_SEARXNG_URL)
NAMES = {sk.AI_OLLAMA_URL: "Ollama address", sk.AI_OLLAMA_MODEL: "Ollama model", sk.LOUNGES_SEARXNG_URL: "SearXNG address"}
DEMO = {sk.AI_OLLAMA_URL: "http://ollama.home.invalid", sk.AI_OLLAMA_MODEL: "demo-model", sk.LOUNGES_SEARXNG_URL: "http://searxng.home.invalid"}


class InvalidVariable(TypedDict):
    variable: str
    problem: str


class Gaps(TypedDict):
    missing: list[str]
    invalid: list[InvalidVariable]


def gaps(conn: db.Connection, needed: tuple[str, ...]) -> Gaps:
    found = {sk.SUPPLIED_BY[setting]: ai.on_server(conn, setting) for setting in needed}
    return {"missing": [variable for variable, one in found.items() if not one.value and not one.problem],
            "invalid": [{"variable": variable, "problem": one.problem} for variable, one in found.items() if one.problem]}


def take_supplied(conn: db.Connection) -> None:
    for setting in LOUNGES:
        try:
            line = _take(conn, setting)
            conn.commit()
        except Exception as e:
            conn.rollback()
            monitoring.report(e, values=False)
        else:
            if line:
                monitoring.log(line)


def _take(conn: db.Connection, setting: str) -> str | None:
    variable, name = sk.SUPPLIED_BY[setting], NAMES[setting]
    saved, found = db.get_setting(conn, setting), ai.on_server(conn, setting)
    if found.problem:
        what = "AI is" if setting in AI else "airport lounges are"
        kept = f" The {name} saved in Waypoint is kept but not used." if saved else ""
        return f"Warning: {what} off: {variable} {found.problem}. Correct it on the server and restart.{kept}"
    if sk.supplied(setting) is not None:
        db.set_setting(conn, setting, None)
        return f"{variable} is set, so the {name} saved in Waypoint was deleted." if saved else None
    if saved in (None, DEMO[setting]) or not _on(conn, setting):
        return None
    return (f"Waypoint uses the {name} saved in it by an earlier version. Set {variable} to it on the server and restart: "
            "Waypoint then deletes its saved copy.")


def _on(conn: db.Connection, setting: str) -> bool:
    return all(ai.on_server(conn, each).value for each in (AI if setting in AI else LOUNGES))
