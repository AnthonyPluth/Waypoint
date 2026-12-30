import base64
import contextlib
import inspect
import json
import os
import secrets
import threading
import time
from unittest import mock

from sqlalchemy import func, insert, select, update

from tests.privacy import no_leaks
from tests.shared import ServerCase, fetch
from tests.test_gmail import GoogleCase
from tests.test_lounge_alerts import Alerts
from tests.test_mail_scan import NOW, ScanCase
from tests.test_photosync import KEY, SOHO, SyncCase, asset
from tests.test_trips import HOTEL, OUT
from waypoint import monitoring, oidc
from waypoint.domain import account, loungealerts, people, reminders, trips
from waypoint.domain.mail import extract, scan, shared
from waypoint.providers import gmail
from waypoint.server import mcp_access, mcp_oauth, routes
from waypoint.server.common import ApiError, _current
from waypoint.storage import backup, db, photo_sources, schema, secretbox
from waypoint.storage.models import (AuthSession, LoyaltyId, Mailbox, OAuthClient, OAuthConsent, OAuthGrant, OAuthToken, Person, Photo, PhotoSource, PushDevice, ReminderPrefs,
                                     ReminderSent, ReviewItem, ScannedMessage, Segment, Setting, StoredMessage, Trip, User)

PATH = "/api/account/deletion"
SOON = {"start_local": "2026-10-01T19:00", "end_local": "2026-10-02T07:10"}


class AccountCase(GoogleCase):
    def setUp(self):
        with db.session() as conn:
            for table in (Trip, Person, OAuthGrant, OAuthConsent, PushDevice, ReminderPrefs):
                conn.execute(table.__table__.delete())
        super().setUp()
        quiet = mock.patch.object(oidc, "discovery", return_value={})
        quiet.start()
        self.addCleanup(quiet.stop)
        with db.session() as conn:
            self.person = {n: people.person_for_sub(conn, f"sub-{n}") for n in self.who}

    def book(self, who, fields, *travelers, **more):
        status, got = self.call(who, "POST", "/api/segments", {**fields, "travelers": [{"person_id": self.person[t]} for t in travelers], **more})
        self.assertEqual(status, 200, got)
        return got

    def preview(self, who="ana"):
        status, got = self.call(who, "GET", PATH)
        self.assertEqual(status, 200, got)
        return got

    def delete(self, who="ana", **over):
        body = {"confirm": True, "snapshot": self.preview(who)["snapshot"], **over}
        return self.call(who, "POST", PATH, body)

    def count(self, table):
        with db.session() as conn:
            return conn.execute(select(func.count()).select_from(table)).scalar()

    def as_ana(self, run):
        _current.user, _current.assistant = {"sub": "sub-ana", "email": "ana@example.com", "name": "Ana"}, False
        try:
            return run()
        finally:
            _current.user, _current.assistant = None, True

    def assertSignedOut(self, method, path, body):
        with self.assertRaises(ApiError) as caught:
            self.as_ana(lambda: routes.dispatch(routes.match(method, path), {}, body))
        self.assertEqual((caught.exception.status, caught.exception.data), (401, {"login": "/auth/login"}))


