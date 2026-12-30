import os
import time
import unittest
from datetime import date, timedelta
from unittest import mock

from sqlalchemy import delete, select, update

from tests import test_mcp_oauth_http as base
from tests.privacy import no_leaks
from tests.shared import ServerCase
from waypoint import oidc
from waypoint.domain import offline, people, trips
from waypoint.domain.visibility import Viewer
from waypoint.server import mcp_oauth
from waypoint.storage import db
from waypoint.storage.models import AuthSession, OAuthClient, OAuthGrant, Trip, User

APP = {"client_id": mcp_oauth.APP_CLIENT, "redirect_uris": [mcp_oauth.APP_REDIRECT]}
ANDROID = {"client_id": mcp_oauth.ANDROID_CLIENT, "redirect_uris": [mcp_oauth.APP_REDIRECT]}
APP_HEADERS = {"X-Waypoint": "1"}


class AppSignIn(base.SignedInServer):
    app = APP
    names = "iPhone"
    not_named = "Android"

    def setUp(self):
        super().setUp()
        self.clients.append(self.app["client_id"])
        self.session = self.sign_in_as("me@example.com")
        self.app_resource = self.base + "/app"

    def app_page(self, **over):
        return self.authorize(self.app, cookies=self.session, resource=self.app_resource, scope="app", **over)

    def app_tokens(self):
        page = self.app_page()
        self.assertEqual(page.status, 200, page.body)
        back = self.answer(page)
        self.assertEqual(back.status, 302, back.body)
        self.assertTrue(back.location.startswith(mcp_oauth.APP_REDIRECT + "?"), back.location)
        r = self.exchange(self.app, back.query()["code"], redirect_uri=mcp_oauth.APP_REDIRECT)
        self.assertEqual(r.status, 200, r.body)
        return r.json

    def api(self, token, method="GET", path="/api/trips", body=None, headers=None):
        return self.http(method, path, body, {"Authorization": f"Bearer {token}", **(headers or {})})


class SignInFlowTests(AppSignIn):

    def test_the_app_signs_in_with_pkce_and_gets_a_token_for_the_app_resource(self):
        page = self.app_page()
        self.assertEqual(page.status, 200)
        self.assertIn(f"Waypoint for {self.names} wants to connect to Waypoint".encode(), page.body)
        self.assertIn(f"on your {self.names}".encode(), page.body)
        self.assertNotIn(self.not_named.encode(), page.body)
        self.assertIn(b"signed in as <b>me@example.com</b>", page.body)
        self.assertIn("form-action 'self' waypoint:", page.headers["Content-Security-Policy"])
        t = self.app_tokens()
        self.assertEqual(t["scope"], "app")
        self.assertTrue(t["access_token"].startswith("wpa_"))
        refreshed = self.form("/oauth/token", {"grant_type": "refresh_token", "refresh_token": t["refresh_token"],
                                               "client_id": self.app["client_id"]})
        self.assertEqual(refreshed.status, 200, refreshed.body)
        self.assertEqual(refreshed.json["scope"], "app")

    def test_the_scope_is_always_app(self):
        r = self.authorize(self.app, cookies=self.session, resource=self.app_resource, scope="read write")
        self.assertEqual(r.status, 302)
        self.assertEqual(r.query()["error"], "invalid_scope")
        self.assertEqual(r.query()["error_description"], f"Waypoint for {self.names} asks for the app scope only.")
        self.assertTrue(r.location.startswith(mcp_oauth.APP_REDIRECT))
        self.assertEqual(self.authorize(self.app, cookies=self.session, resource=self.app_resource, scope=None).status, 200)

    def test_a_deny_goes_back_to_the_app(self):
        back = self.answer(self.app_page(), decision="deny")
        self.assertEqual(back.status, 302)
        self.assertEqual(back.query()["error"], "access_denied")
        self.assertTrue(back.location.startswith(mcp_oauth.APP_REDIRECT + "?"))

    def test_the_mcp_resource_is_refused_for_the_app(self):
        r = self.authorize(self.app, cookies=self.session, resource=self.resource, scope="app")
        self.assertEqual(r.status, 302)
        self.assertEqual(r.query()["error"], "invalid_target")

    def test_no_other_client_can_use_the_app_redirect(self):
        other = self.client()
        r = self.authorize({**other, "redirect_uris": [mcp_oauth.APP_REDIRECT]}, cookies=self.session)
        self.assertEqual(r.status, 400)
        self.assertEqual(self.register(redirect_uris=[mcp_oauth.APP_REDIRECT]).status, 400)

    def test_the_app_client_is_not_dropped_by_housekeeping_and_is_not_an_assistant_connection(self):
        t = self.app_tokens()
        with db.session() as conn:
            conn.execute(update(OAuthClient).where(OAuthClient.id == self.app["client_id"]).values(created=time.time() - 9 * 86400))
            conn.execute(update(OAuthGrant).where(OAuthGrant.client_id == self.app["client_id"]).values(created=time.time() - 9 * 86400))
            mcp_oauth.housekeeping(conn)
        self.assertEqual(self.mine(select(OAuthClient.id).where(OAuthClient.id == self.app["client_id"])), self.app["client_id"])
        self.assertEqual(self.api(t["access_token"], path="/api/trips").status, 200)
        listed = self.api(t["access_token"], path="/api/mcp-settings").json
        self.assertEqual([c for c in listed["connections"] if c["client"] in mcp_oauth.APP_NAMES.values()], [])


