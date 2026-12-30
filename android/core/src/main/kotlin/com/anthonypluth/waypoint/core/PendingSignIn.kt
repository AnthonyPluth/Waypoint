package com.anthonypluth.waypoint.core

import java.security.MessageDigest
import kotlinx.serialization.Serializable

@Serializable
data class PendingSignIn(
    val server: String,
    val issuer: String,
    val tokenEndpoint: String,
    val state: String,
    val verifier: String,
    val startedAt: Long,
) {
    override fun toString(): String = "PendingSignIn"

    fun expired(now: Long): Boolean = now - startedAt !in 0..LIFETIME

    fun read(callback: String): Callback {
        val query = queryOf(callback) ?: return Callback.NotOurs
        val fields = Forms.decode(query) ?: return Callback.NotOurs
        if (fields.map { it.first }.toSet().size != fields.size) return Callback.NotOurs
        val values = fields.toMap()
        if (!same(values["state"].orEmpty(), state)) return Callback.NotOurs
        if (values["iss"] != issuer) return Callback.Refused(ServerError.SignInFailed("the reply came from a different server"))
        val error = values["error"]
        if (error != null) return Callback.Refused(ServerError.SignInFailed(plain(values["error_description"] ?: error)))
        val code = values["code"].orEmpty()
        return if (code.isEmpty()) Callback.Refused(ServerError.SignInFailed("the reply had no code")) else Callback.Code(code)
    }

    fun page(endpoints: Endpoints): String {
        val asked = Forms.encode(
            listOf(
                "response_type" to "code",
                "client_id" to AppClient.ID,
                "redirect_uri" to AppClient.REDIRECT,
                "scope" to AppClient.SCOPE,
                "resource" to endpoints.resource,
                "state" to state,
                "code_challenge" to Pkce.challenge(verifier),
                "code_challenge_method" to "S256",
            ),
        )
        return endpoints.authorization + (if (endpoints.authorization.contains('?')) "&" else "?") + asked
    }

    companion object {
        const val LIFETIME = 60 * 60 * 1000L
        private const val LONGEST_REASON = 200

        fun begin(server: ServerAddress, endpoints: Endpoints, now: Long): PendingSignIn =
            PendingSignIn(server.toString(), endpoints.issuer, endpoints.token, Pkce.secret(), Pkce.secret(), now)

        private fun queryOf(callback: String): String? {
            val rest = callback.takeIf { it.startsWith(AppClient.REDIRECT) }?.removePrefix(AppClient.REDIRECT) ?: return null
            val query = rest.removePrefix("/")
            return if (query.startsWith("?")) query.drop(1).substringBefore('#') else null
        }

        private fun same(a: String, b: String): Boolean = MessageDigest.isEqual(a.toByteArray(), b.toByteArray())

        internal fun plain(reason: String): String = reason.map { if (it.isISOControl()) ' ' else it }.joinToString("").trim().take(LONGEST_REASON)
    }
}

sealed interface Callback {
    data class Code(val code: String) : Callback

    data class Refused(val error: ServerError) : Callback

    data object NotOurs : Callback
}