class RouteTests(AccountCase):
    def test_deleting_the_account_ends_every_session_revokes_google_and_says_where_to_go(self):
        self.connect(refresh="canary-refresh-token")
        both = self.book("ana", OUT, "ana", "ben")
        mine = self.book("ana", {**OUT, **SOON}, "ana")
        phone = self.sign_in("sub-ana", "ana@example.com", "Ana")
        seen = self.preview()
        self.assertEqual({k: v for k, v in seen.items() if k != "snapshot"},
                         {"last_member": False, "deleted_trips": [{"id": mine["trip_id"], "name": seen["deleted_trips"][0]["name"]}],
                          "kept_trips": 1, "deleted_bookings": 0})
        status, headers, raw = fetch(self.base, "POST", PATH, json.dumps({"confirm": True, "snapshot": seen["snapshot"]}).encode(),
                                     {"Content-Type": "application/json", "X-Waypoint": "1", **self.who["ana"]})
        self.assertEqual((status, json.loads(raw)), (200, {"ok": True, "revoked": True, "redirect": "/auth/signed-out"}))
        [cookie] = headers.get_all("Set-Cookie")
        self.assertTrue(cookie.startswith("waypoint_session=;"), cookie)
        self.assertIn("Max-Age=0", cookie)
        self.assertEqual(self.google.revoked, ["canary-refresh-token"])
        for cookies in (self.who["ana"], phone):
            self.assertEqual(self.req("GET", "/api/trips", None, cookies)[0], 401)
        status, listed = self.call("ben", "GET", "/api/trips")
        self.assertEqual((status, [t["id"] for t in listed["trips"]]), (200, [both["trip_id"]]))
        self.assertEqual(listed["trips"][0]["people"], [self.person["ben"]])

    def test_the_reply_names_the_providers_sign_out_page_with_the_sessions_own_token(self):
        with db.session() as conn:
            conn.execute(update(AuthSession).where(AuthSession.sub == "sub-ana").values(id_token=secretbox.encrypt("canary-id-token")))
        with mock.patch.object(oidc, "discovery", return_value={"end_session_endpoint": "https://idp.example.com/end"}):
            status, got = self.delete()
        self.assertEqual(status, 200)
        self.assertTrue(got["redirect"].startswith("https://idp.example.com/end?client_id=waypoint&"), got)
        self.assertTrue(got["redirect"].endswith("&id_token_hint=canary-id-token"), got)

    def test_google_out_of_reach_is_said_and_the_account_is_gone_all_the_same(self):
        self.connect()
        self.google.revoke_status = 503
        status, got = self.delete()
        self.assertEqual((status, got["ok"], got["revoked"]), (200, True, False))
        self.assertEqual((self.count(Mailbox), self.call("ana", "GET", "/api/trips")[0]), (0, 401))

    def test_a_fault_after_the_deletion_is_not_told_as_a_failure(self):
        for broken in ((gmail, "revoke_released"), (oidc, "after_sign_out")):
            with self.subTest(broken=broken[1]):
                self.who["ana"] = self.sign_in("sub-ana", "ana@example.com", "Ana")
                with mock.patch.object(*broken, side_effect=RuntimeError("late")), mock.patch.object(monitoring, "report") as report:
                    status, got = self.delete()
                self.assertEqual((status, got["redirect"], report.call_count), (200, "/auth/signed-out", 1))
                self.assertEqual(self.call("ana", "GET", "/api/trips")[0], 401)

    def test_nothing_is_deleted_without_the_confirmation_of_what_was_shown(self):
        self.book("ana", OUT, "ana")
        snapshot = self.preview()["snapshot"]
        for body, status in (({}, 400), ({"confirm": "true", "snapshot": snapshot}, 400), ({"confirm": 1, "snapshot": snapshot}, 400),
                             ({"confirm": True}, 400), ({"confirm": True, "snapshot": 5}, 400), ({"confirm": True, "snapshot": "x" * 65}, 400),
                             ({"confirm": True, "snapshot": "stale"}, 409)):
            with self.subTest(body=body):
                got = self.call("ana", "POST", PATH, body)
                self.assertEqual(got[0], status, got)
                self.assertTrue(got[1]["error"])
        self.book("ana", {**OUT, **SOON}, "ana")
        self.assertEqual(self.call("ana", "POST", PATH, {"confirm": True, "snapshot": snapshot})[0], 409)
        self.assertEqual((self.count(Trip), self.count(User)), (2, 2))

    def test_a_busy_database_deletes_nothing_and_asks_to_try_again(self):
        trip = self.book("ana", OUT, "ana")["trip_id"]
        with mock.patch.object(account, "LOCK_WAIT", "150ms"), db.session() as busy:
            busy.execute(update(Trip).where(Trip.id == trip).values(name="Being renamed"))
            status, got = self.delete()
        self.assertEqual((status, got["error"]), (503, routes.BUSY))
        self.assertEqual((self.count(Trip), self.call("ana", "GET", "/api/trips")[0]), (1, 200))

    def test_a_session_renewed_by_the_same_request_is_cleared_not_set(self):
        snapshot = self.preview()["snapshot"]
        with mock.patch.object(oidc, "renew_session", return_value=86400):
            _, headers, _ = fetch(self.base, "POST", PATH, json.dumps({"confirm": True, "snapshot": snapshot}).encode(),
                                  {"Content-Type": "application/json", "X-Waypoint": "1", **self.who["ana"]})
        self.assertEqual([c.split(";")[0] for c in headers.get_all("Set-Cookie")], ["waypoint_session="])

    def test_the_assistant_and_the_app_lose_their_access_and_the_other_members_keep_theirs(self):
        tokens = {who: self.token(f"sub-{who}", f"{who}@example.com") for who in ("ana", "ben")}
        self.assertEqual([self.assistant(t) for t in tokens.values()], [200, 200])
        self.assertEqual(self.delete()[0], 200)
        self.assertEqual([self.assistant(t) for t in tokens.values()], [401, 200])
        with db.session() as conn:
            self.assertEqual(conn.execute(select(OAuthGrant.sub)).scalars(), ["sub-ben"])
            [grant] = conn.execute(select(OAuthGrant)).fetchall()
            self.assertIsNone(mcp_oauth.cut_off_reason(conn, grant, time.time()))

    def token(self, sub, email):
        token = "wpa_" + secrets.token_urlsafe(24)
        now = time.time()
        with db.session() as conn:
            conn.execute(insert(OAuthClient).values(id=f"wpc_{sub}", name="An assistant", redirect_uris="[]", auth_method="none", created=now))
            grant = conn.execute(insert(OAuthGrant).values(client_id=f"wpc_{sub}", sub=sub, email=email, scope="read", resource=self.base + "/mcp", created=now)).lastrowid
            conn.execute(insert(OAuthToken).values(token_hash=mcp_oauth._hash(token), kind="access", grant_id=grant, created=now, expires=now + 600))
        self.addCleanup(self.drop_client, f"wpc_{sub}")
        return token

    def drop_client(self, client_id):
        with db.session() as conn:
            conn.execute(OAuthClient.__table__.delete().where(OAuthClient.id == client_id))

    def assistant(self, token):
        call = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        return fetch(self.base, "POST", "/mcp", json.dumps(call).encode(), {"Content-Type": "application/json", "Accept": "application/json",
                                                                            "Authorization": f"Bearer {token}"})[0]

    def test_assistants_can_neither_see_nor_use_it(self):
        self.assertTrue(mcp_access.blocked(PATH))
        self.assertNotIn(PATH, [p for _, p in mcp_access.writable_routes(routes.ROUTES)])

    def test_signing_in_again_starts_an_empty_account(self):
        self.book("ana", OUT, "ana", "ben")
        self.delete()
        self.who["ana"] = self.sign_in("sub-ana", "ana@example.com", "Ana")
        status, got = self.call("ana", "GET", "/api/trips")
        self.assertEqual((status, got["trips"]), (200, []))
        self.assertEqual(self.preview()["kept_trips"], 0)

    def test_private_values_reach_no_log_and_no_database_column(self):
        canaries = ("canary-refresh-token", "CANARY-CODE-7Q2X", "Canary Lodge Hideaway", "CANARY-LOYALTY-8812", "canary-ana-mailbox")
        self.connect(address="canary-ana-mailbox@gmail.example", refresh="canary-refresh-token")
        self.call("ana", "POST", "/api/loyalty", {"person_id": self.person["ana"], "kind": "airline", "program": "Delta SkyMiles", "number": "CANARY-LOYALTY-8812"})
        self.assertEqual(self.count(LoyaltyId), 1)
        self.book("ana", {**HOTEL, "origin": "Canary Lodge Hideaway", "confirmation": "CANARY-CODE-7Q2X"}, "ana")
        with no_leaks(self, *canaries, sent_ok=True), mock.patch.object(monitoring, "log", wraps=monitoring.log) as log:
            self.assertEqual(self.delete()[0], 200)
        self.assertIn("An account was deleted: 1 trip(s) deleted, 0 kept for others.", [c.args[0] for c in log.call_args_list])
        with db.session() as conn:
            for table in schema.metadata.sorted_tables:
                for row in conn.execute(select(table)).fetchall():
                    self.assertEqual([k for k in canaries if k in repr(tuple(row))], [], table.name)

    def test_a_request_under_way_when_the_account_goes_writes_nothing_and_is_told_it_is_signed_out(self):
        self.delete()
        for method, path, body in (("POST", "/api/reminders", {"check_in": True, "day_of": True, "review": True}), ("POST", "/api/feed", {}),
                                   ("POST", "/api/trips", {"name": "Too late"}), ("POST", "/api/mailboxes/connect", {})):
            with self.subTest(path=path):
                self.assertSignedOut(method, path, body)
        self.assertEqual((self.count(ReminderPrefs), self.count(Trip)), (0, 0))

    def test_a_request_that_breaks_because_the_account_went_is_not_reported_as_a_fault(self):
        def gone(_conn, _q, _b):
            raise RuntimeError("a row that isn’t there any more")

        found = routes.match("GET", "/api/trips")
        hit = routes.Match(routes.Route(**{**found.route.__dict__, "fn": gone}), found.params)
        with mock.patch.object(monitoring, "report") as report:
            with self.assertRaises(ApiError) as caught:
                self.as_ana(lambda: routes.dispatch(hit, {}, {}))
            self.assertEqual((caught.exception.status, report.call_count), (500, 1))
            self.delete()
            with self.assertRaises(ApiError) as caught:
                self.as_ana(lambda: routes.dispatch(hit, {}, {}))
            self.assertEqual((caught.exception.status, report.call_count), (401, 1))
            with mock.patch.object(oidc, "has_account", side_effect=RuntimeError("down")), self.assertRaises(ApiError) as caught:
                self.as_ana(lambda: routes.dispatch(hit, {}, {}))
            self.assertEqual(caught.exception.status, 500)

    def test_two_deletions_at_once_leave_one_done_and_one_signed_out(self):
        self.book("ana", OUT, "ana")
        body = {"confirm": True, "snapshot": self.preview()["snapshot"]}
        got, together = [], threading.Barrier(2)

        def press():
            together.wait()
            got.append(self.call("ana", "POST", PATH, body)[0])

        presses = [threading.Thread(target=press) for _ in range(2)]
        for t in presses:
            t.start()
        for t in presses:
            t.join()
        self.assertEqual(sorted(got), [200, 401])
        self.assertEqual((self.count(User), self.count(Trip)), (1, 0))

    def test_two_members_leaving_at_once_never_leave_a_trip_nobody_can_see(self):
        self.book("ana", OUT, "ana", "ben")
        bodies = {who: {"confirm": True, "snapshot": self.preview(who)["snapshot"]} for who in ("ana", "ben")}
        got, together = {}, threading.Barrier(2)

        def press(who):
            together.wait()
            got[who] = self.call(who, "POST", PATH, bodies[who])[0]

        presses = [threading.Thread(target=press, args=(who,)) for who in bodies]
        for t in presses:
            t.start()
        for t in presses:
            t.join()
        self.assertEqual(sorted(got.values()), [200, 409])
        left = next(who for who, status in got.items() if status == 409)
        seen = self.preview(left)
        self.assertEqual((seen["last_member"], len(seen["deleted_trips"])), (True, 1))
        self.assertEqual(self.delete(left)[0], 200)
        self.assertEqual((self.count(User), self.count(Trip), self.count(Person)), (0, 0, 0))

    def test_an_app_session_and_an_approval_for_an_account_that_went_are_refused(self):
        with mock.patch("waypoint.server.handler.Handler._app_user", return_value={"sub": "sub-ana", "email": "ana@example.com", "name": "Ana", "grant_id": None}):
            self.assertEqual(self.req("POST", "/auth/app-session", {})[0], 200)
            self.delete()
            self.assertEqual(self.req("POST", "/auth/app-session", {})[0], 401)
        self.assertEqual(self.count(AuthSession), 1)


