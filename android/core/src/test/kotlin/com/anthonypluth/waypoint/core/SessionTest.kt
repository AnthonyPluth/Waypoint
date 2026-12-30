package com.anthonypluth.waypoint.core

import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertSame
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class SessionTest {
    private var now = 1_000_000L
    private val key = FakeKey()
    private val blobs = MemoryBlobs()
    private val store = SessionStore(SealedStore(key, blobs))
    private val api = FakeApi { now }
    private val web = FakeWeb()

    private fun TestScope.session() = Session(api, store, web, backgroundScope, { now }, StandardTestDispatcher(testScheduler))

    private fun TestScope.settle() = repeat(5) { runCurrent() }

    private suspend fun refused(work: suspend () -> Unit): ServerError {
        try {
            work()
        } catch (error: ServerError) {
            return error
        }
        throw AssertionError("nothing was refused")
    }

    private suspend fun Session.signIn(): Finish {
        val page = (begin(SERVER) as Beginning.SignIn).page
        return finish(reply(page))
    }

    private fun reply(page: String, code: String = "code") =
        "waypoint://auth?" + Forms.encode(listOf("code" to code, "state" to Forms.decode(page.substringAfter('?'))!!.toMap().getValue("state"), "iss" to SERVER))

    @Test
    fun `a first start is not connected`() = runTest {
        assertEquals(Standing.NOT_CONNECTED, session().standing())
        assertEquals(listOf("clear"), web.events)
    }

    @Test
    fun `signing in keeps the tokens sealed, and a new start finds them`() = runTest {
        assertSame(Finish.Connected, session().signIn())
        assertEquals(setOf("session"), blobs.held.keys)
        val again = session()
        assertEquals(Standing.CONNECTED, again.standing())
        assertEquals(SERVER, again.openWeb().toString())
        assertEquals("install for-access1 at $SERVER", web.events.last())
    }

    @Test
    fun `a sign-in survives the app being closed while the browser is open`() = runTest {
        val page = (session().begin(SERVER) as Beginning.SignIn).page
        assertEquals(setOf("sign-in"), blobs.held.keys)
        assertSame(Finish.Connected, session().finish(reply(page)))
    }

    @Test
    fun `a reply counts once, and one that isn't ours changes nothing`() = runTest {
        val session = session()
        val page = (session.begin(SERVER) as Beginning.SignIn).page
        assertSame(Finish.NotOurs, session.finish("waypoint://auth?code=evil&state=guess&iss=$SERVER"))
        assertFalse(api.calls.any { it.startsWith("exchange") })
        val replies = List(3) { async { session.finish(reply(page)) } }.awaitAll()
        assertEquals(1, replies.count { it == Finish.Connected })
        assertEquals(2, replies.count { it == Finish.NotOurs })
        assertEquals(listOf("exchange code"), api.calls.filter { it.startsWith("exchange") })
        assertSame(Finish.NotOurs, session.finish(reply(page)))
    }

    @Test
    fun `an old reply, or one to a sign-in that was started again, is dropped`() = runTest {
        val session = session()
        val first = (session.begin(SERVER) as Beginning.SignIn).page
        val second = (session.begin(SERVER) as Beginning.SignIn).page
        assertSame(Finish.NotOurs, session.finish(reply(first)))
        now += PendingSignIn.LIFETIME + 1
        assertSame(Finish.NotOurs, session.finish(reply(second)))
        assertTrue(blobs.held.isEmpty())
    }

    @Test
    fun `a reply that says no is over, with the reason`() = runTest {
        val session = session()
        val page = (session.begin(SERVER) as Beginning.SignIn).page
        val refusal = session.finish(reply(page).replace("code=code", "error=access_denied")) as Finish.Refused
        assertEquals("Sign-in didn’t finish: access_denied.", refusal.error.text)
        assertEquals(SERVER, refusal.server)
        assertSame(Finish.NotOurs, session.finish(reply(page)))
        api.ended = true
        assertEquals("Sign-in didn’t finish: the server no longer accepts this sign-in.", (session.signIn() as Finish.Refused).error.text)
        assertEquals(Standing.NOT_CONNECTED, session.standing())
    }

    @Test
    fun `a server with no sign-in is kept without tokens or a cookie`() = runTest {
        api.open = true
        val session = session()
        assertSame(Beginning.Connected, session.begin("http://nas:8000"))
        assertEquals("http://nas:8000", session().openWeb().toString())
        assertFalse(session.webSessionNeedsRenewal())
        assertFalse(web.events.any { it.startsWith("install") })
    }

    @Test
    fun `a sign-in the phone can't keep fails, and the server is told to end it`() = runTest {
        val session = session()
        key.busy = true
        assertEquals(ServerError.NotStored::class, refused { session.begin(SERVER) }::class)
        key.busy = false
        val page = (session.begin(SERVER) as Beginning.SignIn).page
        val refusal = session.finish(reply(page)) { key.busy = true } as Finish.Refused
        assertEquals("Waypoint couldn’t save your sign-in on this phone. Try again.", refusal.error.text)
        assertEquals(Standing.NOT_CONNECTED, session.standing())
    }

    @Test
    fun `a store that can't be read yet is unknown, and one that never will be is signed out`() = runTest {
        session().signIn()
        key.busy = true
        val session = session()
        assertEquals(Standing.UNKNOWN, session.standing())
        assertEquals(setOf("session"), blobs.held.keys)
        key.busy = false
        assertEquals(Standing.CONNECTED, session.standing())
        key.kept = null
        web.events.clear()
        assertEquals(Standing.NOT_CONNECTED, session().standing())
        assertTrue(blobs.held.isEmpty())
        assertEquals(listOf("clear"), web.events)
    }

    @Test
    fun `the token is renewed once for everyone who asks, near its end`() = runTest {
        val session = session()
        session.signIn()
        assertEquals("access1", session.accessToken())
        now += api.lifetime - 60_000
        val asked = List(5) { async { session.accessToken() } }.awaitAll()
        assertEquals(List(5) { "access2" }, asked)
        assertEquals(listOf("refresh refresh1"), api.calls.filter { it.startsWith("refresh") })
        assertEquals("access2", session().run {
            openWeb()
            accessToken()
        })
    }

    @Test
    fun `a renewal goes on when the one who asked is gone`() = runTest {
        val session = session()
        session.signIn()
        now += api.lifetime
        api.gate = CompletableDeferred()
        val asking = launch { session.accessToken() }
        runCurrent()
        asking.cancel()
        api.gate?.complete(Unit)
        settle()
        assertEquals("access2", session.accessToken())
        assertEquals(1, api.calls.count { it.startsWith("refresh") })
    }

    @Test
    fun `a renewal that ends after signing out is revoked, not kept`() = runTest {
        val session = session()
        session.signIn()
        now += api.lifetime
        api.gate = CompletableDeferred()
        val asking = async { refused { session.openWeb() } }
        runCurrent()
        val gate = api.gate
        api.gate = null
        session.signOut()
        gate?.complete(Unit)
        assertEquals(ServerError.SignedOut::class, asking.await()::class)
        settle()
        assertFalse(blobs.held.containsKey("session"))
        assertFalse(web.events.any { it.startsWith("install") })
    }

    @Test
    fun `signing out forgets everything here and ends it on the server`() = runTest {
        val session = session()
        session.signIn()
        session.openWeb()
        session.signOut()
        settle()
        assertEquals(Standing.NOT_CONNECTED, session.standing())
        assertTrue(blobs.held.isEmpty())
        assertEquals("clear", web.events.last())
        assertEquals("revoke refresh1", api.calls.last())
        assertEquals(ServerError.SignedOut::class, refused { session.openWeb() }::class)
    }

    @Test
    fun `a server that can't be told is told at a later start`() = runTest {
        val session = session()
        session.signIn()
        api.down = true
        session.signOut()
        settle()
        assertEquals(setOf("pending-revocations"), blobs.held.keys)
        api.down = false
        api.revokes = false
        session().retryRevocations()
        assertEquals(setOf("pending-revocations"), blobs.held.keys)
        api.revokes = true
        session().retryRevocations()
        assertTrue(blobs.held.isEmpty())
        val before = api.calls.size
        session().retryRevocations()
        assertEquals(before, api.calls.size)
    }

    @Test
    fun `leaving a server whose sign-in can't be read still clears this phone`() = runTest {
        session().signIn()
        key.busy = true
        val session = session()
        assertEquals(Standing.UNKNOWN, session.standing())
        session.signOut()
        settle()
        assertEquals(Standing.NOT_CONNECTED, session.standing())
        assertTrue(blobs.held.isEmpty())
        assertEquals(null, key.kept)
    }

    @Test
    fun `the web session is renewed after half its life, or when the clock went back`() = runTest {
        val session = session()
        session.signIn()
        assertTrue(session.webSessionNeedsRenewal())
        session.openWeb()
        assertFalse(session.webSessionNeedsRenewal())
        now += 43_200_000
        assertFalse(session.webSessionNeedsRenewal())
        now += 1
        assertTrue(session.webSessionNeedsRenewal())
        now -= 43_200_002
        assertTrue(session.webSessionNeedsRenewal())
    }

    @Test
    fun `nothing that holds a secret says it when printed`() {
        val secrets = listOf(Tokens("canary", "canary", 1), WebCookie("n", "canary", 1, true), PendingRevocation(SERVER, "canary"), StoredSession(SERVER, Tokens("canary", "canary", 1)))
        secrets.forEach { assertFalse(it.toString().contains("canary")) }
        assertFalse(PendingSignIn(SERVER, SERVER, SERVER, "canary", "canary", 1).toString().contains("canary"))
    }
}
