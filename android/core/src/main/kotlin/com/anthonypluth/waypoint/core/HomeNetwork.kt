package com.anthonypluth.waypoint.core

object HomeNetwork {
    fun covers(host: String): Boolean {
        if (host.startsWith("[")) return coversSixth(host.trim('[', ']'))
        val four = octets(host)
        if (four != null) return coversFourth(four)
        return !host.contains('.') || host.endsWith(".local") || host.endsWith(".localhost")
    }

    internal fun octets(host: String): List<Int>? {
        val parts = host.split(".")
        if (parts.size != 4) return null
        return parts.map { part ->
            if (part.isEmpty() || part.length > 3 || !part.all { it in '0'..'9' } || (part.length > 1 && part[0] == '0')) return null
            part.toInt().also { if (it > 255) return null }
        }
    }

    private fun coversFourth(octets: List<Int>): Boolean {
        val (a, b) = octets
        return a == 10 || a == 127 || (a == 172 && b in 16..31) || (a == 192 && b == 168) || (a == 169 && b == 254)
    }

    private fun coversSixth(address: String): Boolean {
        if (address == "::1") return true
        val first = address.substringBefore(':').ifEmpty { "0" }.toInt(16)
        return first and 0xfe00 == 0xfc00 || first and 0xffc0 == 0xfe80
    }
}