class UnderWay(AccountCase):
    def setUp(self):
        super().setUp()
        self.connect()
        self.threads = []
        self.addCleanup(self.finish)

    def backup(self):
        with db.session() as conn:
            return backup.dump(conn)

    def restore(self, who, raw):
        status, _, got = fetch(self.base, "POST", "/api/restore", raw, {"Content-Type": "application/gzip", "X-Waypoint": "1", **self.who[who]})
        return status, json.loads(got)

    def once(self, module, name, then):
        real, done = getattr(module, name), []

        def hooked(*args, **kwargs):
            got = real(*args, **kwargs)
            if not done:
                done.append(1)
                then()
            return got
        return mock.patch.object(module, name, hooked)

    def start(self, work):
        self.threads.append(threading.Thread(target=work))
        self.threads[-1].start()
        return self.threads[-1]

    def finish(self):
        for t in self.threads:
            t.join(30)

    def leftovers(self):
        with db.session() as conn:
            rows = {t.__table__.name: conn.execute(select(func.count()).select_from(t)).scalar() for t in (Mailbox, StoredMessage, ReviewItem, Segment, Trip)}
            rows["users"] = sorted(conn.execute(select(User.sub)).scalars())
        return {k: v for k, v in rows.items() if v}


class OwnSessionTests(UnderWay):
    BODIES = {("POST", "/api/account/deletion"): {"confirm": True, "snapshot": "x"}, ("DELETE", "/api/review/{id}"): None,
              ("POST", "/api/review/{id}/match"): {"entry": 1, "segment_id": 1}, ("POST", "/api/review/{id}/attach"): OUT,
              ("POST", "/api/review/share"): {"kind": "text", "text": "Hotel in Lisbon, no times yet"},
              ("POST", "/api/assistant/review/{id}/match"): {"entry": 1, "segment_id": 1}, ("POST", "/api/assistant/review/{id}/create"): OUT,
              ("POST", "/api/trips/{id}/destination/suggest"): {}}
    UPLOADS = {("POST", "/api/backup/inspect"), ("POST", "/api/restore")}
    LOCKS_IT_FOR_ITSELF = {("POST", "/api/account/deletion")}

    def own(self):
        return {(m, pattern): fn for m, pattern, fn in routes.ROUTES if m != "GET" and getattr(fn, "own_session", False)}

    def test_every_route_that_opens_its_own_session_is_refused_once_the_account_is_gone(self):
        raw = self.backup()
        self.assertEqual(set(self.own()), set(self.BODIES) | self.UPLOADS, "give the new route a body here that reaches its database session")
        self.assertEqual(self.delete()[0], 200)
        left = self.leftovers()
        for method, pattern in self.own():
            with self.subTest(route=f"{method} {pattern}"):
                self.assertSignedOut(method, pattern.replace("{id}", "1"), raw if (method, pattern) in self.UPLOADS else self.BODIES[method, pattern])
        self.assertEqual(self.leftovers(), left)

    def test_they_open_the_session_they_are_given_and_no_other(self):
        for route, fn in self.own().items():
            with self.subTest(route=route):
                self.assertEqual("db.session(" in inspect.getsource(fn), route in self.LOCKS_IT_FOR_ITSELF)

    def test_no_route_waits_for_the_mail_filing_lock_with_a_session_open(self):
        waits = {f"{m} {pattern}" for m, pattern, fn in routes.ROUTES if any(name in inspect.getsource(fn) for name in ("file_into(", "scan.paused("))}
        self.assertEqual(waits, {"POST /api/review/share", "POST /api/account/deletion"})
        self.assertLessEqual(waits, {f"{m} {pattern}" for m, pattern in self.own()})


