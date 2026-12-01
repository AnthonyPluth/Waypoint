import json
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

from waypoint import oidc, server
from tests.shared import ServerCase, fetch
from waypoint.domain import flightalerts

ROOT = Path(__file__).resolve().parent.parent
OPENAPI = json.loads((ROOT / "docs/openapi.json").read_text())
FEATURE_MAP = json.loads((ROOT / "docs/feature-map.json").read_text())

NOT_JSON = {
    "GET /api/backup": "a .json.gz file to keep",
    "GET /api/mailboxes/callback": "a redirect back to Settings, where Google sends the browser",
    "GET /api/segments/{id}/logo": "a brand's logo, an image",
    "GET /api/loyalty/{id}/logo": "a brand's logo, an image",
    "GET /api/segments/{id}/emails/{id}/images/{id}": "an image kept with an email",
    "GET /api/review/{id}/images/{id}": "an image kept with an email",
    "GET /api/segments/{id}/code": "the picture of a parking booking's gate code, an image",
    "GET /api/photos/{id}/thumbnail": "a photo's thumbnail, streamed from Immich, an image",
    "GET /api/trips/{id}/photo-exclusions/{id}/thumbnail": "the thumbnail of a photo its person removed from a trip, streamed from Immich, an image",
    "GET /api/photos/{id}/preview": "a photo's preview, streamed from Immich, an image",
    "GET /api/photos/{id}/original": "a photo's original, streamed from Immich, an image or a video",
}


def address(pattern: str) -> str:
    return pattern.replace("{id}", urllib.parse.quote("a|1", safe=""))


def every_route():
    return [(m, p) for m, p, *_ in server.ROUTES]


class SignedOutTests(ServerCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        patch = mock.patch.object(oidc, "enabled", return_value=True)
        patch.start()
        cls.addClassCleanup(patch.stop)

    def test_every_route_needs_sign_in(self):
        for method, pattern in every_route():
            with self.subTest(route=f"{method} {pattern}"):
                handler = mock.Mock(side_effect=AssertionError("ran while signed out"))
                with mock.patch.object(server.routes, "dispatch", handler):
                    status, body = self.req(method, address(pattern), None if method == "GET" else {})
                self.assertEqual(status, 401)
                self.assertEqual(body["login"], "/auth/login")
                handler.assert_not_called()


OUTSIDE_THE_TABLE = {
    "POST /hooks/flight-status/{token}": "AeroDataBox's unsigned flight alerts: no sign-in, so the secret address is the credential; "
                                         "a wrong or missing one is the 404 of any unknown page, the body is capped and nothing is logged",
}


class OutsideTheTableTests(ServerCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        patch = mock.patch.object(oidc, "enabled", return_value=True)
        patch.start()
        cls.addClassCleanup(patch.stop)

    def test_a_public_address_is_listed_here_and_is_not_in_the_route_table(self):
        self.assertEqual(sorted(OUTSIDE_THE_TABLE), ["POST /hooks/flight-status/{token}"])
        self.assertEqual([p for _m, p in every_route() if p.startswith("/hooks/")], [])

    def test_a_public_address_without_its_secret_is_a_404_not_a_sign_in_page(self):
        for path in (flightalerts.HOOK_PREFIX + "x" * 40, flightalerts.HOOK_PREFIX, flightalerts.HOOK_PREFIX + "short"):
            with self.subTest(path=path):
                status, _headers, raw = fetch(self.base, "POST", path, b"{}", {"Content-Type": "application/json"}, follow=False)
                self.assertEqual((status, raw), (404, b"Not found"))


class ChangeTests(ServerCase):

    def test_changes_need_the_app_header_and_this_site(self):
        changes = [(m, p) for m, p in every_route() if m != "GET"]
        self.assertTrue(changes)
        for method, pattern in changes:
            for headers in ({"X-Waypoint": "0"}, {"Origin": "https://evil.example"}, {"Sec-Fetch-Site": "cross-site"},
                            {"Origin": "null"}):
                with self.subTest(route=f"{method} {pattern}", headers=headers):
                    handler = mock.Mock(side_effect=AssertionError("ran without the checks"))
                    h = {"X-Waypoint": "1", "Content-Type": "application/json", **headers}
                    with mock.patch.object(server.routes, "dispatch", handler):
                        status, _, _ = fetch(self.base, method, address(pattern), b"{}", h)
                    self.assertEqual(status, 403)
                    handler.assert_not_called()


class ContractTests(unittest.TestCase):
    def test_every_json_route_is_in_the_contract(self):
        typed = {f"{m.upper()} {'/'.join('{id}' if s.startswith('{') else s for s in p.split('/'))}"
                 for p, ops in OPENAPI["paths"].items() for m in ops}
        routes = {f"{m} {p}" for m, p in every_route()}
        self.assertEqual(sorted(routes - typed - set(NOT_JSON)), [],
                         "give these routes' handlers reply types from waypoint/server/contract.py, then `make api-contract`")
        self.assertEqual(sorted(set(NOT_JSON) - routes), [], "NOT_JSON lists a route that's gone")
        self.assertEqual(sorted(set(NOT_JSON) & typed), [], "NOT_JSON lists a route the contract types")


class DocsTests(unittest.TestCase):
    def test_every_route_has_a_docs_page(self):
        missing = [f"{r['method']} {r['path']}" for r in FEATURE_MAP["routes"] if not r["docs"]]
        self.assertEqual(missing, [], "describe these routes' feature in docs/src/content/docs/ and map their area in "
                                      "tools/feature_map.py's AREA_DOCS, then `make feature-map`")


if __name__ == "__main__":
    unittest.main()
