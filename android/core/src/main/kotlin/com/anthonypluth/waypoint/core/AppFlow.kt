package com.anthonypluth.waypoint.core

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

sealed interface Screen {
    data object Starting : Screen

    data class Connect(val address: String = "", val working: Boolean = false, val failure: String? = null) : Screen

    data object SignedOut : Screen

    data class Shell(val server: ServerAddress) : Screen

    data class Failed(val why: String) : Screen
}

enum class TabEnd { CLOSED, NO_BROWSER, FAILED }

class AppFlow(private val session: Session, private val scope: CoroutineScope) {
    private val shown = MutableStateFlow<Screen>(Screen.Starting)
    private val pages = Channel<String>(Channel.CONFLATED)
    private var job: Job? = null
    private var started = false
    private var finishing = false
    private var attempt = 0

    val screen: StateFlow<Screen> = shown.asStateFlow()
    val signInPages: Flow<String> = pages.receiveAsFlow()

    fun start() {
        if (started) return
        started = true
        open()
    }

    fun connect(address: String) {
        val now = shown.value
        if (now !is Screen.Connect || now.working || address.isBlank()) return
        attempt++
        shown.value = Screen.Connect(address, working = true)
        replace {
            try {
                when (val beginning = session.begin(address)) {
                    Beginning.Connected -> enter()
                    is Beginning.SignIn -> pages.send(beginning.page)
                }
            } catch (error: ServerError) {
                shown.value = Screen.Connect(address, failure = error.text)
            }
        }
    }

    fun returned(callback: String, fromOwnTab: Boolean) {
        scope.launch {
            val outcome = session.finish(callback) { server ->
                finishing = true
                job?.cancel()
                shown.value = Screen.Connect(server, working = true)
            }
            when (outcome) {
                Finish.Connected -> enter()
                is Finish.Refused -> shown.value = Screen.Connect(outcome.server, failure = outcome.error.text)
                Finish.NotOurs -> {
                    if (fromOwnTab) stopWaiting("the reply didn’t match this sign-in")
                    return@launch
                }
            }
            finishing = false
        }
    }

    fun tabEnded(how: TabEnd) {
        when (how) {
            TabEnd.CLOSED -> {
                val ended = attempt
                scope.launch {
                    delay(GRACE)
                    if (attempt == ended) stopWaiting("you closed the sign-in")
                }
            }
            TabEnd.NO_BROWSER -> stopWaiting("this phone has no web browser to sign in with")
            TabEnd.FAILED -> stopWaiting("the browser couldn’t finish it")
        }
    }

    fun tryAgain() {
        if (shown.value is Screen.Failed) open()
    }

    fun useAnother() {
        if (shown.value is Screen.Failed) leave()
    }

    fun signInAgain() {
        if (shown.value == Screen.SignedOut) shown.value = Screen.Connect()
    }

    fun sessionEnded() {
        if (shown.value is Screen.Shell) leave()
    }

    fun failed(why: String) {
        if (shown.value is Screen.Shell) shown.value = Screen.Failed(why)
    }

    suspend fun foregrounded() {
        if (shown.value !is Screen.Shell || !session.webSessionNeedsRenewal()) return
        val renewal = scope.async { runCatching { session.openWeb() } }
        val outcome = withTimeoutOrNull(PATIENCE) { renewal.await() } ?: return
        if (outcome.exceptionOrNull() is ServerError.SignedOut) sessionEnded()
    }

    private fun open() {
        shown.value = Screen.Starting
        replace {
            scope.launch { session.retryRevocations() }
            when (session.standing()) {
                Standing.UNKNOWN -> shown.value = Screen.Failed(ServerError.Unreadable().text)
                Standing.NOT_CONNECTED -> shown.value = Screen.Connect()
                Standing.CONNECTED -> enter()
            }
        }
    }

    private suspend fun enter() {
        try {
            shown.value = Screen.Shell(session.openWeb())
        } catch (_: ServerError.SignedOut) {
            session.signOut()
            shown.value = Screen.Connect()
        } catch (error: ServerError) {
            shown.value = Screen.Failed(error.text)
        }
    }

    private fun leave() {
        job?.cancel()
        shown.value = Screen.SignedOut
        scope.launch { session.signOut() }
    }

    private fun stopWaiting(why: String) {
        val now = shown.value
        if (!finishing && now is Screen.Connect && now.working) shown.value = Screen.Connect(now.address, failure = ServerError.SignInFailed(why).text)
    }

    private fun replace(work: suspend () -> Unit) {
        job?.cancel()
        job = scope.launch { work() }
    }

    companion object {
        const val GRACE = 1_000L
        const val PATIENCE = 5_000L
    }
}
