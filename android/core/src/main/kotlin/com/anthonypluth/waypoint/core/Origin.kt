package com.anthonypluth.waypoint.core

import java.net.Inet6Address
import java.net.InetAddress

data class Origin(val scheme: String, val host: String, val port: Int) {
    override fun toString(): String = if (port == defaultPort(scheme)) "$scheme://$host" else "$scheme://$host:$port"

    val mayTravel: Boolean get() = scheme == "https" || HomeNetwork.covers(host)

    companion object {
        private val SHAPE = Regex("^([A-Za-z]+)://([^/?#\\\\]*)")
        private val AUTHORITY = Regex("^(\\[[0-9A-Fa-f:]+]|[A-Za-z0-9._-]+)(?::([0-9]{0,5}))?$")
        private val NUMBER = Regex("^([0-9]+|0[xX][0-9A-Fa-f]*)$")

        fun of(url: String): Origin? {
            val (scheme, authority) = SHAPE.find(url)?.destructured ?: return null
            return of(scheme.lowercase(), authority)
        }

        internal fun of(scheme: String, authority: String): Origin? {
            val default = defaultPort(scheme) ?: return null
            val (written, digits) = AUTHORITY.find(authority)?.destructured ?: return null
            val port = if (digits.isEmpty()) default else digits.toInt()
            val host = host(written) ?: return null
            return if (port in 1..65535) Origin(scheme, host, port) else null
        }

        private fun defaultPort(scheme: String): Int? = when (scheme) {
            "https" -> 443
            "http" -> 80
            else -> null
        }

        private fun host(written: String): String? {
            if (written.startsWith("[")) return sixth(written.trim('[', ']'))
            val labels = written.lowercase().split(".")
            if (labels.any { it.isEmpty() || it.length > 63 } || written.length > 253) return null
            if (NUMBER.matches(labels.last()) && HomeNetwork.octets(written) == null) return null
            return labels.joinToString(".")
        }

        private fun sixth(literal: String): String? {
            if (!literal.contains(':')) return null
            val address = runCatching { InetAddress.getByName(literal) }.getOrNull() as? Inet6Address ?: return null
            val bytes = address.address
            val groups = List(8) { (bytes[it * 2].toInt() and 0xff shl 8) or (bytes[it * 2 + 1].toInt() and 0xff) }
            val run = longestZeros(groups) ?: return groups.joinToString(":", "[", "]") { it.toString(16) }
            val before = groups.take(run.first).joinToString(":") { it.toString(16) }
            val after = groups.drop(run.last + 1).joinToString(":") { it.toString(16) }
            return "[$before::$after]"
        }

        private fun longestZeros(groups: List<Int>): IntRange? {
            var best: IntRange? = null
            var start = 0
            while (start < groups.size) {
                val end = (start until groups.size).firstOrNull { groups[it] != 0 } ?: groups.size
                if (end - start >= 2 && end - start > (best?.count() ?: 0)) best = start until end
                start = maxOf(end, start) + 1
            }
            return best
        }
    }
}
