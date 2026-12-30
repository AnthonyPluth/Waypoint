package com.anthonypluth.waypoint.core

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNotEquals
import org.junit.jupiter.api.Assertions.assertSame
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.params.ParameterizedTest
import org.junit.jupiter.params.provider.ValueSource

class SignInTest {
    private val pending = PendingSignIn(SERVER, SERVER, "$SERVER/oauth/token", "the state", "the verifier", 1_000)

    private fun callback(vararg fields: Pair<String, String>) = "waypoint://auth?" + Forms.encode(fields.toList())

    private fun refusal(callback: String) = (pending.read(callback) as Callback.Refused).error.text

    @Test
    fun `the challenge is the one RFC 7636 works out`() {
        assertEquals("E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM", Pkce.challenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"))
        assertTrue(Regex("^[A-Za-z0-9_-]{64}$").matches(Pkce.secret()))
        assertNotEquals(Pkce.secret(), Pkce.secret())
    }

    @Test
    fun `the page asks for the app's scope with PKCE and a state, and never holds the verifier`() {
        val begun = PendingSignIn.begin(ServerAddress.typed(SERVER), ENDPOINTS, 5)
        val page = begun.page(ENDPOINTS)
        assertEquals("$SERVER/oauth/authorize", page.substringBefore('?'))
        assertEquals(
            mapOf(
                "response_type" to "code", "client_id" to "wpc_waypoint_android", "redirect_uri" to "waypoint://auth", "scope" to "app",
                "resource" to "$SERVER/app", "state" to begun.state, "code_challenge" to Pkce.challenge(begun.verifier),
                "code_challenge_method" to "S256",
            ),
            Forms.decode(page.substringAfter('?'))?.toMap(),
        )
        assertFalse(page.contains(begun.verifier))
        assertNotEquals(begun.state, begun.verifier)
        assertTrue(begun.page(ENDPOINTS.copy(authorization = "$SERVER/oauth/authorize?a=b")).startsWith("$SERVER/oauth/authorize?a=b&response_type=code"))
    }

    @Test
    fun `a reply with the state, the server and a code gives the code`() {
        assertEquals(Callback.Code("a+b/c="), pending.read(callback("code" to "a+b/c=", "state" to "the state", "iss" to SERVER)))
        assertEquals(Callback.Code("abc"), pending.read("waypoint://auth/?code=abc&state=the+state&iss=https%3A%2F%2Fwaypoint.example.com#x"))
    }

    @Test
    fun `a reply that isn't this sign-in's is not ours, whatever else it says`() {
        listOf(
            callback("code" to "abc", "iss" to SERVER),
            callback("code" to "abc", "state" to "", "iss" to SERVER),
            callback("code" to "abc", "state" to "another", "iss" to SERVER),
            callback("error" to "access_denied", "state" to "another", "iss" to SERVER),
            callback("code" to "abc", "state" to "the state", "state" to "another", "iss" to SERVER),
            callback("code" to "abc", "code" to "def", "state" to "the state", "iss" to SERVER),
            "waypoint://auth?state=%",
            "waypoint://auth",
            "waypoint://authentic?code=abc&state=the+state",
            "waypoint://other?code=abc&state=the+state",
            "https://auth?code=abc&state=the+state",
            "",
        ).forEach { assertSame(Callback.NotOurs, pending.read(it), it) }
    }

    @Test
    fun `a reply from another server, without a code or with an error says why`() {
        assertEquals("Sign-in didn’t finish: the reply came from a different server.", refusal(callback("code" to "abc", "state" to "the state", "iss" to "https://evil.example")))
        assertEquals("Sign-in didn’t finish: the reply came from a different server.", refusal(callback("code" to "abc", "state" to "the state")))
        assertEquals("Sign-in didn’t finish: the reply had no code.", refusal(callback("state" to "the state", "iss" to SERVER)))
        assertEquals("Sign-in didn’t finish: access_denied.", refusal(callback("error" to "access_denied", "state" to "the state", "iss" to SERVER)))
        assertEquals(
            "Sign-in didn’t finish: You said no.",
            refusal(callback("error" to "access_denied", "error_description" to "You\nsaid no.", "state" to "the state", "iss" to SERVER)),
        )
    }

    @Test
    fun `a sign-in lasts an hour, and not when the clock went back`() {
        assertFalse(pending.expired(1_000))
        assertFalse(pending.expired(1_000 + PendingSignIn.LIFETIME))
        assertTrue(pending.expired(1_001 + PendingSignIn.LIFETIME))
        assertTrue(pending.expired(999))
    }

    @Test
    fun `endpoints must be the typed server's own`() {
        val server = ServerAddress.typed(SERVER)
        assertEquals("$SERVER/app", ENDPOINTS.checkedFor(server).resource)
        ENDPOINTS.copy(issuer = "$SERVER/").checkedFor(server)
        ENDPOINTS.copy(revocation = null).checkedFor(server)
    }

    @ParameterizedTest
    @ValueSource(
        strings = [
            "https://evil.example", "http://waypoint.example.com", "https://waypoint.example.com:8443", "https://waypoint.example.com/other",
            "https://waypoint.example.com@evil.example", "waypoint", "",
        ],
    )
    fun `an issuer or endpoint of any other server is refused`(other: String) {
        val server = ServerAddress.typed(SERVER)
        val wrong = mutableListOf(ENDPOINTS.copy(issuer = other))
        if (!other.endsWith("/other")) {
            wrong += listOf(ENDPOINTS.copy(authorization = "$other/x"), ENDPOINTS.copy(token = "$other/x"), ENDPOINTS.copy(revocation = "$other/x"))
        }
        if (other != "waypoint" && other.isNotEmpty()) {
            wrong.forEach { assertThrows(ServerError.NotWaypoint::class.java) { it.checkedFor(server) } }
        } else {
            wrong.drop(1).forEach { assertThrows(ServerError.NotWaypoint::class.java) { it.checkedFor(server) } }
        }
    }
}
