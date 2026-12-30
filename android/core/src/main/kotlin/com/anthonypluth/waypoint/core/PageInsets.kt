package com.anthonypluth.waypoint.core

object PageInsets {
    private const val FIRST_TO_PASS_THEM_ON = 144

    fun leftToPage(webViewVersion: String?): Boolean =
        (webViewVersion?.substringBefore('.')?.toIntOrNull() ?: 0) >= FIRST_TO_PASS_THEM_ON
}
