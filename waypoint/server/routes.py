from __future__ import annotations

import contextlib
import functools
import urllib.parse
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from .. import oidc
from ..storage import db
from .common import SIGN_IN, SIGNED_OUT, ApiError, _current, server_error

from .api.account import api_account_delete, api_account_deletion
from .api.ai import api_ai
from .api.airportdelays import api_airport_delays
from .api.backups import api_backup, api_backup_inspect, api_restore
from .api.trips import (api_airport, api_airport_search, api_segment, api_segment_add, api_segment_edit, api_segment_code, api_segment_code_choose, api_segment_email_image, api_segment_emails, api_segment_move, api_segment_remove, api_trip,
                        api_trip_add, api_trip_destination_suggest, api_trip_edit, api_trip_emails_clear, api_trip_merge, api_trip_places, api_trip_remove, api_trip_summaries, api_trip_summary, api_trip_split, api_trips)
from .api.flight_import import api_import, api_import_preview
from .api.flightstatus import api_aerodatabox, api_aerodatabox_save, api_flight_arrived, api_flight_status_refresh, api_flight_statuses, api_flightaware, api_flightaware_save
from .api.loyalty import api_loyalty, api_loyalty_add, api_loyalty_edit, api_loyalty_remove, api_loyalty_reveal
from .api.assistant import (api_assistant_review, api_assistant_review_create, api_assistant_review_dismiss, api_assistant_review_email,
                            api_assistant_review_item, api_assistant_review_match, api_assistant_segment_emails)
from .api.mcp import api_mcp_mail, api_mcp_revoke, api_mcp_settings, api_mcp_writes
from .api.photos import (api_photo_decide, api_photo_exclude, api_photo_grants, api_photo_original, api_photo_prefs_set, api_photo_preview, api_photo_put_back,
                         api_photo_removed_thumbnail, api_photo_review, api_photo_sharing, api_photo_sharing_set, api_photo_sharing_stop, api_photo_source_add, api_photo_source_edit,
                         api_photo_source_remove, api_photo_source_resume, api_photo_source_sync, api_photo_source_test, api_photo_source_test_new, api_photo_sources, api_photo_thumbnail,
                         api_photo_trip_covers, api_photo_undo,
                         api_trip_photos)
from .api.people import (api_claim_dismiss, api_claim_suggestions, api_people, api_person_add, api_person_claim,
                          api_person_edit, api_person_remove)
from .api.logos import api_loyalty_logo, api_segment_logo
from .api.mailboxes import api_mailbox_backfill, api_mailbox_callback, api_mailbox_connect, api_mailbox_disconnect, api_mailbox_ignored, api_mailbox_labels, api_mailbox_labels_save, api_mailbox_reread, api_mailbox_review_glance, api_mailbox_scan, api_mailbox_share, api_mailbox_unignore, api_mailboxes
from .api.reminders import (api_app_device_add, api_app_device_remove, api_app_push, api_device_add, api_device_remove, api_feed_make, api_feed_off, api_ntfy_off, api_ntfy_save, api_reminders,
                            api_reminders_set)
from .api.review import (api_review, api_review_attach, api_review_dismiss, api_review_ignore, api_review_image, api_review_match, api_review_preview,
                         api_review_same, api_review_share, api_review_who)
from .api.offline import api_offline
from .api.state import api_show_costs_save, api_state
from .api.driving_routes import api_driving_route_store, api_driving_routes, api_driving_routes_for_trips
from .api.map_snapshots import api_map_snapshots
from .api.lounges import api_lounge_correct, api_lounge_settings, api_lounge_settings_save, api_lounges_refresh, api_segment_lounges
from .api.mapkit import api_mapkit_token
from .api.home import api_home, api_home_clear, api_home_save
from .api.stats import api_distance_unit, api_distance_unit_save, api_stats