class RestoreUnderWayTests(UnderWay):
    def test_a_restore_that_finishes_uploading_after_the_deletion_restores_nothing(self):
        raw = self.backup()
        with self.once(backup, "load", lambda: self.assertEqual(self.delete()[0], 200)):
            status, got = self.restore("ana", raw)
        self.assertEqual((status, got.get("login")), (401, "/auth/login"))
        self.assertEqual(self.leftovers(), {"users": ["sub-ben"]})

    def test_a_deletion_waits_for_the_persons_own_restore_and_then_deletes_what_it_brought_back(self):
        self.book("ana", OUT, "ana")
        raw, body, order = self.backup(), {"confirm": True, "snapshot": self.preview()["snapshot"]}, []

        def leave():
            order.append(("deleted", self.call("ana", "POST", PATH, body)[0]))

        def overlap():
            self.start(leave)
            time.sleep(0.4)
            order.append(("restoring", len(order)))

        with self.once(backup, "safety_copy", overlap):
            order.append(("restored", self.restore("ana", raw)[0]))
        self.finish()
        self.assertEqual(order[0], ("restoring", 0))
        self.assertEqual(sorted(order[1:]), [("deleted", 200), ("restored", 200)])
        self.assertEqual(self.leftovers(), {"users": ["sub-ben"]})

    def test_another_members_restore_and_a_deletion_at_once_both_finish(self):
        self.book("ana", OUT, "ana")
        raw, body, got = self.backup(), {"confirm": True, "snapshot": self.preview()["snapshot"]}, {}
        with self.once(backup, "safety_copy", lambda: (self.start(lambda: got.update(ana=self.call("ana", "POST", PATH, body)[0])), time.sleep(0.4))):
            got["ben"] = self.restore("ben", raw)[0]
        self.finish()
        self.assertEqual(got, {"ana": 200, "ben": 200})
        self.assertEqual(self.leftovers(), {"users": ["sub-ben"]})


