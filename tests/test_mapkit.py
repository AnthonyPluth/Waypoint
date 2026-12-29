import base64
import json
import os
import tempfile
import unittest
from unittest import mock

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from tests.privacy import no_leaks
from tests.shared import ServerCase
from waypoint import es256, server
from waypoint.domain import maps
from waypoint.providers import mapkit
from waypoint.server import handler

KEY_ID = "MAPKEY1234"
TEAM_ID = "TEAMID5678"
SITE = "https://waypoint.example.test"
ADDRESS = "https://waypoint.example.test"
PRIVATE = ec.generate_private_key(ec.SECP256R1())


def pem_of(key) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


PEM = pem_of(PRIVATE)


JUNK = "JUNK-FILE-CANARY-0123456789"


def key_line() -> str:
    return PEM.decode().splitlines()[1]


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def parts(token: str) -> tuple[dict, dict, bytes, bytes]:
    head, claims, signature = token.split(".")
    return json.loads(unb64(head)), json.loads(unb64(claims)), unb64(signature), f"{head}.{claims}".encode()


def verifies(token: str, public) -> bool:
    _, _, signature, signed = parts(token)
    try:
        public.verify(encode_dss_signature(int.from_bytes(signature[:32], "big"), int.from_bytes(signature[32:], "big")), signed, ec.ECDSA(hashes.SHA256()))
    except Exception:
        return False
    return True


