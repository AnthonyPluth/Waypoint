package com.anthonypluth.waypoint.core

import java.net.IDN

@ConsistentCopyVisibility
data class ServerAddress internal constructor(val origin: Origin, val path: String) {
    override fun toString(): String = "$origin$path"

    fun at(place: String): String = "$this/$place"

    companion object {
        private val SCHEME = Regex("^([A-Za-z][A-Za-z0-9+.-]*)://")
        private val AUTHORITY = Regex("^(.*?)(:[0-9]+)?$")
        private val PATH = Regex("^(/[A-Za-z0-9._~%-]+)*$")

        fun typed(text: String): ServerAddress {
            val address = parse(text.trim()) ?: throw ServerError.BadAddress()
            if (!address.origin.mayTravel) throw ServerError.NotEncrypted()
            return address
        }

        fun saved(text: String): ServerAddress? = parse(text)?.takeIf { it.origin.mayTravel }

        internal fun parse(text: String): ServerAddress? {
            if (text.isEmpty() || text.any { it.isWhitespace() || it.isISOControl() }) return null
            val scheme = SCHEME.find(text)?.groupValues?.get(1)?.lowercase()
            val rest = (if (scheme == null) text else text.substringAfter("://")).takeWhile { it != '?' && it != '#' }
            val authority = rest.takeWhile { it != '/' }
            val path = rest.drop(authority.length).trimEnd('/')
            if (!PATH.matches(path) || path.split("/").any { it == "." || it == ".." }) return null
            val origin = Origin.of(scheme ?: "https", ascii(authority) ?: return null) ?: return null
            return ServerAddress(origin, path)
        }

        private fun ascii(authority: String): String? {
            if (authority.startsWith("[")) return authority
            val (host, port) = AUTHORITY.find(authority)?.destructured ?: return null
            if (host.all { it.code < 128 }) return authority
            return runCatching { IDN.toASCII(host, IDN.USE_STD3_ASCII_RULES) }.getOrNull()?.plus(port)
        }
    }
}