class ShareUnderWayTests(UnderWay):
    SHARE = "/api/review/share"

    def both(self, patch, before_deleting):
        body, got, started = {"confirm": True, "snapshot": self.preview()["snapshot"]}, {}, time.monotonic()
        with patch:
            self.start(lambda: got.update(share=self.call("ana", "POST", self.SHARE, {"kind": "text", "text": "Hotel in Lisbon, no times yet"})))
            before_deleting()
            got["delete"] = self.call("ana", "POST", PATH, body)
            self.finish()
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(got["delete"][0], 200, got)
        self.assertEqual(self.leftovers(), {"users": ["sub-ben"]})
        return got["share"]

    def test_a_deletion_that_overtakes_a_shared_message_finishes_and_the_message_is_not_filed(self):
        waiting, paused, real_file, real_pause = threading.Event(), threading.Event(), shared.file_into, scan.paused

        def file_into(*args, **kwargs):
            waiting.set()
            paused.wait(5)
            return real_file(*args, **kwargs)

        @contextlib.contextmanager
        def pause():
            with real_pause():
                paused.set()
                time.sleep(0.2)
                yield

        with mock.patch.object(scan, "paused", pause):
            status, got = self.both(mock.patch.object(shared, "file_into", file_into), lambda: self.assertTrue(waiting.wait(5)))
        self.assertEqual((status, got.get("login")), (401, "/auth/login"))

    def test_a_deletion_waits_for_a_shared_message_being_filed_and_takes_it_too(self):
        filing, real = threading.Event(), scan._file

        def slow(*args, **kwargs):
            filing.set()
            time.sleep(0.4)
            return real(*args, **kwargs)

        status, _ = self.both(mock.patch.object(scan, "_file", slow), lambda: self.assertTrue(filing.wait(5)))
        self.assertIn(status, (200, 401))


