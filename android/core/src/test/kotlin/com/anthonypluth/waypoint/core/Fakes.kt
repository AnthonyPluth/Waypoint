package com.anthonypluth.waypoint.core

import java.io.IOException
import java.security.GeneralSecurityException
import java.security.InvalidKeyException
import java.security.ProviderException
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import kotlinx.coroutines.CompletableDeferred

const val SERVER = "https://waypoint.example.com"
val ENDPOINTS = Endpoints(SERVER, "$SERVER/oauth/authorize", "$SERVER/oauth/token", "$SERVER/oauth/revoke")

class FakeKey : SealingKey {
    var kept: SecretKey? = null
    var busy = false
    var invalidated = false

    override fun forSealing(): SecretKey {
        if (busy) throw ProviderException("busy")
        return kept ?: KeyGenerator.getInstance("AES").apply { init(256) }.generateKey().also { kept = it }
    }

    override fun forOpening(): SecretKey? {
        if (busy) throw ProviderException("busy")
        if (invalidated) throw InvalidKeyException("invalidated")
        return kept
    }

    override fun lostFor(error: GeneralSecurityException): Boolean = invalidated

    override fun forget() {
        kept = null
        busy = false
        invalidated = false
    }
}

class MemoryBlobs : Blobs {
    val held = mutableMapOf<String, ByteArray>()
    var broken = false

    override fun read(name: String): ByteArray? = if (broken) throw IOException("disk") else held[name]

    override fun write(name: String, bytes: ByteArray) {
        if (broken) throw IOException("disk")
        held[name] = bytes
    }

    override fun delete(name: String) {
        if (broken) throw IOException("disk")
        held.remove(name)
    }
}

class FakeWeb : WebSession {
    val events = mutableListOf<String>()
    var holding: CompletableDeferred<Unit>? = null

    override suspend fun install(cookie: WebCookie, server: ServerAddress) {
        events += "install ${cookie.value} at $server"
    }

    override suspend fun clear() {
        holding?.await()
        events += "clear"
    }
}

class FakeApi(private val clock: () -> Long) : ServerApi {
    val calls = mutableListOf<String>()
    var open = false
    var down = false
    var ended = false
    var revokes = true
    var lifetime = 3_600_000L
    var cookieAge = 86_400L
    var issued = 0
    var gate: CompletableDeferred<Unit>? = null

    private suspend fun heard(call: String) {
        calls += call
        gate?.await()
        if (down) throw ServerError.NotReachable(Http.SILENT)
    }

    override suspend fun opensWithoutSignIn(server: ServerAddress): Boolean {
        heard("trips $server")
        return open
    }

    override suspend fun endpoints(server: ServerAddress): Endpoints {
        heard("endpoints $server")
        return Endpoints("$server", "$server/oauth/authorize", "$server/oauth/token", "$server/oauth/revoke")
    }

    override suspend fun exchange(code: String, pending: PendingSignIn): Tokens {
        heard("exchange $code")
        if (ended) throw ServerError.SignedOut()
        return next()
    }

    override suspend fun refresh(token: String, endpoints: Endpoints): Tokens {
        heard("refresh $token")
        if (ended) throw ServerError.SignedOut()
        return next()
    }

    override suspend fun webCookie(server: ServerAddress, accessToken: String): WebCookie {
        heard("cookie $accessToken")
        if (ended) throw ServerError.SignedOut()
        return WebCookie("waypoint_session", "for-$accessToken", cookieAge, true)
    }

    override suspend fun revoke(token: String, endpoints: Endpoints): Boolean {
        heard("revoke $token")
        return revokes
    }

    private fun next(): Tokens {
        issued++
        return Tokens("access$issued", "refresh$issued", clock() + lifetime)
    }
}