class AndroidSignInFlowTests(SignInFlowTests):
    app = ANDROID
    names = "Android"
    not_named = "iPhone"


class TwoAppsTests(AppSignIn):

    def setUp(self):
        super().setUp()
        self.clients.append(mcp_oauth.ANDROID_CLIENT)

    def code_for(self, app):
        back = self.answer(self.authorize(app, cookies=self.session, resource=self.app_resource, scope="app"))
        self.assertEqual(back.status, 302, back.body)
        return back.query()["code"]

    def tokens_for(self, app):
        r = self.exchange(app, self.code_for(app), redirect_uri=mcp_oauth.APP_REDIRECT)
        self.assertEqual(r.status, 200, r.body)
        return r.json

    def refresh(self, app, token):
        return self.form("/oauth/token", {"grant_type": "refresh_token", "refresh_token": token, "client_id": app["client_id"]})

    def test_neither_app_can_use_a_code_made_for_the_other(self):
        for mine, other in ((APP, ANDROID), (ANDROID, APP)):
            r = self.exchange(other, self.code_for(mine), redirect_uri=mcp_oauth.APP_REDIRECT)
            self.assertEqual((r.status, r.json["error"]), (400, "invalid_grant"))

    def test_neither_app_can_use_or_end_the_others_sign_in(self):
        for mine, other in ((APP, ANDROID), (ANDROID, APP)):
            t = self.tokens_for(mine)
            r = self.refresh(other, t["refresh_token"])
            self.assertEqual((r.status, r.json["error"]), (400, "invalid_grant"))
            self.assertEqual(self.form("/oauth/revoke", {"token": t["refresh_token"], "client_id": other["client_id"]}).status, 200)
            self.assertEqual(self.api(t["access_token"]).status, 200)
            self.assertEqual(self.refresh(mine, t["refresh_token"]).status, 200)

    def test_signing_out_of_one_app_leaves_the_other_signed_in(self):
        iphone, android = self.tokens_for(APP), self.tokens_for(ANDROID)
        self.assertEqual(self.form("/oauth/revoke", {"token": android["refresh_token"], "client_id": mcp_oauth.ANDROID_CLIENT}).status, 200)
        self.assertEqual(self.api(android["access_token"]).status, 401)
        self.assertEqual(self.api(iphone["access_token"]).status, 200)


OTHERS_TRIP = "others-trip-canary-4f81c2"