class NoSignInTests(ServerCase):
    unset = ("OIDC_ISSUER",)

    def test_without_sign_in_there_is_no_account_to_delete(self):
        for method, body in (("GET", None), ("POST", {"confirm": True, "snapshot": "x"})):
            status, got = self.req(method, PATH, body)
            self.assertEqual((status, got["error"]), (409, "There’s no account to delete: Waypoint runs without sign-in here"))


class ScanUnderWayTests(ScanCase):
    def setUp(self):
        super().setUp()
        self.names = ("flight_jsonld", "hotel_jsonld", "no_markup")
        self.put(*self.names)
        trips.add_segment(self.c, self.sam, {**OUT, "travelers": [{"person_id": self.sam.person_id, "name": None}]})
        self.c.commit()

    def go(self):
        with db.session() as conn:
            account.delete_account(conn, "u-jane", account.preview(conn, "u-jane")["snapshot"])

    def once(self, real, when=lambda *a: True):
        done = []

        def hooked(*args, **kwargs):
            got = real(*args, **kwargs)
            if not done and when(*args):
                done.append(1)
                self.go()
            return got
        return hooked

    def leftovers(self):
        return self.read(lambda conn: {t.__tablename__ if hasattr(t, "__tablename__") else t.__name__: conn.execute(select(func.count()).select_from(t)).scalar()
                                       for t in (Mailbox, ReviewItem, ScannedMessage, StoredMessage, Trip, Segment)})

    def test_a_scan_whose_mailbox_goes_stops_quietly_and_files_nothing_more(self):
        places = {"listing": (gmail, "search"), "the headers": (gmail, "fetch_head"), "the message": (gmail, "fetch"), "reading": (extract, "read"),
                  "keeping": (extract, "keep")}
        for where, (module, name) in places.items():
            with self.subTest(where=where):
                with mock.patch.object(module, name, self.once(getattr(module, name))), mock.patch.object(monitoring, "report") as report:
                    got = self.scan()
                self.assertEqual((got.state, got.error), ("not_started", scan.GONE))
                report.assert_not_called()
                self.assertIsNone(scan.notice(self.mailbox))
                self.assertEqual(set(self.leftovers().values()), {0, 1})
                self.assertEqual((self.leftovers()["Trip"], self.leftovers()["Segment"], self.leftovers()["Mailbox"]), (1, 1, 0))
                oidc.remember_user(self.c, "u-jane", "u-jane@example.com", "Jane Doe", None)
                self.c.commit()
                self.mailbox = self.connect("u-jane", "jane@gmail.example", "refresh-jane-1")

    def test_a_shared_message_for_a_mailbox_that_goes_is_not_filed(self):
        raw = {"id": "shared-1", "raw": base64.urlsafe_b64encode(self.google.mail["msg-flight_jsonld"]).decode()}
        message = extract.read(raw)
        with mock.patch.object(extract, "keep", self.once(extract.keep)), mock.patch.object(monitoring, "report") as report:
            self.assertIsNone(scan.file_shared(self.mailbox, "shared-1", raw, message, NOW))
        report.assert_not_called()
        self.assertEqual(self.leftovers()["StoredMessage"], 0)

    def test_a_deletion_waits_for_the_message_being_filed(self):
        self.google.matches[:] = self.google.added[:] = ["msg-no_markup"]
        started, release, order = threading.Event(), threading.Event(), []
        real = scan._file

        def slow(*args, **kwargs):
            started.set()
            release.wait(5)
            got = real(*args, **kwargs)
            order.append("filed")
            return got

        def leave():
            self.go()
            order.append("deleted")

        with mock.patch.object(scan, "_file", slow), mock.patch.object(monitoring, "report") as report:
            reading = threading.Thread(target=self.scan)
            reading.start()
            self.assertTrue(started.wait(10))
            leaving = threading.Thread(target=leave)
            leaving.start()
            time.sleep(0.2)
            self.assertEqual(order, [])
            release.set()
            leaving.join(20)
            reading.join(20)
        self.assertEqual(order[:2], ["filed", "deleted"])
        report.assert_not_called()
        self.assertEqual((self.leftovers()["Trip"], self.leftovers()["Mailbox"], self.leftovers()["ScannedMessage"]), (1, 0, 0))


