package com.anthonypluth.waypoint.core

import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

enum class Standing { CONNECTED, NOT_CONNECTED, UNKNOWN }

sealed interface Beginning {
    data object Connected : Beginning

    data class SignIn(val page: String) : Beginning
}

sealed interface Finish {
    data object Connected : Finish

    data class Refused(val server: String, val error: ServerError) : Finish

    data object NotOurs : Finish
}

class Session(
    private val api: ServerApi,
    private val store: SessionStore,
    private val web: WebSession,
    private val scope: CoroutineScope,
    private val clock: () -> Long = System::currentTimeMillis,
    private val disk: CoroutineDispatcher = Dispatchers.IO,
) {
    private data class Held(val server: ServerAddress, val tokens: Tokens?)

    private val turn = Mutex()
    private val renewals = SingleFlight<Tokens>(scope)
    private val cookies = SingleFlight<ServerAddress>(scope)
    private var held: Held? = null
    private var loaded = false
    private var era = 0
    private var webSession: WebSessionClock? = null

    suspend fun standing(): Standing = turn.withLock {
        load()
        when {
            !loaded -> Standing.UNKNOWN
            held == null -> Standing.NOT_CONNECTED
            else -> Standing.CONNECTED
        }
    }

    suspend fun begin(typed: String): Beginning {
        val server = ServerAddress.typed(typed)
        if (api.opensWithoutSignIn(server)) {
            take(Held(server, null))
            return Beginning.Connected
        }
        val endpoints = api.endpoints(server)
        val pending = PendingSignIn.begin(server, endpoints, clock())
        if (!onDisk { store.keep(pending) }) throw ServerError.NotStored()
        return Beginning.SignIn(pending.page(endpoints))
    }

    suspend fun finish(callback: String, starting: suspend (String) -> Unit = {}): Finish {
        val (pending, answer) = turn.withLock {
            val pending = (onDisk { store.signIn() } as? Kept.Found)?.value ?: return Finish.NotOurs
            if (pending.expired(clock())) {
                onDisk { store.forgetSignIn() }
                return Finish.NotOurs
            }
            val answer = pending.read(callback)
            if (answer == Callback.NotOurs) return Finish.NotOurs
            if (!onDisk { store.forgetSignIn() }) return Finish.Refused(pending.server, ServerError.NotStored())
            pending to answer
        }
        val server = ServerAddress.saved(pending.server) ?: return Finish.NotOurs
        starting(pending.server)
        return try {
            when (answer) {
                is Callback.Refused -> throw answer.error
                is Callback.Code -> take(Held(server, api.exchange(answer.code, pending)))
                Callback.NotOurs -> return Finish.NotOurs
            }
            Finish.Connected
        } catch (_: ServerError.SignedOut) {
            Finish.Refused(pending.server, ServerError.SignInFailed("the server no longer accepts this sign-in"))
        } catch (error: ServerError) {
            Finish.Refused(pending.server, error)
        }
    }

    suspend fun openWeb(): ServerAddress = cookies.run {
        val (now, started) = turn.withLock {
            load()
            if (!loaded) throw ServerError.Unreadable()
            (held ?: throw ServerError.SignedOut()) to era
        }
        if (now.tokens != null) {
            val token = accessToken()
            val asked = clock()
            val cookie = api.webCookie(now.server, token)
            turn.withLock {
                if (era != started) throw ServerError.SignedOut()
                web.install(cookie, now.server)
                webSession = WebSessionClock(asked, asked + cookie.maxAge * 1000)
            }
        }
        now.server
    }

    suspend fun webSessionNeedsRenewal(): Boolean = turn.withLock {
        held?.tokens != null && webSession?.needsRenewal(clock()) != false
    }

    suspend fun signOut() = withContext(NonCancellable) {
        turn.withLock {
            load()
            val leaving = held
            held = null
            era++
            webSession = null
            onDisk {
                val tokens = leaving?.tokens
                if (!loaded) store.startOver()
                if (tokens != null) queue(PendingRevocation(leaving.server.toString(), tokens.refresh))
                store.forgetSignIn()
                if (!store.forgetSession()) store.startOver()
            }
            loaded = true
            web.clear()
        }
        scope.launch { retryRevocations() }
        Unit
    }

    suspend fun retryRevocations() {
        for (pending in turn.withLock { onDisk { store.revocations() } }) {
            val server = ServerAddress.saved(pending.server)
            val done = server == null || try {
                api.revoke(pending.refreshToken, api.endpoints(server))
            } catch (_: ServerError) {
                false
            }
            if (done) turn.withLock { onDisk { store.keep(store.revocations() - pending) } }
        }
    }

    internal suspend fun accessToken(): String {
        val tokens = turn.withLock { held?.tokens } ?: throw ServerError.SignedOut()
        return if (fresh(tokens)) tokens.access else renewals.run { renew() }.access
    }

    private suspend fun renew(): Tokens {
        val before = turn.withLock { held } ?: throw ServerError.SignedOut()
        val old = before.tokens ?: throw ServerError.SignedOut()
        if (fresh(old)) return old
        val endpoints = api.endpoints(before.server)
        val renewed = api.refresh(old.refresh, endpoints)
        turn.withLock {
            if (held != before) {
                onDisk { queue(PendingRevocation(before.server.toString(), renewed.refresh)) }
                throw ServerError.SignedOut()
            }
            held = before.copy(tokens = renewed)
            onDisk { store.keep(StoredSession(before.server.toString(), renewed)) }
        }
        return renewed
    }

    private fun fresh(tokens: Tokens): Boolean = tokens.expiresAt - clock() > MARGIN

    private suspend fun take(new: Held) = withContext(NonCancellable) { turn.withLock { hold(new) } }

    private suspend fun hold(new: Held) {
        val stored = onDisk {
            store.keep(StoredSession(new.server.toString(), new.tokens)).also { kept ->
                if (!kept && new.tokens != null) queue(PendingRevocation(new.server.toString(), new.tokens.refresh))
                store.forgetSignIn()
            }
        }
        if (!stored) {
            scope.launch { retryRevocations() }
            throw ServerError.NotStored()
        }
        held = new
        era++
        loaded = true
        webSession = null
    }

    private suspend fun load() {
        if (loaded) return
        when (val found = onDisk { store.session() }) {
            is Kept.Found -> held = ServerAddress.saved(found.value.server)?.let { Held(it, found.value.tokens) }
            Kept.Missing -> web.clear()
            Kept.Unavailable -> return
            Kept.Unusable -> {
                onDisk { store.startOver() }
                web.clear()
            }
        }
        loaded = true
    }

    private fun queue(revocation: PendingRevocation) {
        val waiting = store.revocations()
        if (revocation !in waiting) store.keep(waiting + revocation)
    }

    private suspend fun <T> onDisk(work: () -> T): T = withContext(disk) { work() }

    private companion object {
        const val MARGIN = 60_000L
    }
}
