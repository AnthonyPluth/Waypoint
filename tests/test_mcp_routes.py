import re
import unittest

from waypoint.server import ROUTES, mcp_access, mcp_http

READ = ("read",)
WRITE = ("write",)
MAIL = ("mail",)

READS = [
    "GET /api/airports", "GET /api/airports/{id}", "GET /api/distance-unit", "GET /api/flight-status", "GET /api/people",
    "GET /api/segments/{id}", "GET /api/stats", "GET /api/trips", "GET /api/trips/{id}",
    "GET /api/assistant/review", "GET /api/assistant/review/{id}",
]
MAIL_READS = ["GET /api/assistant/review/{id}/email", "GET /api/assistant/segments/{id}/email"]
WRITE_READS = ["GET /api/people/claim-suggestions"]
CHANGES = [
    "DELETE /api/people/{id}", "DELETE /api/segments/{id}", "DELETE /api/trips/{id}",
    "POST /api/distance-unit", "POST /api/people", "POST /api/people/claim-suggestions/dismiss", "POST /api/people/{id}",
    "POST /api/people/{id}/claim", "POST /api/segments", "POST /api/segments/{id}", "POST /api/segments/{id}/move", "POST /api/trips", "POST /api/trips/{id}",
    "POST /api/trips/{id}/merge", "POST /api/trips/{id}/split",
    "POST /api/assistant/review/{id}/match", "POST /api/assistant/review/{id}/create", "POST /api/assistant/review/{id}/dismiss",
]
BLOCKED = [
    "GET /api/account/deletion", "POST /api/account/deletion",
    "DELETE /api/loyalty/{id}", "GET /api/loyalty", "POST /api/loyalty", "POST /api/loyalty/{id}", "POST /api/loyalty/{id}/reveal",
    "DELETE /api/feed", "DELETE /api/mailboxes/{id}", "DELETE /api/mcp-settings/connections/{id}", "DELETE /api/reminders/devices/{id}", "DELETE /api/reminders/app/devices/{id}", "GET /api/reminders/app", "POST /api/reminders/app/devices",
    "DELETE /api/review/{id}", "GET /api/ai", "GET /api/backup", "GET /api/mailboxes", "GET /api/mailboxes/callback", "GET /api/mailboxes/{id}/ignored", "GET /api/mailboxes/{id}/review-glance", "GET /api/mailboxes/{id}/labels", "POST /api/mailboxes/{id}/labels", "POST /api/mailboxes/{id}/unignore", "GET /api/offline",
    "GET /api/trips/{id}/places", "GET /api/trips/{id}/summary", "GET /api/mcp-settings", "GET /api/reminders", "GET /api/review", "GET /api/review/{id}/preview", "GET /api/review/{id}/images/{id}", "GET /api/segments/{id}/emails/{id}/images/{id}", "GET /api/segments/{id}/code", "POST /api/segments/{id}/code", "GET /api/state",
    "POST /api/backup/inspect", "POST /api/feed", "POST /api/flight-status/{id}", "POST /api/flight-status/{id}/arrived", "GET /api/airport-delays", "POST /api/import",
    "POST /api/import/preview", "POST /api/mailboxes/connect", "POST /api/mailboxes/{id}/backfill", "POST /api/mailboxes/{id}/reread", "POST /api/mailboxes/{id}/scan", "POST /api/mailboxes/{id}/share",
    "POST /api/mcp-settings/writes", "POST /api/mcp-settings/connections/{id}/mail", "POST /api/reminders", "POST /api/reminders/devices", "POST /api/reminders/ntfy", "DELETE /api/reminders/ntfy",
    "GET /api/segments/{id}/logo", "GET /api/loyalty/{id}/logo", "GET /api/segments/{id}/emails",
    "POST /api/trips/{id}/emails/clear", "POST /api/restore", "POST /api/trips/{id}/destination/suggest", "POST /api/review/who/{id}", "POST /api/review/{id}/ignore", "POST /api/review/{id}/match",
    "POST /api/review/{id}/same", "POST /api/review/{id}/attach", "POST /api/review/share",
    "GET /api/home", "POST /api/home", "DELETE /api/home", "POST /api/show-costs",
    "GET /api/trips/{id}/photos", "GET /api/photos/review", "GET /api/photos/trip-covers", "POST /api/photos/{id}", "POST /api/photos/{id}/undo", "GET /api/photos/{id}/thumbnail", "GET /api/photos/{id}/preview", "GET /api/photos/{id}/original",
    "GET /api/photo-sources", "POST /api/photo-sources", "POST /api/photo-sources/test", "POST /api/photo-sources/{id}", "DELETE /api/photo-sources/{id}",
    "POST /api/photo-sources/{id}/test", "POST /api/photo-sources/{id}/sync", "GET /api/photo-sources/{id}/resume",
    "GET /api/trips/{id}/photo-sharing", "POST /api/trips/{id}/photo-sharing", "DELETE /api/trips/{id}/photo-sharing",
    "POST /api/trips/{id}/photo-exclusions", "DELETE /api/trips/{id}/photo-exclusions/{id}", "GET /api/trips/{id}/photo-exclusions/{id}/thumbnail", "GET /api/photo-grants", "POST /api/photo-sharing-prefs/{id}",
    "GET /api/mapkit/token", "GET /api/trips/{id}/driving-routes", "PUT /api/trips/{id}/driving-routes", "GET /api/driving-routes", "GET /api/map-snapshots", "GET /api/trip-summaries",
    "GET /api/lounge-settings", "POST /api/lounge-settings", "POST /api/lounges/refresh", "POST /api/lounges/corrections", "GET /api/segments/{id}/lounges",
    "GET /api/flightaware-settings", "POST /api/flightaware-settings", "GET /api/aerodatabox-settings", "POST /api/aerodatabox-settings",
]
NEVER = re.compile(r"^/api/(account|mailboxes|review|ai|backup|restore|state|offline|feed|reminders|mcp-settings|import|loyalty|home|show-costs|photo-sources|mapkit|flightaware-settings|aerodatabox-settings|airport-delays)(/|$)|^/api/flight-status/|^/api/segments/\{id\}/emails(/|$)|^/api/segments/\{id\}/code(/|$)|^/api/trips/\{id\}/emails(/|$)|^/api/trips/\{id\}/destination(/|$)|^/api/trips/\{id\}/driving-routes(/|$)|^/api/driving-routes(/|$)|^/api/map-snapshots(/|$)|^/api/trip-summaries(/|$)|^/api/photos(/|$)|^/api/trips/\{id\}/photos(/|$)|^/api/trips/\{id\}/photo-(sharing|exclusions)(/|$)|^/api/photo-grants(/|$)|^/api/photo-sharing-prefs(/|$)")


