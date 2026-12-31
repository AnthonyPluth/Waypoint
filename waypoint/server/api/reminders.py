from __future__ import annotations

import time
from collections.abc import Mapping
from typing import Any

from ... import validate
from ...domain import app_push, ntfy_push, reminders
from ...providers import webpush
from ..common import ApiError, row_id
from ..contract import AppDeviceBody, AppPush, DeviceBody, FeedMade, NtfyBody, NtfyDestination, Ok, ReminderDevice, Reminders, RemindersBody
from .mailboxes import owner, public_base

NO_DEVICE = "No such device"
_v = validate.Validator(ApiError)


def _flag(body: Mapping[str, Any], key: str) -> bool:
    value = body.get(key)
    if not isinstance(value, bool):
        raise ApiError(f'Send "{key}" as true or false')
    return value


def _view(conn) -> Reminders:
    me = owner()
    chosen = reminders.prefs(conn, me)
    ntfy = ntfy_push.view(conn, me)
    return {"public_key": webpush.vapid_keys(conn)[1] if webpush.available() else "", "check_in": chosen["check_in"], "day_of": chosen["day_of"],
            "review": chosen["review"], "lounge": reminders.lounge_on(conn, me), "devices": [ReminderDevice(**d) for d in reminders.devices(conn, me)],
            "ntfy": NtfyDestination(**ntfy) if ntfy else None, "feed": reminders.feed_on(conn, me)}


def api_reminders(conn, _q, _b) -> Reminders:
    reminders.end_lapsed(conn)
    return _view(conn)


def api_reminders_set(conn, _q, body: RemindersBody) -> Reminders:
    review = _flag(body, "review") if "review" in body else reminders.prefs(conn, owner())["review"]
    lounge = _flag(body, "lounge") if "lounge" in body else None
    reminders.set_prefs(conn, owner(), {"check_in": _flag(body, "check_in"), "day_of": _flag(body, "day_of"), "review": review})
    if lounge is not None:
        reminders.set_lounge(conn, owner(), lounge)
    return _view(conn)


def api_device_add(conn, _q, body: DeviceBody) -> ReminderDevice:
    texts = []
    for key in ("endpoint", "p256dh", "auth"):
        if not isinstance(body.get(key), str):
            raise ApiError(f'Send "{key}" as text')
        texts.append(body[key])
    try:
        return ReminderDevice(**reminders.add_device(conn, owner(), texts[0], texts[1], texts[2], time.time()))
    except reminders.Invalid as e:
        raise ApiError(str(e)) from None


def api_device_remove(conn, _q, _b, device_id) -> Ok:
    if not reminders.remove_device(conn, owner(), row_id(device_id, NO_DEVICE)):
        raise ApiError(NO_DEVICE, 404)
    return {"ok": True}


def api_ntfy_save(conn, _q, body: NtfyBody) -> NtfyDestination:
    for key in ("server", "topic", "token"):
        if not isinstance(body.get(key, ""), str):
            raise ApiError(f'Send "{key}" as text')
    server = _v.text(body.get("server"), "server address", 200, required=True) or ""
    topic = _v.text(body.get("topic"), "topic", 64, required=True) or ""
    token = (_v.text(body["token"], "access token", 200) or "") if "token" in body else None
    try:
        return NtfyDestination(**ntfy_push.save(conn, owner(), server, topic, token, _flag(body, "details"), time.time()))
    except ntfy_push.Invalid as e:
        raise ApiError(str(e)) from None


def api_ntfy_off(conn, _q, _b) -> Ok:
    ntfy_push.remove(conn, owner())
    return {"ok": True}


def api_feed_make(conn, _q, _b) -> FeedMade:
    base = public_base("The calendar feed")
    key = reminders.new_feed_key(conn, owner(), time.time())
    return {"url": f"{base}/feed/{key}.ics"}


def api_feed_off(conn, _q, _b) -> Ok:
    reminders.feed_off(conn, owner())
    return {"ok": True}


def api_app_push(conn, _q, _b) -> AppPush:
    return {"enabled": app_push.enabled(), "devices": [ReminderDevice(**d) for d in app_push.devices(conn, owner())]}


def api_app_device_add(conn, _q, body: AppDeviceBody) -> ReminderDevice:
    if not app_push.enabled():
        raise ApiError("This Waypoint has no Apple push key set up, so the app can't be sent notifications.")
    texts = []
    for key in ("token", "environment"):
        if not isinstance(body.get(key), str):
            raise ApiError(f'Send "{key}" as text')
        texts.append(body[key])
    try:
        replaces = body.get("replaces")
        if replaces is not None and not isinstance(replaces, str):
            raise ApiError('Send "replaces" as text')
        return ReminderDevice(**app_push.add_device(conn, owner(), texts[0], texts[1], time.time(), replaces))
    except app_push.Invalid as e:
        raise ApiError(str(e)) from None


def api_app_device_remove(conn, _q, _b, device_id) -> Ok:
    if not app_push.remove_device(conn, owner(), row_id(device_id, NO_DEVICE)):
        raise ApiError(NO_DEVICE, 404)
    return {"ok": True}
