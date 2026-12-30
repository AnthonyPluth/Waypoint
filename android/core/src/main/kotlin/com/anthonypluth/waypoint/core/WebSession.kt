package com.anthonypluth.waypoint.core

interface WebSession {
    suspend fun install(cookie: WebCookie, server: ServerAddress)

    suspend fun clear()
}

data class WebSessionClock(val from: Long, val until: Long) {
    fun needsRenewal(now: Long): Boolean = now !in from..(from + (until - from) / 2)
}