ROUTES: list[tuple[str, str, Callable[..., Any]]] = [
    ("GET", "/api/account/deletion", api_account_deletion),
    ("POST", "/api/account/deletion", api_account_delete),
    ("GET", "/api/ai", api_ai),
    ("GET", "/api/backup", api_backup),
    ("POST", "/api/backup/inspect", api_backup_inspect),
    ("POST", "/api/restore", api_restore),
    ("GET", "/api/people", api_people),
    ("POST", "/api/people", api_person_add),
    ("POST", "/api/people/{id}", api_person_edit),
    ("DELETE", "/api/people/{id}", api_person_remove),
    ("POST", "/api/people/{id}/claim", api_person_claim),
    ("GET", "/api/people/claim-suggestions", api_claim_suggestions),
    ("POST", "/api/people/claim-suggestions/dismiss", api_claim_dismiss),
    ("GET", "/api/driving-routes", api_driving_routes_for_trips),
    ("GET", "/api/trips", api_trips),
    ("POST", "/api/trips", api_trip_add),
    ("GET", "/api/trips/{id}", api_trip),
    ("GET", "/api/trips/{id}/places", api_trip_places),
    ("GET", "/api/trips/{id}/driving-routes", api_driving_routes),
    ("PUT", "/api/trips/{id}/driving-routes", api_driving_route_store),
    ("GET", "/api/trips/{id}/summary", api_trip_summary),
    ("GET", "/api/trip-summaries", api_trip_summaries),
    ("POST", "/api/trips/{id}", api_trip_edit),
    ("DELETE", "/api/trips/{id}", api_trip_remove),
    ("POST", "/api/trips/{id}/emails/clear", api_trip_emails_clear),
    ("POST", "/api/trips/{id}/merge", api_trip_merge),
    ("POST", "/api/trips/{id}/split", api_trip_split),
    ("POST", "/api/trips/{id}/destination/suggest", api_trip_destination_suggest),
    ("GET", "/api/trips/{id}/photos", api_trip_photos),
    ("GET", "/api/photos/review", api_photo_review),
    ("GET", "/api/photos/trip-covers", api_photo_trip_covers),
    ("POST", "/api/photos/{id}", api_photo_decide),
    ("POST", "/api/photos/{id}/undo", api_photo_undo),
    ("GET", "/api/photos/{id}/thumbnail", api_photo_thumbnail),
    ("GET", "/api/photos/{id}/preview", api_photo_preview),
    ("GET", "/api/photos/{id}/original", api_photo_original),
    ("GET", "/api/photo-sources", api_photo_sources),
    ("POST", "/api/photo-sources", api_photo_source_add),
    ("POST", "/api/photo-sources/test", api_photo_source_test_new),
    ("POST", "/api/photo-sources/{id}", api_photo_source_edit),
    ("DELETE", "/api/photo-sources/{id}", api_photo_source_remove),
    ("POST", "/api/photo-sources/{id}/test", api_photo_source_test),
    ("POST", "/api/photo-sources/{id}/sync", api_photo_source_sync),
    ("GET", "/api/photo-sources/{id}/resume", api_photo_source_resume),
    ("GET", "/api/trips/{id}/photo-sharing", api_photo_sharing),
    ("POST", "/api/trips/{id}/photo-sharing", api_photo_sharing_set),
    ("DELETE", "/api/trips/{id}/photo-sharing", api_photo_sharing_stop),
    ("POST", "/api/trips/{id}/photo-exclusions", api_photo_exclude),
    ("DELETE", "/api/trips/{id}/photo-exclusions/{id}", api_photo_put_back),
    ("GET", "/api/trips/{id}/photo-exclusions/{id}/thumbnail", api_photo_removed_thumbnail),
    ("GET", "/api/photo-grants", api_photo_grants),
    ("POST", "/api/photo-sharing-prefs/{id}", api_photo_prefs_set),
    ("POST", "/api/segments", api_segment_add),
    ("GET", "/api/segments/{id}", api_segment),
    ("GET", "/api/segments/{id}/logo", api_segment_logo),
    ("GET", "/api/segments/{id}/emails", api_segment_emails),
    ("GET", "/api/segments/{id}/emails/{id}/images/{id}", api_segment_email_image),
    ("GET", "/api/segments/{id}/code", api_segment_code),
    ("POST", "/api/segments/{id}/code", api_segment_code_choose),
    ("POST", "/api/segments/{id}", api_segment_edit),
    ("DELETE", "/api/segments/{id}", api_segment_remove),
    ("POST", "/api/segments/{id}/move", api_segment_move),
    ("GET", "/api/segments/{id}/lounges", api_segment_lounges),
    ("GET", "/api/lounge-settings", api_lounge_settings),
    ("POST", "/api/lounge-settings", api_lounge_settings_save),
    ("POST", "/api/lounges/refresh", api_lounges_refresh),
    ("POST", "/api/lounges/corrections", api_lounge_correct),
    ("GET", "/api/airports", api_airport_search),
    ("GET", "/api/airports/{id}", api_airport),
    ("POST", "/api/import/preview", api_import_preview),
    ("POST", "/api/import", api_import),
    ("GET", "/api/stats", api_stats),
    ("GET", "/api/distance-unit", api_distance_unit),
    ("POST", "/api/distance-unit", api_distance_unit_save),
    ("GET", "/api/home", api_home),
    ("POST", "/api/home", api_home_save),
    ("DELETE", "/api/home", api_home_clear),
    ("GET", "/api/flightaware-settings", api_flightaware),
    ("POST", "/api/flightaware-settings", api_flightaware_save),
    ("GET", "/api/aerodatabox-settings", api_aerodatabox),
    ("POST", "/api/aerodatabox-settings", api_aerodatabox_save),
    ("GET", "/api/flight-status", api_flight_statuses),
    ("POST", "/api/flight-status/{id}", api_flight_status_refresh),
    ("POST", "/api/flight-status/{id}/arrived", api_flight_arrived),
    ("GET", "/api/airport-delays", api_airport_delays),
    ("GET", "/api/loyalty/{id}/logo", api_loyalty_logo),
    ("GET", "/api/loyalty", api_loyalty),
    ("POST", "/api/loyalty", api_loyalty_add),
    ("POST", "/api/loyalty/{id}", api_loyalty_edit),
    ("DELETE", "/api/loyalty/{id}", api_loyalty_remove),
    ("POST", "/api/loyalty/{id}/reveal", api_loyalty_reveal),
    ("GET", "/api/mailboxes", api_mailboxes),
    ("POST", "/api/mailboxes/connect", api_mailbox_connect),
    ("GET", "/api/mailboxes/callback", api_mailbox_callback),
    ("DELETE", "/api/mailboxes/{id}", api_mailbox_disconnect),
    ("POST", "/api/mailboxes/{id}/scan", api_mailbox_scan),
    ("POST", "/api/mailboxes/{id}/share", api_mailbox_share),
    ("GET", "/api/mailboxes/{id}/labels", api_mailbox_labels),
    ("POST", "/api/mailboxes/{id}/labels", api_mailbox_labels_save),
    ("POST", "/api/mailboxes/{id}/reread", api_mailbox_reread),
    ("POST", "/api/mailboxes/{id}/backfill", api_mailbox_backfill),
    ("GET", "/api/mailboxes/{id}/ignored", api_mailbox_ignored),
    ("GET", "/api/mailboxes/{id}/review-glance", api_mailbox_review_glance),
    ("POST", "/api/mailboxes/{id}/unignore", api_mailbox_unignore),
    ("GET", "/api/reminders", api_reminders),
    ("POST", "/api/reminders", api_reminders_set),
    ("POST", "/api/reminders/devices", api_device_add),
    ("DELETE", "/api/reminders/devices/{id}", api_device_remove),
    ("POST", "/api/reminders/ntfy", api_ntfy_save),
    ("DELETE", "/api/reminders/ntfy", api_ntfy_off),
    ("GET", "/api/mapkit/token", api_mapkit_token),
    ("GET", "/api/map-snapshots", api_map_snapshots),
    ("GET", "/api/reminders/app", api_app_push),
    ("POST", "/api/reminders/app/devices", api_app_device_add),
    ("DELETE", "/api/reminders/app/devices/{id}", api_app_device_remove),
    ("POST", "/api/feed", api_feed_make),
    ("DELETE", "/api/feed", api_feed_off),
    ("GET", "/api/review", api_review),
    ("POST", "/api/review/share", api_review_share),
    ("POST", "/api/review/who/{id}", api_review_who),
    ("POST", "/api/review/{id}/ignore", api_review_ignore),
    ("POST", "/api/review/{id}/match", api_review_match),
    ("POST", "/api/review/{id}/same", api_review_same),
    ("POST", "/api/review/{id}/attach", api_review_attach),
    ("GET", "/api/review/{id}/preview", api_review_preview),
    ("GET", "/api/review/{id}/images/{id}", api_review_image),
    ("DELETE", "/api/review/{id}", api_review_dismiss),
    ("GET", "/api/mcp-settings", api_mcp_settings),
    ("POST", "/api/mcp-settings/writes", api_mcp_writes),
    ("POST", "/api/mcp-settings/connections/{id}/mail", api_mcp_mail),
    ("DELETE", "/api/mcp-settings/connections/{id}", api_mcp_revoke),
    ("GET", "/api/assistant/review", api_assistant_review),
    ("GET", "/api/assistant/review/{id}", api_assistant_review_item),
    ("GET", "/api/assistant/review/{id}/email", api_assistant_review_email),
    ("POST", "/api/assistant/review/{id}/match", api_assistant_review_match),
    ("POST", "/api/assistant/review/{id}/create", api_assistant_review_create),
    ("POST", "/api/assistant/review/{id}/dismiss", api_assistant_review_dismiss),
    ("GET", "/api/assistant/segments/{id}/email", api_assistant_segment_emails),
    ("GET", "/api/state", api_state),
    ("POST", "/api/show-costs", api_show_costs_save),
    ("GET", "/api/offline", api_offline),
]


