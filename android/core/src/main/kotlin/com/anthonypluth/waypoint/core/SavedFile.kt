package com.anthonypluth.waypoint.core

object SavedFile {
    private const val LONGEST = 100
    private val QUOTED = Regex("(?i)(?:^|;)\\s*filename\\s*=\\s*\"([^\"]*)\"")
    private val BARE = Regex("(?i)(?:^|;)\\s*filename\\s*=\\s*([^;\"\\s]+)")
    private val UNSAFE = Regex("[^A-Za-z0-9 ._()-]")
    private val MIME = Regex("^[a-z0-9.+-]+/[a-z0-9.+-]+$")

    fun offered(disposition: String?, url: String): String {
        val named = disposition?.let { (QUOTED.find(it) ?: BARE.find(it))?.groupValues?.get(1) }
        return name(named ?: url.substringBefore('?').substringBefore('#').substringAfterLast('/'), "waypoint-download")
    }

    fun name(asked: String?, otherwise: String): String {
        val clean = asked.orEmpty().substringAfterLast('/').substringAfterLast('\\').replace(UNSAFE, "_").trim(' ', '.').take(LONGEST)
        return clean.ifEmpty { otherwise }
    }

    fun mime(asked: String?): String {
        val clean = asked.orEmpty().substringBefore(';').trim().lowercase()
        return if (MIME.matches(clean)) clean else "application/octet-stream"
    }
}