class RouteTests(unittest.TestCase):
    def reachable(self):
        return {f"{m} {p}": mcp_http.needs(m, p) for m, p, *_ in ROUTES}

    def test_every_route_is_listed_as_reachable_or_blocked(self):
        listed = set(READS + MAIL_READS + WRITE_READS + CHANGES + BLOCKED)
        every = {f"{m} {p}" for m, p, *_ in ROUTES}
        self.assertEqual(sorted(every - listed), [], "decide for these routes: reachable (which scopes), or BLOCKED in "
                                                    "waypoint/server/mcp_access.py, then list them here")
        self.assertEqual(sorted(listed - every), [], "this list names a route that's gone")

    def test_each_route_needs_what_the_list_says(self):
        got = self.reachable()
        for route in READS:
            self.assertEqual(got[route], READ, route)
        for route in MAIL_READS:
            self.assertEqual(got[route], MAIL, route)
        for route in WRITE_READS + CHANGES:
            self.assertEqual(got[route], WRITE, route)
        for route in BLOCKED:
            self.assertIsNone(got[route], route)

    def test_nothing_in_a_never_area_is_reachable(self):
        for (m, p, *_) in ROUTES:
            if NEVER.match(p):
                with self.subTest(route=f"{m} {p}"):
                    self.assertTrue(mcp_access.blocked(p))
                    self.assertIsNone(mcp_http.needs(m, p))

    def test_blocked_areas_block_what_is_added_under_them_too(self):
        for path in ("/api/account", "/api/account/deletion", "/api/account/anything", "/api/mailboxes/{id}/anything", "/api/review/new/thing", "/api/ai/key", "/api/backup/x", "/api/feed/key",
                     "/api/reminders/devices/{id}/x", "/api/review/{id}/images/{id}", "/api/segments/{id}/emails/{id}/images/{id}", "/api/segments/{id}/emails/0/images/1", "/api/segments/{id}/code", "/api/segments/{id}/code/anything", "/api/trips/{id}/emails/clear", "/api/trips/{id}/emails/anything", "/api/mcp-settings/x", "/api/flight-status/{id}/x", "/api/airport-delays", "/api/airport-delays/anything", "/api/import/csv", "/api/loyalty", "/api/loyalty/{id}/reveal", "/api/home", "/api/home/anything",
                     "/api/photos", "/api/photos/{id}", "/api/photos/{id}/undo", "/api/photos/{id}/thumbnail", "/api/photos/review", "/api/photos/trip-covers", "/api/trips/{id}/photos", "/api/trips/{id}/photos/anything",
                     "/api/photo-sources", "/api/photo-sources/{id}", "/api/photo-sources/{id}/sync", "/api/photo-sources/anything",
                     "/api/trips/{id}/photo-sharing", "/api/trips/{id}/photo-exclusions", "/api/trips/{id}/photo-exclusions/{id}/thumbnail", "/api/photo-grants",
                     "/api/photo-grants/anything", "/api/photo-sharing-prefs", "/api/photo-sharing-prefs/{id}", "/api/trips/{id}/driving-routes", "/api/driving-routes", "/api/driving-routes/anything", "/api/map-snapshots", "/api/map-snapshots/anything", "/api/trip-summaries", "/api/trip-summaries/anything"):
            self.assertTrue(mcp_access.blocked(path), path)
        for path in ("/api/flight-status", "/api/trips", "/api/people"):
            self.assertFalse(mcp_access.blocked(path), path)

    def test_a_new_post_or_delete_is_allowed_unless_blocked_so_the_list_above_must_grow(self):
        fake = [("POST", "/api/newthing", None), ("DELETE", "/api/newthing/{id}", None), ("GET", "/api/newthing", None),
                ("POST", "/api/mailboxes/new", None)]
        self.assertEqual(mcp_access.writable_routes(fake), [("POST", "/api/newthing"), ("DELETE", "/api/newthing/{id}")])

    def test_destructive_changes_are_marked(self):
        for m, p in (("DELETE", "/api/trips/{id}"), ("DELETE", "/api/segments/{id}"), ("DELETE", "/api/people/{id}"),
                     ("POST", "/api/trips/{id}/merge"), ("POST", "/api/trips/{id}/split"),
                     ("POST", "/api/people/{id}/claim")):
            self.assertTrue(mcp_access.destructive(m, p), f"{m} {p}")
        for m, p in (("POST", "/api/segments"), ("POST", "/api/segments/{id}"), ("POST", "/api/trips"),
                     ("POST", "/api/distance-unit")):
            self.assertFalse(mcp_access.destructive(m, p), f"{m} {p}")

    def test_only_the_review_routes_made_for_assistants_are_reachable_under_the_review_names(self):
        reachable = {r for r, scopes in self.reachable().items() if scopes}
        mine = {r for r in reachable if "/review" in r}
        self.assertEqual(mine, {r for r in READS + MAIL_READS + CHANGES if "/assistant/review" in r})
        for route in BLOCKED:
            if " /api/review" in route:
                self.assertNotIn(route, reachable)

    def test_the_email_routes_need_the_mail_scope_and_nothing_else_does(self):
        self.assertEqual({r for r, scopes in self.reachable().items() if scopes and "mail" in scopes}, set(MAIL_READS))
        for pattern in mcp_access.MAIL_READABLE:
            self.assertNotIn(pattern, mcp_access.READABLE)
            self.assertFalse(mcp_access.blocked(pattern))

    def test_dismissing_is_the_only_review_change_marked_destructive(self):
        for m, p in (("POST", "/api/assistant/review/{id}/dismiss"),):
            self.assertTrue(mcp_access.destructive(m, p))
        for m, p in (("POST", "/api/assistant/review/{id}/match"), ("POST", "/api/assistant/review/{id}/create")):
            self.assertFalse(mcp_access.destructive(m, p))

    def test_oauth_and_mcp_are_not_api_routes(self):
        for _m, p, *_ in ROUTES:
            self.assertFalse(p.startswith(("/mcp", "/oauth", "/.well-known")), p)


if __name__ == "__main__":
    unittest.main()
