package com.anthonypluth.waypoint.core

import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64

object Pkce {
    private const val RANDOM_BYTES = 48
    private val random = SecureRandom()

    fun secret(): String = ByteArray(RANDOM_BYTES).also(random::nextBytes).let(::encode)

    fun challenge(verifier: String): String = encode(MessageDigest.getInstance("SHA-256").digest(verifier.toByteArray(Charsets.US_ASCII)))

    private fun encode(bytes: ByteArray): String = Base64.getUrlEncoder().withoutPadding().encodeToString(bytes)
}
