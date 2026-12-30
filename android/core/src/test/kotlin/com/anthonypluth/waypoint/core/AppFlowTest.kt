package com.anthonypluth.waypoint.core

import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class AppFlowTest {
    private var now = 1_000_000L
    private val key = FakeKey()
    private val blobs = MemoryBlobs()
    private val api = FakeApi { now }
    private val web = FakeWeb()

    private inner class App(test: TestScope) {
        private val scope: CoroutineScope = test.backgroundScope
        val session = Session(api, SessionStore(SealedStore(key, blobs)), web, scope, { now }, StandardTestDispatcher(test.testScheduler))
        val flow = AppFlow(session, scope)
        val screen get() = flow.screen.value
    }

    private val shell = Screen.Shell(ServerAddress.typed(SERVER))

    private fun TestScope.app() = App(this).also {
        it.flow.start()
        settle()
    }

    private fun TestScope.settle() {
        repeat(5) { runCurrent() }
    }

    private fun reply(page: String) =
        "waypoint://auth?" + Forms.encode(listOf("code" to "code", "state" to Forms.decode(page.substringAfter('?'))!!.toMap().getValue("state"), "iss" to SERVER))

    private suspend fun TestScope.connected(): App {
        val app = app()
        app.flow.connect(SERVER)
        settle()
        app.flow.returned(reply(app.flow.signInPages.first()), fromOwnTab = true)
        settle()
        assertEquals(shell, app.screen)
        return app
    }

    @Test
    fun `a first start asks for the address, and signing in opens the shell`() = runTest {
        val app = app()
        assertEquals(Screen.Connect(), app.screen)
        app.flow.connect("  ")
        assertEquals(Screen.Connect(), app.screen)
        app.flow.connect(SERVER)
        assertEquals(Screen.Connect(SERVER, working = true), app.screen)
        settle()
        assertTrue(app.flow.signInPages.first().startsWith("$SERVER/oauth/authorize?"))
        assertEquals(Screen.Connect(SERVER, working = true), app.screen)
    }

    @Test
    fun `a next start opens the shell`() = runTest {
        connected()
        assertEquals(shell, app().screen)
    }

    @Test
    fun `an address that is wrong or doesn't answer keeps what was typed and says why`() = runTest {
        val app = app()
        app.flow.connect("http://waypoint.example.com")
        settle()
        assertEquals("http://waypoint.example.com", (app.screen as Screen.Connect).address)
        assertEquals(ServerError.NotEncrypted().text, (app.screen as Screen.Connect).failure)
        api.down = true
        app.flow.connect(SERVER)
        settle()
        assertEquals(Screen.Connect(SERVER, failure = "Couldn’t reach that address: the server did not answer."), app.screen)
    }

    @Test
    fun `closing the browser says so after a moment, and a late reply still counts`() = runTest {
        val app = app()
        app.flow.connect(SERVER)
        settle()
        val page = app.flow.signInPages.first()
        app.flow.tabEnded(TabEnd.CLOSED)
        settle()
        assertEquals(Screen.Connect(SERVER, working = true), app.screen)
        advanceTimeBy(AppFlow.GRACE + 1)
        settle()
        assertEquals(Screen.Connect(SERVER, failure = "Sign-in didn’t finish: you closed the sign-in."), app.screen)
        app.flow.returned(reply(page), fromOwnTab = false)
        settle()
        assertEquals(shell, app.screen)
    }

    @Test
    fun `a tab that closes because the reply arrived is no failure`() = runTest {
        for (replyFirst in listOf(true, false)) {
            val app = App(this).also { it.flow.start() }
            settle()
            app.flow.connect(SERVER)
            settle()
            val page = app.flow.signInPages.first()
            api.gate = CompletableDeferred()
            if (!replyFirst) app.flow.tabEnded(TabEnd.CLOSED)
            app.flow.returned(reply(page), fromOwnTab = false)
            settle()
            if (replyFirst) app.flow.tabEnded(TabEnd.CLOSED)
            advanceTimeBy(AppFlow.GRACE * 3)
            settle()
            assertEquals(Screen.Connect(SERVER, working = true), app.screen)
            api.gate?.complete(Unit)
            api.gate = null
            settle()
            assertEquals(shell, app.screen)
            app.session.signOut()
        }
    }

    @Test
    fun `a stranger's reply is dropped, and our own tab's wrong one says so`() = runTest {
        val app = app()
        app.flow.returned("waypoint://auth?code=evil&state=evil&iss=$SERVER", fromOwnTab = false)
        settle()
        assertEquals(Screen.Connect(), app.screen)
        app.flow.connect(SERVER)
        settle()
        app.flow.returned("waypoint://auth?code=evil&state=evil&iss=$SERVER", fromOwnTab = false)
        settle()
        assertEquals(Screen.Connect(SERVER, working = true), app.screen)
        app.flow.returned("waypoint://auth?code=evil&state=evil&iss=$SERVER", fromOwnTab = true)
        settle()
        assertEquals(Screen.Connect(SERVER, failure = "Sign-in didn’t finish: the reply didn’t match this sign-in."), app.screen)
        assertFalse(api.calls.any { it.startsWith("exchange") })
    }

    @Test
    fun `a reply that comes when the shell is open changes nothing`() = runTest {
        val app = connected()
        app.flow.returned("waypoint://auth?code=evil&state=evil&iss=$SERVER", fromOwnTab = false)
        app.flow.tabEnded(TabEnd.CLOSED)
        advanceTimeBy(AppFlow.GRACE * 2)
        settle()
        assertEquals(shell, app.screen)
    }

    @Test
    fun `a phone with no browser says so`() = runTest {
        val app = app()
        app.flow.connect(SERVER)
        settle()
        app.flow.tabEnded(TabEnd.NO_BROWSER)
        assertEquals(Screen.Connect(SERVER, failure = "Sign-in didn’t finish: this phone has no web browser to sign in with."), app.screen)
    }

    @Test
    fun `an ended session shows signed out first, clears after, and signing in waits for that`() = runTest {
        val app = connected()
        web.holding = CompletableDeferred()
        app.flow.sessionEnded()
        assertEquals(Screen.SignedOut, app.screen)
        app.flow.signInAgain()
        assertEquals(Screen.Connect(), app.screen)
        app.flow.connect(SERVER)
        settle()
        val page = app.flow.signInPages.first()
        app.flow.returned(reply(page), fromOwnTab = true)
        settle()
        assertEquals(Screen.Connect(SERVER, working = true), app.screen)
        web.holding?.complete(Unit)
        settle()
        assertEquals("clear", web.events[web.events.size - 2])
        assertTrue(web.events.last().startsWith("install for-access2"))
        assertEquals(shell, app.screen)
        assertTrue(api.calls.contains("revoke refresh1"))
    }

    @Test
    fun `a server that is down at the start can be tried again, or left`() = runTest {
        connected()
        api.down = true
        val app = app()
        assertEquals(Screen.Failed("Couldn’t reach that address: the server did not answer."), app.screen)
        api.down = false
        app.flow.tryAgain()
        settle()
        assertEquals(shell, app.screen)
        api.down = true
        val other = app()
        other.flow.useAnother()
        settle()
        assertEquals(Screen.SignedOut, other.screen)
        assertFalse(blobs.held.containsKey("session"))
    }

    @Test
    fun `a sign-in that can't be read offers to try again and is still there`() = runTest {
        connected()
        key.busy = true
        val app = app()
        assertEquals(Screen.Failed("Waypoint can’t read your saved sign-in right now. Try again, or unlock your phone and reopen the app."), app.screen)
        key.busy = false
        app.flow.tryAgain()
        settle()
        assertEquals(shell, app.screen)
    }

    @Test
    fun `a sign-in the server ended leads back to connecting, with nothing left here`() = runTest {
        connected()
        api.ended = true
        val app = app()
        assertEquals(Screen.Connect(), app.screen)
        assertFalse(blobs.held.containsKey("session"))
        assertEquals("clear", web.events.last())
    }

    @Test
    fun `coming back renews the web session only when it is due`() = runTest {
        val app = connected()
        val before = api.calls.size
        app.flow.foregrounded()
        assertEquals(before, api.calls.size)
        now += 50_000_000
        app.flow.foregrounded()
        assertEquals("install for-access2 at $SERVER", web.events.last())
        assertEquals(shell, app.screen)
    }

    @Test
    fun `coming back to a session that ended signs out, and to a silent server waits only so long`() = runTest {
        val app = connected()
        now += 50_000_000
        api.gate = CompletableDeferred()
        val started = testScheduler.currentTime
        app.flow.foregrounded()
        assertEquals(AppFlow.PATIENCE, testScheduler.currentTime - started)
        assertEquals(shell, app.screen)
        api.down = true
        api.gate?.complete(Unit)
        api.gate = null
        settle()
        app.flow.foregrounded()
        assertEquals(shell, app.screen)
        api.down = false
        api.ended = true
        app.flow.foregrounded()
        settle()
        assertEquals(Screen.SignedOut, app.screen)
        assertFalse(blobs.held.containsKey("session"))
    }

    @Test
    fun `a page that can't be shown says why`() = runTest {
        val app = connected()
        app.flow.failed("why")
        assertEquals(Screen.Failed("why"), app.screen)
        app.flow.tryAgain()
        settle()
        assertEquals(shell, app.screen)
    }
}
