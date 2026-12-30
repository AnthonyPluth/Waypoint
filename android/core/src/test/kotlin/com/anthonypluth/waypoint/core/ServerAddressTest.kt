package com.anthonypluth.waypoint.core

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.params.ParameterizedTest
import org.junit.jupiter.params.provider.CsvSource
import org.junit.jupiter.params.provider.ValueSource

class ServerAddressTest {
    @ParameterizedTest
    @CsvSource(
        "waypoint.example.com, https://waypoint.example.com",
        "'  https://Waypoint.Example.com/  ', https://waypoint.example.com",
        "https://waypoint.example.com:443, https://waypoint.example.com",
        "HTTPS://waypoint.example.com:8443///, https://waypoint.example.com:8443",
        "https://example.com/travel/, https://example.com/travel",
        "https://waypoint.example.com/#trip/3, https://waypoint.example.com",
        "https://waypoint.example.com/?gmail=ok, https://waypoint.example.com",
        "http://waypoint.local, http://waypoint.local",
        "http://localhost:8000, http://localhost:8000",
        "http://nas:80, http://nas",
        "http://192.168.1.20:8000, http://192.168.1.20:8000",
        "'http://[FD00:0:0:0:0:0:0:1]:8000', 'http://[fd00::1]:8000'",
        "'https://[2001:db8:0:0:1:0:0:1]', 'https://[2001:db8::1:0:0:1]'",
        "https://bücher.example, https://xn--bcher-kva.example",
    )
    fun `what a person types becomes one plain address`(typed: String, address: String) {
        assertEquals(address, ServerAddress.typed(typed).toString())
        assertEquals(address, ServerAddress.saved(address).toString())
    }

    @ParameterizedTest
    @ValueSource(
        strings = [
            "", "   ", "https://", "ftp://waypoint.example.com", "javascript://waypoint.example.com", "https://me@waypoint.example.com",
            "https://me:secret@waypoint.example.com", "https://waypoint.example.com\\@evil.example", "https://way point.example.com",
            "https://waypoint.example.com:0", "https://waypoint.example.com:70000", "https://waypoint.example.com.", "https://waypoint..com",
            "https://waypoint.example.com/../admin", "https://way%70oint.example.com", "http://2130706433", "http://0x7f.0.0.1",
            "http://127.1", "http://010.0.0.1", "http://10.0.0.256", "https://[fe80::1%25eth0]", "https://[::ffff:10.0.0.1]", "https://[nope]",
        ],
    )
    fun `anything else is refused as no web address`(typed: String) {
        assertThrows(ServerError.BadAddress::class.java) { ServerAddress.typed(typed) }
    }

    @ParameterizedTest
    @ValueSource(
        strings = [
            "http://waypoint.example.com", "http://8.8.8.8", "http://172.32.0.1", "http://192.169.0.1", "http://100.64.0.1", "http://[2001:db8::1]",
            "http://local.example.com", "http://192.168.1.20.example.com", "http://waypoint.localdomain",
        ],
    )
    fun `plain http away from home is refused, and says to use https`(typed: String) {
        val refusal = assertThrows(ServerError.NotEncrypted::class.java) { ServerAddress.typed(typed) }
        assertTrue(refusal.text.endsWith("Use https://."))
        assertNull(ServerAddress.saved(typed))
    }

    @ParameterizedTest
    @ValueSource(
        strings = [
            "localhost", "app.localhost", "nas", "waypoint.local", "127.0.0.1", "10.1.2.3", "172.16.0.1", "172.31.255.255", "192.168.0.1",
            "169.254.10.10", "[::1]", "[fd12:3456::1]", "[fe80::1]",
        ],
    )
    fun `home addresses may use plain http`(host: String) {
        assertTrue(HomeNetwork.covers(host))
        assertTrue(Origin("http", host, 80).mayTravel)
    }

    @Test
    fun `an origin is compared by scheme, host and port together`() {
        val origin = Origin.of("https://waypoint.example.com/a?b#c")
        assertEquals(origin, Origin.of("https://WAYPOINT.example.com:443"))
        listOf(
            "http://waypoint.example.com",
            "https://waypoint.example.com:8443",
            "https://waypoint.example.com.evil.example",
            "https://evil.example/https://waypoint.example.com",
            "https://waypoint.example.com@evil.example/",
            "null",
            "",
        ).forEach { assertFalse(origin == Origin.of(it), it) }
        assertEquals("evil.example", Origin.of("https://evil.example\\@waypoint.example.com/")?.host)
    }

    @Test
    fun `a place on the server keeps the server's own path`() {
        assertEquals("https://example.com/travel/api/trips", ServerAddress.typed("example.com/travel").at("api/trips"))
    }
}