class PhotoSyncUnderWayTests(SyncCase):
    def test_a_sync_whose_person_goes_stops_and_writes_nothing(self):
        self.lib.items = [asset(n, f"2026-06-02T1{n}:00:00Z", gps=SOHO) for n in range(4)]

        def leave(_asked):
            with db.session() as other:
                if oidc.has_account(other, "u-jane"):
                    account.delete_account(other, "u-jane", account.preview(other, "u-jane")["snapshot"])
        self.lib.on_search = leave
        with no_leaks(self, KEY, sent_ok=True), mock.patch.object(monitoring, "report") as report:
            self.sync()
        report.assert_not_called()
        self.assertEqual(len(self.lib.asked()), 1)
        self.assertIsNone(photo_sources.get(self.c, self.source))
        for table in (Photo, PhotoSource):
            self.assertEqual(self.c.execute(select(func.count()).select_from(table)).scalar(), 0)
        self.assertEqual([k for k in self.c.execute(select(Setting.key)).scalars() if k.startswith("photos_")], [])


class LoungeAlertUnderWayTests(Alerts):
    def test_a_landing_read_while_the_account_goes_sends_and_records_nothing(self):
        self.phone()
        allowed = {"OIDC_ISSUER": "https://idp.example.com", "OIDC_CLIENT_ID": "waypoint", "OIDC_ALLOWED_EMAILS": "u-jane@example.com"}
        with mock.patch.dict(os.environ, allowed), mock.patch.object(reminders, "lapsed", return_value=False), \
                mock.patch.object(oidc, "has_account", return_value=False):
            self.land()
        self.assertEqual(self.pushes(), [])
        self.assertEqual(self.c.execute(select(func.count()).select_from(ReminderSent).where(ReminderSent.kind == loungealerts.KIND)).scalar(), 0)


if __name__ == "__main__":
    import unittest
    unittest.main()
