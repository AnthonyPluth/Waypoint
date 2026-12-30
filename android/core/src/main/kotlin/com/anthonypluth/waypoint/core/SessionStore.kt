package com.anthonypluth.waypoint.core

import kotlinx.serialization.KSerializer
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json

@Serializable
data class StoredSession(val server: String, val tokens: Tokens?)

@Serializable
data class PendingRevocation(val server: String, val refreshToken: String) {
    override fun toString(): String = "PendingRevocation"
}

class SessionStore(private val sealed: SealedStore) {
    fun session(): Kept<StoredSession> = read(SESSION, StoredSession.serializer())

    fun keep(session: StoredSession): Boolean = write(SESSION, StoredSession.serializer(), session)

    fun forgetSession(): Boolean = sealed.delete(SESSION)

    fun signIn(): Kept<PendingSignIn> = read(SIGN_IN, PendingSignIn.serializer())

    fun keep(signIn: PendingSignIn): Boolean = write(SIGN_IN, PendingSignIn.serializer(), signIn)

    fun forgetSignIn(): Boolean = sealed.delete(SIGN_IN)

    fun revocations(): List<PendingRevocation> = (read(REVOCATIONS, REVOCATION_LIST) as? Kept.Found)?.value.orEmpty()

    fun keep(revocations: List<PendingRevocation>): Boolean =
        if (revocations.isEmpty()) sealed.delete(REVOCATIONS) else write(REVOCATIONS, REVOCATION_LIST, revocations)

    fun startOver() {
        listOf(SESSION, SIGN_IN, REVOCATIONS).forEach(sealed::delete)
        sealed.forgetKey()
    }

    private fun <T> read(name: String, shape: KSerializer<T>): Kept<T> = when (val found = sealed.read(name)) {
        is Kept.Found -> runCatching { JSON.decodeFromString(shape, found.value.toString(Charsets.UTF_8)) }
            .fold({ Kept.Found(it) }, { Kept.Unusable })
        Kept.Missing -> Kept.Missing
        Kept.Unavailable -> Kept.Unavailable
        Kept.Unusable -> Kept.Unusable
    }

    private fun <T> write(name: String, shape: KSerializer<T>, value: T): Boolean =
        sealed.write(name, JSON.encodeToString(shape, value).toByteArray())

    private companion object {
        const val SESSION = "session"
        const val SIGN_IN = "sign-in"
        const val REVOCATIONS = "pending-revocations"
        val JSON = Json { ignoreUnknownKeys = true }
        val REVOCATION_LIST = ListSerializer(PendingRevocation.serializer())
    }
}
