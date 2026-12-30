package com.anthonypluth.waypoint.core

import java.util.Base64
import org.junit.jupiter.api.Assertions.assertArrayEquals
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertSame
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.params.ParameterizedTest
import org.junit.jupiter.params.provider.CsvSource
import org.junit.jupiter.params.provider.ValueSource

class PageTest {
    private val server = ServerAddress.typed(SERVER)

    private fun read(text: String?, origin: String = SERVER, mainFrame: Boolean = true) = PageMessage.read(text, origin, mainFrame, server)

    private fun refused(path: String, status: String = "401") = """{"type":"unauthorized","status":$status,"path":"$path"}"""

    @ParameterizedTest
    @CsvSource(
        "https://waypoint.example.com/, STAY",
        "https://waypoint.example.com/#trip/3, STAY",
        "https://waypoint.example.com:443/api/photos/1/original, STAY",
        "https://waypoint.example.com/auth/login?next=%2F, SESSION_ENDED",
        "https://waypoint.example.com/auth/signed-out, SESSION_ENDED",
        "https://waypoint.example.com/auth/login-help, STAY",
        "https://waypoint.example.com:8443/, OUTSIDE",
        "http://waypoint.example.com/, OUTSIDE",
        "https://accounts.google.com/o/oauth2/v2/auth?client_id=x, OUTSIDE",
        "https://waypoint.example.com.evil.example/, OUTSIDE",
        "mailto:someone@example.com, OUTSIDE",
        "tel:+15551234567, OUTSIDE",
        "'geo:0,0?q=airport', OUTSIDE",
        "webcal://example.com/feed, OUTSIDE",
        "prioritypass://, OUTSIDE",
        "intent://scan/#Intent;scheme=zxing;end, REFUSED",
        "javascript:alert(1), REFUSED",
        "file:///data/data/app/files/session, REFUSED",
        "content://com.example/secret, REFUSED",
        "'data:text/html,hello', REFUSED",
        "waypoint://auth?code=x, REFUSED",
        "https://waypoint.example.com@evil.example/, REFUSED",
        "about:blank, REFUSED",
        "'', REFUSED",
    )
    fun `the server's own pages stay and everything else leaves or is refused`(url: String, destination: Destination) {
        assertEquals(destination, LinkPolicy.of(url, server))
    }

    @Test
    fun `a page loads only from the server, and nothing travels unencrypted away from home`() {
        assertTrue(LinkPolicy.loads("$SERVER/", server, page = true))
        assertFalse(LinkPolicy.loads("https://other.example/", server, page = true))
        assertFalse(LinkPolicy.loads("data:text/html,x", server, page = true))
        assertTrue(LinkPolicy.loads("https://cdn.apple-mapkit.com/mk/x/mapkit.js", server, page = false))
        assertTrue(LinkPolicy.loads("data:image/png;base64,x", server, page = false))
        assertFalse(LinkPolicy.loads("http://other.example/x.js", server, page = false))
        assertFalse(LinkPolicy.loads("file:///etc/hosts", server, page = false))
        assertTrue(LinkPolicy.loads("http://nas:8000/app.js", ServerAddress.typed("http://nas:8000"), page = false))
    }

    @ParameterizedTest
    @ValueSource(strings = ["/api/trips", "/api/account", "/api"])
    fun `a refused API call from the server's own page ends the session`(path: String) {
        assertSame(PageMessage.SessionEnded, read(refused(path)))
    }

    @Test
    fun `nothing else ends it`() {
        assertNull(read(refused("/api/trips"), origin = "https://evil.example"))
        assertNull(read(refused("/api/trips"), origin = "http://waypoint.example.com"))
        assertNull(read(refused("/api/trips"), origin = "null"))
        assertNull(read(refused("/api/trips"), mainFrame = false))
        assertNull(read(refused("/api/trips", status = "403")))
        assertNull(read(refused("/api/trips", status = "\"401\"")))
        assertNull(read(refused("/apidocs")))
        assertNull(read(refused("/auth/login")))
        assertNull(read("""{"status":401,"path":"/api/trips"}"""))
        assertNull(read("""{"type":"unauthorized"}"""))
        listOf(null, "", "401", "[]", "not JSON", "{\"type\":{}}").forEach { assertNull(read(it)) }
    }

