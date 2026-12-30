package com.anthonypluth.waypoint.core

enum class Destination { STAY, SESSION_ENDED, OUTSIDE, REFUSED }

object LinkPolicy {
    private val OTHER_APPS = setOf("mailto", "tel", "geo", "webcal", "prioritypass")
    private val SIGNED_OUT_PAGES = setOf("/auth/login", "/auth/signed-out")

    fun of(url: String, server: ServerAddress): Destination {
        val scheme = url.substringBefore(':', "").lowercase()
        if (scheme in OTHER_APPS) return Destination.OUTSIDE
        val origin = Origin.of(url) ?: return Destination.REFUSED
        return when {
            origin != server.origin -> Destination.OUTSIDE
            pathOf(url).removePrefix(server.path) in SIGNED_OUT_PAGES -> Destination.SESSION_ENDED
            else -> Destination.STAY
        }
    }

    fun loads(url: String, server: ServerAddress, page: Boolean): Boolean {
        val scheme = url.substringBefore(':', "").lowercase()
        if (scheme == "data" || scheme == "blob") return !page
        val origin = Origin.of(url) ?: return false
        return if (page) origin == server.origin else origin.mayTravel
    }

    private fun pathOf(url: String): String = "/" + url.substringAfter("://").substringAfter('/', "").takeWhile { it != '?' && it != '#' }
}