class OfflineForTheApp(AppSignIn):

    def book(self, sub: str, email: str, name: str, trip_name: str) -> int:
        today = date.today()
        with db.session() as conn:
            oidc.remember_user(conn, sub, email, name, None)
            who = Viewer(people.person_for_sub(conn, sub))
            assert who.person_id is not None
            made = trips.create_trip(conn, who, {"name": trip_name, "start_date": (today + timedelta(days=2)).isoformat(),
                                                 "end_date": (today + timedelta(days=4)).isoformat(), "people": [who.person_id]})
        self.addCleanup(self.drop_trip, made["id"])
        return made["id"]

    def drop_trip(self, trip_id: int) -> None:
        with db.session() as conn:
            conn.execute(delete(Trip).where(Trip.id == trip_id))

    def test_the_app_token_reads_the_offline_copy_with_its_version(self):
        mine = self.book("user-1", "me@example.com", "Me", "Trip " + base.tag())
        token = self.app_tokens()["access_token"]
        r = self.api(token, path="/api/offline")
        self.assertEqual(r.status, 200, r.body)
        self.assertEqual(r.json["version"], offline.VERSION)
        self.assertIn(mine, [c["trip"]["id"] for c in r.json["trips"]])

    def test_only_the_app_token_gets_the_codes_list_a_browser_session_does_not(self):
        mine = self.book("user-1", "me@example.com", "Me", "Trip " + base.tag())
        token = self.app_tokens()["access_token"]
        got = [c for c in self.api(token, path="/api/offline").json["trips"] if c["trip"]["id"] == mine]
        self.assertEqual([c["codes"] for c in got], [[]])
        browser = self.http("GET", "/api/offline", headers={}, cookies=self.session)
        self.assertEqual(browser.status, 200, browser.body)
        self.assertTrue(all("codes" not in c for c in browser.json["trips"]))

    def test_the_android_app_gets_the_browsers_copy_without_the_codes_or_lounges_kept_for_the_iphone(self):
        self.clients.append(mcp_oauth.ANDROID_CLIENT)
        mine = self.book("user-1", "me@example.com", "Me", "Trip " + base.tag())
        back = self.answer(self.authorize(ANDROID, cookies=self.session, resource=self.app_resource, scope="app"))
        token = self.exchange(ANDROID, back.query()["code"], redirect_uri=mcp_oauth.APP_REDIRECT).json["access_token"]
        r = self.api(token, path="/api/offline")
        self.assertEqual(r.status, 200, r.body)
        self.assertIn(mine, [c["trip"]["id"] for c in r.json["trips"]])
        self.assertTrue(all(not {"codes", "lounges", "travelling"} & set(c) for c in r.json["trips"]))

    def test_the_app_sees_only_trips_its_person_may_see_and_nothing_leaks(self):
        self.book("user-1", "me@example.com", "Me", "Trip " + base.tag())
        self.book("other-sub", "other@example.com", "Other", OTHERS_TRIP)
        token = self.app_tokens()["access_token"]
        with no_leaks(self, OTHERS_TRIP):
            r = self.api(token, path="/api/offline")
        self.assertEqual(r.status, 200, r.body)
        self.assertNotIn(OTHERS_TRIP.encode(), r.body)
        self.assertNotIn(b"other@example.com", r.body)

    def test_an_assistant_token_and_a_signed_out_request_are_refused(self):
        assistant = self.tokens(self.client())["access_token"]
        self.assertEqual(self.api(assistant, path="/api/offline").status, 401)
        self.assertEqual(self.http("GET", "/api/offline").status, 401)
        self.assertEqual(self.api("wpa_nonsense", path="/api/offline").status, 401)

    def test_a_revoked_app_grant_no_longer_reads_the_offline_copy(self):
        t = self.app_tokens()
        self.assertEqual(self.api(t["access_token"], path="/api/offline").status, 200)
        r = self.form("/oauth/revoke", {"token": t["refresh_token"], "client_id": mcp_oauth.APP_CLIENT})
        self.assertEqual(r.status, 200)
        self.assertEqual(self.api(t["access_token"], path="/api/offline").status, 401)