@dataclass(frozen=True)
class Route:
    method: str
    pattern: str
    fn: Callable[..., Any]
    parts: tuple[str | None, ...]
    upload: int | None = None
    own_session: bool = False
    keep_blank: bool = False


@dataclass(frozen=True)
class Match:
    route: Route
    params: list[str]


def _segments(path: str) -> list[str]:
    return path.strip("/").split("/")


class Table:

    def __init__(self, routes):
        self.routes = [Route(m, pattern, fn, tuple(None if s == "{id}" else s for s in _segments(pattern)),
                             getattr(fn, "upload", None), getattr(fn, "own_session", False), getattr(fn, "keep_blank", False))
                       for m, pattern, fn in routes]
        self._by_shape: dict[tuple[str | None, int], list[Route]] = {}
        for r in self.routes:
            for method in (r.method, None):
                self._by_shape.setdefault((method, len(r.parts)), []).append(r)

    def match(self, method: str | None, path: str) -> Match | None:
        parts = _segments(path)
        for r in self._by_shape.get((method, len(parts)), ()):
            params = []
            for want, got in zip(r.parts, parts, strict=True):
                if want is None:
                    params.append(urllib.parse.unquote(got))
                elif want != got:
                    break
            else:
                return Match(r, params)
        return None


TABLE = Table(ROUTES)
match = TABLE.match

BUSY = "Waypoint is busy saving something else. Try again in a few seconds."


def _signed_in_as() -> str | None:
    sub = (getattr(_current, "user", None) or {}).get("sub")
    return str(sub) if sub else None


def _account_gone() -> bool:
    try:
        with db.session() as conn:
            return not oidc.has_account(conn, _signed_in_as())
    except Exception:
        return False


@contextlib.contextmanager
def _account_session(method: str) -> Iterator[db.Connection]:
    with db.session() as conn:
        if method != "GET":
            oidc.require_account(conn, _signed_in_as())
        yield conn


def dispatch(found: Match, query: dict, body) -> Any:
    r = found.route
    opened = functools.partial(_account_session, r.method)
    try:
        if r.own_session:
            return r.fn(opened, query, body, *found.params)
        with opened() as conn:
            return r.fn(conn, query, body, *found.params)
    except ApiError:
        raise
    except oidc.AccountGone:
        raise ApiError(SIGNED_OUT, 401, SIGN_IN) from None
    except Exception as e:
        if db.is_busy(e):
            raise ApiError(BUSY, 503) from None
        if _account_gone():
            raise ApiError(SIGNED_OUT, 401, SIGN_IN) from None
        raise server_error(e, r.method, r.pattern) from None