    @Test
    fun `a picture to save is decoded and given a safe name`() {
        val data = Base64.getEncoder().encodeToString("png".toByteArray())
        val save = read("""{"type":"save","name":"../../waypoint-2026.png","mime":"image/png","data":"$data"}""") as PageMessage.Save
        assertEquals("waypoint-2026.png", save.name)
        assertEquals("image/png", save.mime)
        assertArrayEquals("png".toByteArray(), save.bytes)
        assertNull(read("""{"type":"save","name":"a.png","mime":"image/png","data":"$data"}""", origin = "https://evil.example"))
    }

    @Test
    fun `anything that isn't a picture is refused with an answer`() {
        listOf(
            """{"type":"save","name":"a.apk","mime":"application/vnd.android.package-archive","data":"cG5n"}""",
            """{"type":"save","name":"a.png","mime":"image/png","data":"%%%"}""",
            """{"type":"save","name":"a.png","mime":"image/png","data":""}""",
            """{"type":"save","name":"a.png","mime":"image/png"}""",
        ).forEach { assertSame(PageMessage.BadSave, read(it)) }
        assertSame(PageMessage.BadSave, read("x".repeat(PageMessage.LONGEST + 1)))
        assertEquals("""{"type":"save","outcome":"failed"}""", SaveOutcome.FAILED.reply)
        assertEquals("""{"type":"save","outcome":"cancelled"}""", SaveOutcome.CANCELLED.reply)
    }

    @Test
    fun `the page's script reports through this app's own listener only`() {
        assertTrue(PageMessage.script.contains("window.${PageMessage.LISTENER}.postMessage("))
        assertFalse(PageMessage.script.contains("webkit"))
    }

    @ParameterizedTest
    @CsvSource(
        "'attachment; filename=\"waypoint-2026-12-30.json.gz\"', waypoint-2026-12-30.json.gz",
        "attachment; filename=backup.gz, backup.gz",
        "'attachment; filename=\"../../../evil name?.gz\"', evil name_.gz",
        "'attachment; filename=\"...\"', waypoint-download",
        "attachment, original",
    )
    fun `a download is named by the server, without its folders`(disposition: String, name: String) {
        assertEquals(name, SavedFile.offered(disposition, "$SERVER/api/photos/3/original?size=big"))
        assertEquals("waypoint-download", SavedFile.offered(null, "$SERVER/"))
    }

    @Test
    fun `a download's type is a plain one or none in particular`() {
        assertEquals("application/gzip", SavedFile.mime("application/gzip"))
        assertEquals("text/csv", SavedFile.mime("Text/CSV; charset=utf-8"))
        listOf(null, "", "nonsense", "a/b c").forEach { assertEquals("application/octet-stream", SavedFile.mime(it)) }
    }

    @Test
    fun `the page is left its insets only by a web view that passes them on`() {
        assertTrue(PageInsets.leftToPage("144.0.7559.59"))
        assertTrue(PageInsets.leftToPage("151.0.1"))
        listOf("143.0.7499.192", "", "canary", null).forEach { assertFalse(PageInsets.leftToPage(it)) }
    }

    @Test
    fun `the session cookie is the server's, kept from scripts and sent only over https when the server says so`() {
        val cookie = WebCookie("waypoint_session", "abc-DEF_1", 86_400, true)
        assertEquals("waypoint_session=abc-DEF_1; Path=/; Max-Age=86400; HttpOnly; SameSite=Lax; Secure", cookie.header())
        assertFalse(cookie.copy(secure = false).header().contains("Secure"))
        listOf(cookie.copy(value = "a; Domain=example.com"), cookie.copy(value = "a\r\nb"), cookie.copy(name = ""), cookie.copy(maxAge = 0))
            .forEach { assertThrows(ServerError.NotWaypoint::class.java) { it.header() } }
    }
}
