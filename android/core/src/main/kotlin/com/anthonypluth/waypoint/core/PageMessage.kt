package com.anthonypluth.waypoint.core

import java.util.Base64
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.put

enum class SaveOutcome(val word: String) {
    SAVED("saved"),
    CANCELLED("cancelled"),
    FAILED("failed"),
    ;

    val reply: String
        get() = buildJsonObject {
            put("type", "save")
            put("outcome", word)
        }.toString()
}

sealed interface PageMessage {
    data object SessionEnded : PageMessage

    class Save(val name: String, val mime: String, val bytes: ByteArray) : PageMessage

    data object BadSave : PageMessage

    companion object {
        const val LISTENER = "waypointAndroid"
        const val LONGEST = 32 * 1024 * 1024
        private const val PICTURE = "image/png"

        val script: String by lazy {
            checkNotNull(PageMessage::class.java.getResourceAsStream("/waypoint-page.js")).use { it.readBytes().toString(Charsets.UTF_8) }
        }

        fun read(text: String?, origin: String, mainFrame: Boolean, server: ServerAddress): PageMessage? {
            if (!mainFrame || text == null || Origin.of(origin) != server.origin) return null
            if (text.length > LONGEST) return BadSave
            val fields = runCatching { Json.parseToJsonElement(text) }.getOrNull() as? JsonObject ?: return null
            return when (fields.word("type")) {
                "unauthorized" -> SessionEnded.takeIf { endsSession(fields, server) }
                "save" -> save(fields)
                else -> null
            }
        }

        private fun endsSession(fields: JsonObject, server: ServerAddress): Boolean {
            val path = fields.word("path")?.removePrefix(server.path) ?: return false
            val status = fields["status"] as? JsonPrimitive
            return status?.isString == false && status.intOrNull == 401 && (path == "/api" || path.startsWith("/api/"))
        }

        private fun save(fields: JsonObject): PageMessage {
            val bytes = fields.word("data")?.let { runCatching { Base64.getDecoder().decode(it) }.getOrNull() }
            if (fields.word("mime") != PICTURE || bytes == null || bytes.isEmpty()) return BadSave
            return Save(SavedFile.name(fields.word("name"), "waypoint.png"), PICTURE, bytes)
        }

        private fun JsonObject.word(name: String): String? = (this[name] as? JsonPrimitive)?.takeIf { it.isString }?.content
    }
}
