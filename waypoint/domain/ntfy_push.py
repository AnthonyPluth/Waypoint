from __future__ import annotations

from typing import Any, Literal, TypedDict

from .. import monitoring, oidc
from ..providers import ntfy
from ..storage import db, ntfy_destinations

Problem = Literal["unreachable", "refused", "limited", "failed", "locked"]
LOCKED: Problem = "locked"
TEST_SECONDS = 15.0
ALERT_SECONDS = 5.0
TITLE = "Waypoint"
PLAIN_TEXT = "Open Waypoint to see an update."
TEST_TEXT = "This is a test. Your Waypoint alerts will arrive here."
BAD_SERVER = "The server address must be a web address, such as https://ntfy.sh or http://ntfy.local:8080, with no sign-in in it."
BAD_TOPIC = "A topic is 1 to 64 letters, digits, hyphens or underscores."
BAD_TOKEN = "That isn’t an ntfy access token Waypoint can use."
TOKEN_AGAIN = "The server address changed, so the saved access token isn’t sent there. Enter the token again, or remove it."
TOKEN_LOST = "Waypoint can’t unlock the saved access token any more. Enter the token again, or remove it."
REFUSALS: dict[ntfy.Kind, str] = {
    "unreachable": "Waypoint couldn’t reach that ntfy server, so nothing was saved. Check the address.",
    "refused": "ntfy refused the access token or the topic, so nothing was saved. Check both.",
    "limited": "ntfy says it was sent too many messages, so nothing was saved. Try again later.",
    "failed": "That server didn’t accept the test alert, so nothing was saved. Check that the address is an ntfy server.",
}


class Invalid(Exception):
    pass


class DestinationOut(TypedDict):
    server: str
    topic: str | None
    has_token: bool
    details: bool
    problem: Problem | None


def _problem(saved: ntfy_destinations.Saved) -> Problem | None:
    if saved.topic is None:
        return LOCKED
    return next((kind for kind in ntfy.KINDS if kind == saved.problem), None)


def view(conn: db.Connection, owner: str) -> DestinationOut | None:
    saved = ntfy_destinations.get(conn, owner)
    if saved is None:
        return None
    return {"server": saved.server, "topic": saved.topic, "has_token": saved.has_token, "details": saved.details, "problem": _problem(saved)}


def _token_for(saved: ntfy_destinations.Saved | None, server: str, given: str | None) -> str | None:
    if given is not None:
        if given and not ntfy.TOKEN.fullmatch(given):
            raise Invalid(BAD_TOKEN)
        return given or None
    if saved is None or not saved.has_token:
        return None
    if saved.server != server:
        raise Invalid(TOKEN_AGAIN)
    if saved.token is None:
        raise Invalid(TOKEN_LOST)
    return saved.token


def save(conn: db.Connection, owner: str, address: str, topic: str, token: str | None, details: bool, now: float) -> DestinationOut:
    server = ntfy.clean_server(address)
    if server is None:
        raise Invalid(BAD_SERVER)
    if not ntfy.TOPIC.fullmatch(topic):
        raise Invalid(BAD_TOPIC)
    kept = _token_for(ntfy_destinations.get(conn, owner), server, token)
    try:
        ntfy.send(ntfy.Destination(server, topic, kept), TITLE, TEST_TEXT, within=TEST_SECONDS)
    except ntfy.NtfyError as e:
        raise Invalid(REFUSALS[e.kind]) from None
    ntfy_destinations.save(conn, owner, server, topic, kept, details, now)
    return {"server": server, "topic": topic, "has_token": kept is not None, "details": details, "problem": None}


def remove(conn: db.Connection, owner: str) -> bool:
    return ntfy_destinations.remove(conn, owner)


def owners(conn: db.Connection) -> set[str]:
    return ntfy_destinations.owners(conn)


def forget(conn: db.Connection, owner: str) -> None:
    ntfy_destinations.remove(conn, owner)


def _words(message: dict[str, Any], details: bool) -> tuple[str, str, str | None]:
    base = ntfy.clean_server(oidc.config()["public_url"])
    if not details:
        return TITLE, PLAIN_TEXT, base
    return str(message["title"]), str(message["body"]), f"{base}{message['url']}" if base else None


def deliver(conn: db.Connection, owner: str, message: dict[str, Any]) -> tuple[int, int]:
    saved = ntfy_destinations.get(conn, owner)
    if saved is None:
        return 0, 0
    if saved.topic is None:
        return 0, 1
    problem: ntfy.Kind | None = None
    try:
        ntfy.send(ntfy.Destination(saved.server, saved.topic, saved.token), *_words(message, saved.details), within=ALERT_SECONDS)
    except Exception as e:
        monitoring.report(e, values=False)
        problem = e.kind if isinstance(e, ntfy.NtfyError) else "failed"
    if problem != saved.problem:
        ntfy_destinations.mark(conn, owner, saved.sealed, problem)
    return (0 if problem else 1), 1