class Keys(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.path = self.write("AuthKey.p8", PEM)

    def write(self, name: str, data: bytes) -> str:
        path = os.path.join(self.folder, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def configure(self, **changes):
        env = {maps.FLAG_ENV: "on", maps.KEY_FILE_ENV: self.path, maps.KEY_ID_ENV: KEY_ID, maps.TEAM_ID_ENV: TEAM_ID, maps.PUBLIC_URL_ENV: ADDRESS, **changes}
        patch = mock.patch.dict(os.environ, {k: v for k, v in env.items() if v is not None})
        patch.start()
        self.addCleanup(patch.stop)
        for name in {k for k, v in env.items() if v is None}:
            os.environ.pop(name, None)


class SigningTests(Keys):
    def test_a_token_is_an_es256_jwt_with_the_claims_apple_asks_for(self):
        token, expires = mapkit.sign(mapkit.Credentials(PEM, KEY_ID, TEAM_ID), SITE, 1_700_000_000.9)
        header, claims, _, _ = parts(token)
        self.assertEqual(header, {"alg": "ES256", "kid": KEY_ID, "typ": "JWT"})
        self.assertEqual(claims, {"iss": TEAM_ID, "iat": 1_700_000_000, "exp": 1_700_000_000 + 1800, "scope": "mapkit_js", "origin": SITE})
        self.assertEqual(expires, claims["exp"])
        self.assertTrue(verifies(token, PRIVATE.public_key()))
        self.assertFalse(verifies(token, ec.generate_private_key(ec.SECP256R1()).public_key()))

    def test_the_header_and_claims_are_built_in_one_place_and_pinned(self):
        creds = mapkit.Credentials(PEM, KEY_ID, TEAM_ID)
        self.assertEqual(mapkit.header(creds), {"alg": "ES256", "kid": KEY_ID, "typ": "JWT"})
        self.assertEqual(mapkit.claims(creds, SITE, 10, 20), {"iss": TEAM_ID, "iat": 10, "exp": 20, "scope": "mapkit_js", "origin": SITE})
        token, _ = mapkit.sign(creds, SITE, 10.0)
        self.assertEqual(parts(token)[0], mapkit.header(creds))
        self.assertEqual(parts(token)[1], mapkit.claims(creds, SITE, 10, 10 + mapkit.TOKEN_LIFETIME))

    def test_a_token_lives_thirty_minutes(self):
        self.assertEqual(mapkit.TOKEN_LIFETIME, 1800)

    def test_a_key_that_isnt_elliptic_is_refused(self):
        with self.assertRaises(ValueError):
            mapkit.sign(mapkit.Credentials(pem_of(rsa.generate_private_key(65537, 2048)), KEY_ID, TEAM_ID), SITE, 1.0)

    def test_the_shared_signer_matches_what_apns_sends(self):
        token = es256.sign_jwt(PRIVATE, {"alg": "ES256", "kid": KEY_ID}, {"iss": TEAM_ID, "iat": 5})
        self.assertTrue(verifies(token, PRIVATE.public_key()))


class ConfigurationTests(Keys):
    def test_it_is_off_unless_the_flag_and_a_working_key_and_an_address_are_all_there(self):
        self.configure()
        self.assertTrue(maps.enabled())
        for name, changes in {
            "flag off": {maps.FLAG_ENV: "off"}, "flag false": {maps.FLAG_ENV: "false"}, "flag zero": {maps.FLAG_ENV: "0"}, "flag no": {maps.FLAG_ENV: " No "},
            "no key file": {maps.KEY_FILE_ENV: None}, "missing file": {maps.KEY_FILE_ENV: os.path.join(self.folder, "gone.p8")},
            "a folder": {maps.KEY_FILE_ENV: self.folder}, "no key id": {maps.KEY_ID_ENV: None}, "short key id": {maps.KEY_ID_ENV: "ABC"},
            "lowercase key id": {maps.KEY_ID_ENV: "abcdefghij"}, "no team id": {maps.TEAM_ID_ENV: None}, "long team id": {maps.TEAM_ID_ENV: "A" * 11},
            "no public address": {maps.PUBLIC_URL_ENV: None}, "address with no scheme": {maps.PUBLIC_URL_ENV: "waypoint.example.test"},
            "ftp address": {maps.PUBLIC_URL_ENV: "ftp://waypoint.example.test"},
        }.items():
            with self.subTest(name):
                self.configure(**changes)
                self.assertFalse(maps.enabled())
                self.assertIsNone(maps.issue(1.0))
            self.configure()

    def test_the_flag_is_on_unless_it_is_turned_off(self):
        for given in (None, "", "on", "true", "1", "yes", "anything"):
            with self.subTest(given):
                self.configure(**{maps.FLAG_ENV: given})
                self.assertTrue(maps.flag_on())
                self.assertTrue(maps.enabled())
        for given in ("off", "OFF", "false", "0", "no"):
            with self.subTest(given):
                self.configure(**{maps.FLAG_ENV: given})
                self.assertFalse(maps.flag_on())

    def test_with_the_flag_left_on_and_no_key_nothing_is_active(self):
        self.configure(**{maps.FLAG_ENV: None, maps.KEY_FILE_ENV: None, maps.KEY_ID_ENV: None, maps.TEAM_ID_ENV: None})
        self.assertTrue(maps.flag_on())
        self.assertFalse(maps.enabled())
        self.assertIsNone(maps.issue(1.0))

    def test_a_key_file_that_isnt_a_p256_key_is_off(self):
        for name, data in {"garbage": b"not a key", "empty": b"", "rsa": pem_of(rsa.generate_private_key(65537, 2048)),
                           "p384": pem_of(ec.generate_private_key(ec.SECP384R1()))}.items():
            with self.subTest(name):
                self.configure(**{maps.KEY_FILE_ENV: self.write(f"{name}.p8", data)})
                self.assertFalse(maps.enabled())
                self.assertIsNone(maps.issue(1.0))

    def test_a_replaced_key_file_is_read_again(self):
        self.configure()
        self.assertTrue(maps.enabled())
        other = ec.generate_private_key(ec.SECP256R1())
        self.write("AuthKey.p8", pem_of(other))
        os.utime(self.path, ns=(1, 2_000_000_000))
        issued = maps.issue(10.0)
        assert issued
        self.assertTrue(verifies(issued.token, other.public_key()))
        self.assertFalse(verifies(issued.token, PRIVATE.public_key()))

    def signed_by(self, key) -> bool:
        issued = maps.issue(10.0)
        return issued is not None and verifies(issued.token, key.public_key())

    def test_the_keys_text_works_in_place_of_a_file_as_lines_or_as_one_escaped_line(self):
        for name, text in {"lines": PEM.decode(), "trimmed": PEM.decode().strip(), "escaped": PEM.decode().replace("\n", "\\n"),
                           "escaped and trimmed": f" {PEM.decode().strip()} ".replace("\n", "\\n"), "windows lines": PEM.decode().replace("\n", "\r\n")}.items():
            with self.subTest(name):
                self.configure(**{maps.KEY_FILE_ENV: "", maps.KEY_ENV: text})
                self.assertTrue(maps.enabled())
                self.assertTrue(self.signed_by(PRIVATE))

    def test_the_keys_text_wins_over_a_file_and_a_changed_text_or_a_return_to_the_file_is_noticed(self):
        first, second = (ec.generate_private_key(ec.SECP256R1()) for _ in range(2))
        self.configure()
        self.assertTrue(self.signed_by(PRIVATE))
        self.configure(**{maps.KEY_ENV: pem_of(first).decode()})
        self.assertTrue(self.signed_by(first))
        self.configure(**{maps.KEY_ENV: pem_of(second).decode()})
        self.assertTrue(self.signed_by(second))
        self.configure(**{maps.KEY_ENV: "  "})
        self.assertTrue(self.signed_by(PRIVATE))

    def test_a_text_that_isnt_a_p256_key_is_off_even_with_a_working_file(self):
        long = "x" * maps.applekeys.MAX_BYTES
        for name, text in {"garbage": "not a key", "a path": self.path, "rsa": pem_of(rsa.generate_private_key(65537, 2048)).decode(),
                           "p384": pem_of(ec.generate_private_key(ec.SECP384R1())).decode(), "past the size cap": f"{long}\n{PEM.decode()}", "not text": "\udcff\udcfe"}.items():
            with self.subTest(name):
                self.configure(**{maps.KEY_ENV: text})
                self.assertFalse(maps.enabled())
                self.assertIsNone(maps.issue(1.0))

    def test_the_keys_text_needs_its_ids_too(self):
        for name in (maps.KEY_ID_ENV, maps.TEAM_ID_ENV):
            with self.subTest(name):
                self.configure(**{maps.KEY_FILE_ENV: "", maps.KEY_ENV: PEM.decode(), name: ""})
                self.assertFalse(maps.enabled())
                self.configure(**{name: KEY_ID})

    def test_the_origin_is_the_browser_origin_exactly(self):
        for given, want in {
            "https://waypoint.example.test": SITE, "https://waypoint.example.test/": SITE, "https://waypoint.example.test/app/x?y=1#z": SITE,
            "https://waypoint.example.test:443": SITE, "http://waypoint.example.test:80/": "http://waypoint.example.test", "http://192.168.1.5:8080/": "http://192.168.1.5:8080",
            "https://waypoint.example.test:8443": "https://waypoint.example.test:8443", "http://waypoint.example.test:443": "http://waypoint.example.test:443",
            "https://waypoint.example.test:80": "https://waypoint.example.test:80", "HTTPS://Waypoint.Example.TEST": SITE, "https://[::1]:8443/x": "https://[::1]:8443",
            "https://[2001:db8::1]": "https://[2001:db8::1]", "http://[::1]:80": "http://[::1]", "  https://waypoint.example.test  ": SITE,
            "https://user:pass@waypoint.example.test/": SITE, "https://bücher.example": "https://xn--bcher-kva.example", "https://BÜCHER.example:8443/x": "https://xn--bcher-kva.example:8443",
            "https://xn--bcher-kva.example": "https://xn--bcher-kva.example",
        }.items():
            with self.subTest(given):
                self.configure(**{maps.PUBLIC_URL_ENV: given})
                self.assertEqual(maps.origin(), want)

    def test_an_address_that_is_not_an_http_origin_turns_it_off(self):
        for given in ("", "waypoint.example.test", "ftp://waypoint.example.test", "https://", "https://:8443", "https://waypoint.example.test:99999",
                      "https://waypoint.example.test:abc", "https://" + "a" * 64 + ".example", "https://bad..example", "javascript:alert(1)", "//waypoint.example.test"):
            with self.subTest(given):
                self.configure(**{maps.PUBLIC_URL_ENV: given})
                self.assertIsNone(maps.origin())
                self.assertFalse(maps.enabled())
                self.assertIsNone(maps.issue(1.0))

    def test_the_token_carries_the_origin_and_the_script_address(self):
        self.configure()
        issued = maps.issue(1_700_000_000)
        assert issued
        self.assertEqual(parts(issued.token)[1]["origin"], SITE)
        self.assertEqual(issued.script, mapkit.SCRIPT_URL)
        self.assertEqual(mapkit.SCRIPT_URL, "https://cdn.apple-mapkit.com/mk/x/mapkit.js")
        self.assertEqual(issued.expires, 1_700_001_800)


class PolicyTests(Keys):
    def test_the_policy_is_unchanged_unless_it_is_enabled(self):
        plain = handler.content_security_policy("N")
        for name, changes in {"flag off": {maps.FLAG_ENV: "off"}, "no key": {maps.KEY_FILE_ENV: None}, "flag unset and no key": {maps.FLAG_ENV: None, maps.KEY_FILE_ENV: None}}.items():
            with self.subTest(name):
                self.configure(**changes)
                self.assertEqual(handler.content_security_policy("N"), plain)
        self.assertNotIn("apple", plain)
        self.assertNotIn("wasm-unsafe-eval", plain)
        self.assertIn("img-src 'self' data:;", plain)
        self.assertIn("connect-src 'self';", plain)
        self.assertIn("worker-src 'self';", plain)

    def test_the_policy_names_apples_hosts_only_when_enabled(self):
        self.configure()
        csp = handler.content_security_policy("N")
        self.assertIn("script-src 'nonce-N' 'strict-dynamic' 'self' 'wasm-unsafe-eval';", csp)
        self.assertIn("img-src 'self' data: https://*.apple-mapkit.com blob:;", csp)
        self.assertIn("connect-src 'self' https://*.apple-mapkit.com blob:;", csp)
        self.assertIn("worker-src 'self' https://*.apple-mapkit.com blob:;", csp)
        self.assertIn("frame-src 'none';", csp)
        for directive in ("default-src 'self'", "frame-src 'none'", "object-src 'none'", "base-uri 'none'", "frame-ancestors 'none'", "style-src 'self' 'unsafe-inline'"):
            self.assertIn(directive, csp)


class TokenRouteTests(ServerCase, Keys):
    def setUp(self):
        Keys.setUp(self)

    def token(self, path="/api/mapkit/token"):
        return self.req("GET", path)

    def test_it_answers_off_when_the_flag_is_off_even_with_a_key(self):
        self.configure(**{maps.FLAG_ENV: "off"})
        self.assertEqual(self.token(), (200, {"enabled": False}))

    def test_it_answers_off_by_default_when_there_is_no_key(self):
        self.configure(**{maps.FLAG_ENV: None, maps.KEY_FILE_ENV: None, maps.KEY_ID_ENV: None, maps.TEAM_ID_ENV: None})
        self.assertEqual(self.token(), (200, {"enabled": False}))

    def test_it_signs_by_default_when_a_key_is_configured_and_the_flag_is_not_mentioned(self):
        self.configure(**{maps.FLAG_ENV: None})
        status, body = self.token()
        self.assertEqual((status, body["enabled"]), (200, True))

    def test_it_answers_off_when_the_key_is_missing_or_wrong(self):
        for changes in ({maps.KEY_FILE_ENV: None}, {maps.KEY_FILE_ENV: os.path.join(self.folder, "gone.p8")}, {maps.KEY_ID_ENV: "x"},
                        {maps.PUBLIC_URL_ENV: None}, {maps.KEY_FILE_ENV: self.write("junk.p8", b"junk not-a-key")}):
            with self.subTest(changes):
                self.configure(**changes)
                status, body = self.token()
                self.assertEqual((status, body), (200, {"enabled": False}))

    def test_it_signs_a_short_token_for_this_site(self):
        self.configure()
        status, body = self.token()
        self.assertEqual(status, 200)
        self.assertEqual(sorted(body), ["enabled", "expires", "script", "token"])
        self.assertTrue(body["enabled"])
        header, claims, _, _ = parts(body["token"])
        self.assertEqual(sorted(claims), ["exp", "iat", "iss", "origin", "scope"])
        self.assertEqual((header["kid"], claims["iss"], claims["origin"]), (KEY_ID, TEAM_ID, SITE))
        self.assertEqual(claims["exp"] - claims["iat"], 1800)
        self.assertEqual(body["expires"], claims["exp"])
        self.assertEqual(body["script"], mapkit.SCRIPT_URL)
        self.assertTrue(verifies(body["token"], PRIVATE.public_key()))

    def test_the_reply_never_carries_the_key_or_a_trip(self):
        self.configure()
        _, body = self.token("/api/mapkit/token?trip=1&segment=2&near=39.7,-104.9")
        text = json.dumps(body)
        for secret in (key_line(), "PRIVATE KEY", self.path):
            self.assertNotIn(secret, text)
        self.assertEqual(sorted(parts(body["token"])[1]), ["exp", "iat", "iss", "origin", "scope"])

    def test_it_is_not_cached(self):
        self.configure()
        from tests.shared import fetch
        _, headers, _ = fetch(self.base, "GET", "/api/mapkit/token", None, {"X-Waypoint": "1"})
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_the_key_and_the_token_are_never_logged_or_sent_on(self):
        self.configure()
        sealed = "TOKEN.CANARY.0123456789abcdef"
        with no_leaks(self, key_line(), JUNK, sealed, self.path, KEY_ID, TEAM_ID):
            with mock.patch.object(mapkit, "sign", return_value=(sealed, 5)):
                status, body = self.token()
            self.configure(**{maps.KEY_FILE_ENV: self.write("junk.p8", JUNK.encode() + b"\n")})
            self.token()
            self.configure(**{maps.KEY_FILE_ENV: os.path.join(self.folder, "gone.p8")})
            self.token()
        self.assertEqual((status, body["token"]), (200, sealed))

    def test_a_key_given_as_text_is_never_logged_or_sent_on_either(self):
        with no_leaks(self, key_line(), JUNK, KEY_ID, TEAM_ID):
            for text in (PEM.decode(), PEM.decode().replace("\n", "\\n"), JUNK):
                self.configure(**{maps.KEY_FILE_ENV: "", maps.KEY_ENV: text})
                _, body = self.token()
                self.assertNotIn(key_line(), json.dumps(body))

    def test_an_assistant_cant_reach_it(self):
        from waypoint.server import mcp_access, mcp_http
        self.assertTrue(mcp_access.blocked("/api/mapkit/token"))
        self.assertIsNone(mcp_http.needs("GET", "/api/mapkit/token"))

    def test_the_route_is_registered_once_and_only_for_get(self):
        found = [(m, p) for m, p, *_ in server.ROUTES if "mapkit" in p]
        self.assertEqual(found, [("GET", "/api/mapkit/token")])


if __name__ == "__main__":
    unittest.main()