class BearerTests(AppSignIn):

    def test_a_signed_out_request_is_still_refused(self):
        self.assertEqual(self.http("GET", "/api/trips").status, 401)
        self.assertEqual(self.api("wpa_nonsense").status, 401)

    def test_the_app_token_works_on_the_api_only(self):
        t = self.app_tokens()["access_token"]
        self.assertEqual(self.api(t).status, 200)
        self.assertEqual(self.api(t, "POST", "/api/people", b"{}", {"Content-Type": "application/json"}).status, 403)
        self.assertEqual(self.rpc(t, "ping").status, 401)
        self.assertEqual(self.http("GET", "/", headers={"Authorization": f"Bearer {t}"}).status, 302)

    def test_an_assistant_token_does_not_open_the_api(self):
        assistant = self.tokens(self.client())["access_token"]
        self.assertEqual(self.api(assistant).status, 401)

    def test_taken_off_the_sign_in_list_ends_the_app(self):
        t = self.app_tokens()
        self.assertEqual(self.api(t["access_token"]).status, 200)
        with mock.patch.dict(os.environ, {"OIDC_ALLOWED_EMAILS": "someone-else@example.com"}):
            self.assertEqual(self.api(t["access_token"]).status, 401)
            r = self.form("/oauth/token", {"grant_type": "refresh_token", "refresh_token": t["refresh_token"],
                                           "client_id": mcp_oauth.APP_CLIENT})
            self.assertEqual((r.status, r.json["error"]), (400, "invalid_grant"))

    def test_a_revoked_grant_ends_the_app(self):
        t = self.app_tokens()
        r = self.form("/oauth/revoke", {"token": t["refresh_token"], "client_id": mcp_oauth.APP_CLIENT})
        self.assertEqual(r.status, 200)
        self.assertEqual(self.api(t["access_token"]).status, 401)


    def test_a_refresh_may_repeat_the_app_scope(self):
        t = self.app_tokens()
        r = self.form("/oauth/token", {"grant_type": "refresh_token", "refresh_token": t["refresh_token"],
                                       "client_id": mcp_oauth.APP_CLIENT, "scope": "app",
                                       "resource": self.app_resource})
        self.assertEqual(r.status, 200, r.body)


class AndroidSessionTests(AppSignIn):
    app = ANDROID

    def test_the_web_session_opens_the_api_and_ends_when_the_app_signs_out(self):
        t = self.app_tokens()
        r = self.api(t["access_token"], "POST", "/auth/app-session", b"", APP_HEADERS)
        self.assertEqual((r.status, r.json["name"], r.json["max_age"]), (200, "waypoint_session", 86400))
        cookie = {"waypoint_session": r.json["value"]}
        self.assertEqual(self.http("GET", "/api/trips", cookies=cookie).status, 200)
        self.assertEqual(self.rpc(t["access_token"], "ping").status, 401)
        self.form("/oauth/revoke", {"token": t["refresh_token"], "client_id": mcp_oauth.ANDROID_CLIENT})
        self.assertEqual(self.http("GET", "/api/trips", cookies=cookie).status, 401)
        self.assertEqual(self.api(t["access_token"]).status, 401)


