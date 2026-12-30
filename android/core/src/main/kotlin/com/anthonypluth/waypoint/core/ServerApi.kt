package com.anthonypluth.waypoint.core

import kotlinx.serialization.DeserializationStrategy
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject

private val COOKIE_NAME = Regex("^[A-Za-z0-9_-]+$")
private val COOKIE_VALUE = Regex("^[A-Za-z0-9._~+/=|-]+$")

@Serializable
data class Tokens(val access: String, val refresh: String, val expiresAt: Long) {
    override fun toString(): String = "Tokens"
}

@Serializable
data class WebCookie(val name: String, val value: String, @SerialName("max_age") val maxAge: Long, val secure: Boolean) {
    override fun toString(): String = "WebCookie"

    fun header(): String {
        val sound = COOKIE_NAME.matches(name) && COOKIE_VALUE.matches(value) && maxAge > 0
        if (!sound) throw ServerError.NotWaypoint()
        return "$name=$value; Path=/; Max-Age=$maxAge; HttpOnly; SameSite=Lax" + if (secure) "; Secure" else ""
    }
}

interface ServerApi {
    suspend fun opensWithoutSignIn(server: ServerAddress): Boolean

    suspend fun endpoints(server: ServerAddress): Endpoints

    suspend fun exchange(code: String, pending: PendingSignIn): Tokens

    suspend fun refresh(token: String, endpoints: Endpoints): Tokens

    suspend fun webCookie(server: ServerAddress, accessToken: String): WebCookie

    suspend fun revoke(token: String, endpoints: Endpoints): Boolean
}

class LiveServerApi(private val http: Http, private val clock: () -> Long = System::currentTimeMillis) : ServerApi {
    override suspend fun opensWithoutSignIn(server: ServerAddress): Boolean {
        val reply = http.send(Request(server.at("api/trips"), OWN_HEADER))
        if (reply.status != 200) return false
        val body = runCatching { JSON.parseToJsonElement(reply.text) }.getOrNull()
        return body is JsonArray || body is JsonObject
    }

    override suspend fun endpoints(server: ServerAddress): Endpoints {
        val reply = http.send(Request(server.at(".well-known/oauth-authorization-server"), OWN_HEADER))
        if (reply.status == 404) throw ServerError.NeedsPublicUrl()
        val found = reply.takeIf { it.status == 200 }?.read(Endpoints.serializer()) ?: throw ServerError.NotWaypoint()
        return found.checkedFor(server)
    }

    override suspend fun exchange(code: String, pending: PendingSignIn): Tokens = tokens(
        pending.tokenEndpoint,
        "grant_type" to "authorization_code",
        "code" to code,
        "code_verifier" to pending.verifier,
        "redirect_uri" to AppClient.REDIRECT,
        "client_id" to AppClient.ID,
        "resource" to Endpoints.resourceOf(pending.issuer),
    )

    override suspend fun refresh(token: String, endpoints: Endpoints): Tokens = tokens(
        endpoints.token,
        "grant_type" to "refresh_token",
        "refresh_token" to token,
        "client_id" to AppClient.ID,
        "resource" to endpoints.resource,
    )

    override suspend fun webCookie(server: ServerAddress, accessToken: String): WebCookie {
        val headers = OWN_HEADER + ("Authorization" to "Bearer $accessToken")
        val reply = http.send(Request(server.at("auth/app-session"), headers, post = true))
        if (reply.status == 401 || reply.status == 403) throw ServerError.SignedOut()
        return reply.takeIf { it.status == 200 }?.read(WebCookie.serializer()) ?: throw ServerError.NotWaypoint()
    }

    override suspend fun revoke(token: String, endpoints: Endpoints): Boolean {
        val url = endpoints.revocation ?: return true
        return try {
            http.send(Request(url, form = listOf("token" to token, "client_id" to AppClient.ID))).status in 200..299
        } catch (_: ServerError) {
            false
        }
    }

    private suspend fun tokens(url: String, vararg fields: Pair<String, String>): Tokens {
        val asked = clock()
        val reply = http.send(Request(url, form = fields.toList()))
        val granted = reply.takeIf { it.status == 200 }?.read(TokenReply.serializer())
        if (granted != null) return Tokens(granted.access, granted.refresh, asked + granted.expiresIn * 1000)
        val failure = reply.read(OAuthFailure.serializer())
        if (failure?.error == "invalid_grant") throw ServerError.SignedOut()
        throw ServerError.SignInFailed(failure?.description?.let(PendingSignIn::plain) ?: "the server said ${reply.status}")
    }

    private fun <T> Reply.read(shape: DeserializationStrategy<T>): T? = try {
        JSON.decodeFromString(shape, text)
    } catch (_: SerializationException) {
        null
    } catch (_: IllegalArgumentException) {
        null
    }

    @Serializable
    private class TokenReply(
        @SerialName("access_token") val access: String,
        @SerialName("refresh_token") val refresh: String,
        @SerialName("expires_in") val expiresIn: Long,
    )

    @Serializable
    private class OAuthFailure(val error: String, @SerialName("error_description") val description: String? = null)

    private companion object {
        val JSON = Json { ignoreUnknownKeys = true }
        val OWN_HEADER = mapOf("X-Waypoint" to "1")
    }
}
