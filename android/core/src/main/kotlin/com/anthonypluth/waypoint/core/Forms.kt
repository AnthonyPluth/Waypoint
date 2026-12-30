package com.anthonypluth.waypoint.core

import java.net.URLDecoder
import java.net.URLEncoder

internal object Forms {
    fun encode(fields: List<Pair<String, String>>): String =
        fields.joinToString("&") { (name, value) -> "${URLEncoder.encode(name, "UTF-8")}=${URLEncoder.encode(value, "UTF-8")}" }

    fun decode(query: String): List<Pair<String, String>>? = runCatching {
        query.split("&").filter { it.isNotEmpty() }.map {
            URLDecoder.decode(it.substringBefore("="), "UTF-8") to URLDecoder.decode(it.substringAfter("=", ""), "UTF-8")
        }
    }.getOrNull()
}