class AppSessionTests(AppSignIn):

    def test_the_app_gets_a_web_session_for_its_web_view(self):
        t = self.app_tokens()["access_token"]
        r = self.api(t, "POST", "/auth/app-session", b"", APP_HEADERS)
        self.assertEqual(r.status, 200, r.body)
        cookie = r.json
        self.assertEqual(cookie["name"], "waypoint_session")
        self.assertEqual(cookie["max_age"], 86400)
        self.assertEqual(self.http("GET", "/api/trips", cookies={"waypoint_session": cookie["value"]}).status, 200)

    def test_with_groups_the_session_ends_with_the_last_sign_in_window(self):
        t = self.app_tokens()["access_token"]
        groups = {"OIDC_ALLOWED_GROUPS": "household", "WAYPOINT_SESSION_DAYS": "14"}
        with mock.patch.dict(os.environ, groups):
            with db.session() as conn:
                conn.execute(update(User).where(User.sub == "user-1").values(last_seen=time.time() - 13.5 * 86400))
            r = self.api(t, "POST", "/auth/app-session", b"", APP_HEADERS)
        self.assertEqual(r.status, 200, r.body)
        self.assertLessEqual(r.json["max_age"], 12 * 3600 + 5)

    def minted(self):
        t = self.app_tokens()
        cookie = self.api(t["access_token"], "POST", "/auth/app-session", b"", APP_HEADERS).json["value"]
        return t, {"waypoint_session": cookie}

    def test_a_waypoint_token_that_does_not_check_out_is_not_rescued_by_a_session_cookie(self):
        _t, cookie = self.minted()
        for header in ("Bearer wpa_not-a-token", "bearer   wpa_not-a-token"):
            self.assertEqual(self.http("GET", "/api/trips", headers={"Authorization": header}, cookies=cookie).status, 401)

    def test_a_bearer_or_basic_header_that_is_not_waypoints_leaves_the_session_cookie_in_charge(self):
        _t, cookie = self.minted()
        for header in ("Bearer proxy-issued-token", "Basic dTpw"):
            self.assertEqual(self.http("GET", "/api/trips", headers={"Authorization": header}, cookies=cookie).status, 200)

    def test_using_the_session_does_not_stretch_it(self):
        _t, cookie = self.minted()
        with db.session() as conn:
            before = [r[0] for r in conn.execute(select(AuthSession.expires).where(AuthSession.grant_id.is_not(None)))]
        for _ in range(2):
            self.assertEqual(self.http("GET", "/api/trips", cookies=cookie).status, 200)
        with db.session() as conn:
            self.assertEqual([r[0] for r in conn.execute(select(AuthSession.expires).where(AuthSession.grant_id.is_not(None)))], before)

    def test_signing_out_of_the_app_ends_its_web_session(self):
        t, cookie = self.minted()
        self.assertEqual(self.http("GET", "/api/trips", cookies=cookie).status, 200)
        self.form("/oauth/revoke", {"token": t["refresh_token"], "client_id": mcp_oauth.APP_CLIENT})
        self.assertEqual(self.http("GET", "/api/trips", cookies=cookie).status, 401)

    def test_a_revoked_grant_with_a_leftover_session_row_is_refused(self):
        _t, cookie = self.minted()
        with db.session() as conn:
            conn.execute(update(OAuthGrant).where(OAuthGrant.client_id == mcp_oauth.APP_CLIENT).values(revoked=time.time()))
        self.assertEqual(self.http("GET", "/api/trips", cookies=cookie).status, 401)

    def test_a_session_ends_when_the_sign_in_window_it_was_minted_under_lapses(self):
        _t, cookie = self.minted()
        self.assertEqual(self.http("GET", "/api/trips", cookies=cookie).status, 200)
        groups = {"OIDC_ALLOWED_GROUPS": "household", "WAYPOINT_SESSION_DAYS": "14"}
        with mock.patch.dict(os.environ, groups):
            with db.session() as conn:
                conn.execute(update(User).where(User.sub == "user-1").values(last_seen=time.time() - 20 * 86400))
            self.assertEqual(self.http("GET", "/api/trips", cookies=cookie).status, 401)

    def test_it_needs_the_app_header_and_a_valid_app_token(self):
        t = self.app_tokens()["access_token"]
        self.assertEqual(self.api(t, "POST", "/auth/app-session", b"").status, 403)
        self.assertEqual(self.http("POST", "/auth/app-session", b"", APP_HEADERS).status, 401)
        self.assertEqual(self.api("wpa_nonsense", "POST", "/auth/app-session", b"", APP_HEADERS).status, 401)
        assistant = self.tokens(self.client())["access_token"]
        self.assertEqual(self.api(assistant, "POST", "/auth/app-session", b"", APP_HEADERS).status, 401)
        self.assertEqual(self.api(t, "GET", "/auth/app-session").status, 405)


class BehindASignInProxy(ServerCase):
    unset = ("OIDC_ISSUER",)

    def test_a_bearer_header_the_proxy_adds_does_not_stop_the_api(self):
        self.assertEqual(self.req("GET", "/api/trips", headers={"Authorization": "Bearer proxy-issued-token"})[0], 200)


if __name__ == "__main__":
    unittest.main()
