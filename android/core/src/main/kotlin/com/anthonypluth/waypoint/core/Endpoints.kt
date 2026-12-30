package com.anthonypluth.waypoint.core

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class Endpoints(
    val issuer: String,
    @SerialName("authorization_endpoint") val authorization: String,
    @SerialName("token_endpoint") val token: String,
    @SerialName("revocation_endpoint") val revocation: String? = null,
) {
    val resource: String get() = resourceOf(issuer)

    fun checkedFor(server: ServerAddress): Endpoints {
        val owned = listOfNotNull(authorization, token, revocation)
        val belongs = ServerAddress.parse(issuer) == server && owned.all { Origin.of(it) == server.origin && !it.contains('#') }
        return if (belongs) this else throw ServerError.NotWaypoint()
    }

    companion object {
        fun resourceOf(issuer: String): String = "$issuer/app"
    }
}
