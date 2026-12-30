package com.anthonypluth.waypoint.core

import com.sun.net.httpserver.HttpExchange
import com.sun.net.httpserver.HttpServer
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.Executors
import kotlinx.coroutines.async
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Assertions.fail
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test

class ServerApiTest {
    private data class Heard(val line: String, val body: String, val own: String?, val bearer: String?)

    private val heard = CopyOnWriteArrayList<Heard>()
    private val pool = Executors.newCachedThreadPool()
    private lateinit var listening: HttpServer
    private lateinit var server: ServerAddress
    private val api = LiveServerApi(Http(stepLimit = 2_000, totalLimit = 4_000, pause = 10)) { 1_000 }

    @BeforeEach
    fun listen() {
        listening = HttpServer.create(InetSocketAddress(InetAddress.getLoopbackAddress(), 0), 0)
        listening.executor = pool
        listening.start()
        server = ServerAddress.typed("http://127.0.0.1:${listening.address.port}")
    }

    @AfterEach
    fun stop() {
        listening.stop(0)
        pool.shutdownNow()
    }

    private fun answer(path: String, status: Int, body: String = "", headers: Map<String, String> = emptyMap()) {
        listening.createContext(path) { exchange ->
            note(exchange)
            headers.forEach(exchange.responseHeaders::add)
            val bytes = body.toByteArray()
            exchange.sendResponseHeaders(status, if (bytes.isEmpty()) -1 else bytes.size.toLong())
            exchange.responseBody.use { it.write(bytes) }
        }
    }

    private fun note(exchange: HttpExchange) {
        heard += Heard(
            "${exchange.requestMethod} ${exchange.requestURI}", exchange.requestBody.readBytes().toString(Charsets.UTF_8),
            exchange.requestHeaders.getFirst("X-Waypoint"), exchange.requestHeaders.getFirst("Authorization"),
        )
    }

    private fun metadata(base: String = server.toString()) =
        """{"issuer":"$base","authorization_endpoint":"$base/oauth/authorize","token_endpoint":"$base/oauth/token","revocation_endpoint":"$base/oauth/revoke","scopes_supported":["app"]}"""

    private fun failure(work: suspend () -> Unit): ServerError = runBlocking {
        try {
            work()
        } catch (error: ServerError) {
            return@runBlocking error
        }
        throw AssertionError("nothing was refused")
    }

    private fun endpoints() = Endpoints("$server", "$server/oauth/authorize", "$server/oauth/token", "$server/oauth/revoke")

    @Test
    fun `a server with no sign-in is one that lists its trips to anyone`() = runBlocking {
        answer("/api/trips", 200, "[]")
        assertTrue(api.opensWithoutSignIn(server))
        assertEquals(listOf(Heard("GET /api/trips", "", "1", null)), heard)
    }

    @Test
    fun `any other answer needs a sign-in`() = runBlocking {
        for ((status, body) in listOf(401 to "{}", 200 to "<html>", 200 to "\"hello\"", 302 to "")) {
            heard.clear()
            answer("/api/trips", status, body, mapOf("Location" to "/elsewhere"))
            assertFalse(api.opensWithoutSignIn(server))
            assertEquals(1, heard.size, "a redirect is not followed")
            listening.removeContext("/api/trips")
        }
    }

    @Test
    fun `the endpoints are read and checked`() = runBlocking {
        answer("/.well-known/oauth-authorization-server", 200, metadata())
        assertEquals(endpoints(), api.endpoints(server))
    }

    @Test
    fun `a server that can't sign in apps, isn't Waypoint or names another is refused`() {
        val path = "/.well-known/oauth-authorization-server"
        for ((status, body, refusal) in listOf(
            Triple(404, "{}", ServerError.NeedsPublicUrl::class),
            Triple(200, "<html>", ServerError.NotWaypoint::class),
            Triple(200, "{}", ServerError.NotWaypoint::class),
            Triple(500, "", ServerError.NotWaypoint::class),
            Triple(301, "", ServerError.NotWaypoint::class),
            Triple(200, metadata("https://evil.example"), ServerError.NotWaypoint::class),
        )) {
            answer(path, status, body)
            assertEquals(refusal, failure { api.endpoints(server) }::class)
            listening.removeContext(path)
        }
    }

    @Test
    fun `a code is exchanged with its verifier, and the tokens end when the server says`() = runBlocking {
        answer("/oauth/token", 200, """{"access_token":"a","refresh_token":"r","expires_in":3600,"token_type":"Bearer"}""")
        val pending = PendingSignIn("$server", "$server", "$server/oauth/token", "state", "ver+ifier", 0)
        assertEquals(Tokens("a", "r", 3_601_000), api.exchange("the code", pending))
        val (line, body) = heard.single()
        assertEquals("POST /oauth/token", line)
        assertEquals(
            mapOf(
                "grant_type" to "authorization_code", "code" to "the code", "code_verifier" to "ver+ifier", "redirect_uri" to "waypoint://auth",
                "client_id" to "wpc_waypoint_android", "resource" to "$server/app",
            ),
            Forms.decode(body)?.toMap(),
        )
    }

    @Test
    fun `a refresh sends the refresh token once`() = runBlocking {
        answer("/oauth/token", 200, """{"access_token":"a","refresh_token":"r2","expires_in":60}""")
        assertEquals("r2", api.refresh("r1", endpoints()).refresh)
        assertEquals(
            mapOf("grant_type" to "refresh_token", "refresh_token" to "r1", "client_id" to "wpc_waypoint_android", "resource" to "$server/app"),
            Forms.decode(heard.single().body)?.toMap(),
        )
    }

    @Test
    fun `a refused token signs out only when the grant is over`() {
        answer("/oauth/token", 400, """{"error":"invalid_grant","error_description":"gone"}""")
        assertEquals(ServerError.SignedOut::class, failure { api.refresh("r", endpoints()) }::class)
        listening.removeContext("/oauth/token")
        answer("/oauth/token", 400, """{"error":"invalid_target","error_description":"Wrong place."}""")
        assertEquals("Sign-in didn’t finish: Wrong place.", failure { api.refresh("r", endpoints()) }.text)
        listening.removeContext("/oauth/token")
        answer("/oauth/token", 503, "busy")
        assertEquals("Sign-in didn’t finish: the server said 503.", failure { api.refresh("r", endpoints()) }.text)
    }

    @Test
    fun `the web session is asked for with the app's token`() = runBlocking {
        answer("/auth/app-session", 200, """{"name":"waypoint_session","value":"v","max_age":86400,"secure":false}""")
        assertEquals(WebCookie("waypoint_session", "v", 86_400, false), api.webCookie(server, "token"))
        assertEquals(listOf(Heard("POST /auth/app-session", "", "1", "Bearer token")), heard)
    }

    @Test
    fun `a web session the server won't give ends the sign-in, and a broken one doesn't`() {
        for ((status, refusal) in listOf(401 to ServerError.SignedOut::class, 403 to ServerError.SignedOut::class, 500 to ServerError.NotWaypoint::class, 200 to ServerError.NotWaypoint::class)) {
            answer("/auth/app-session", status, "{}")
            assertEquals(refusal, failure { api.webCookie(server, "token") }::class)
            listening.removeContext("/auth/app-session")
        }
    }

    @Test
    fun `a revocation says whether the server took it`() = runBlocking {
        answer("/oauth/revoke", 200)
        assertTrue(api.revoke("r", endpoints()))
        assertEquals(mapOf("token" to "r", "client_id" to "wpc_waypoint_android"), Forms.decode(heard.single().body)?.toMap())
        listening.removeContext("/oauth/revoke")
        answer("/oauth/revoke", 500)
        assertFalse(api.revoke("r", endpoints()))
        assertTrue(api.revoke("r", endpoints().copy(revocation = null)))
    }

    @Test
    fun `a server that is off, silent or endless is unreachable`() {
        val free = ServerSocket(0).use { it.localPort }
        assertEquals("Couldn’t reach that address: nothing answered there.", failure { api.opensWithoutSignIn(ServerAddress.typed("http://127.0.0.1:$free")) }.text)
        listening.createContext("/api/trips") { Thread.sleep(6_000) }
        assertEquals("Couldn’t reach that address: the server did not answer.", failure { api.opensWithoutSignIn(server) }.text)
        listening.removeContext("/api/trips")
        listening.createContext("/api/trips") { exchange ->
            exchange.sendResponseHeaders(200, 0)
            val chunk = ByteArray(1 shl 16)
            exchange.responseBody.use { out -> repeat(200) { out.write(chunk) } }
        }
        assertEquals("Couldn’t reach that address: the connection broke off.", failure { api.opensWithoutSignIn(server) }.text)
    }

    @Test
    fun `a request to plain http away from home never leaves`() {
        assertEquals(ServerError.NotEncrypted::class, failure { Http().send(Request("http://waypoint.example.com/")) }::class)
        assertEquals(ServerError.BadAddress::class, failure { Http().send(Request("file:///etc/hosts")) }::class)
    }

    @Test
    fun `giving up on a request hangs up`() = runBlocking {
        listening.createContext("/api/trips") { exchange ->
            exchange.sendResponseHeaders(200, 0)
            try {
                while (true) {
                    exchange.responseBody.write(1)
                    exchange.responseBody.flush()
                    Thread.sleep(50)
                }
            } catch (_: IOException) {
                heard += Heard("hung up", "", null, null)
            }
        }
        val asking = async { runCatching { Http(stepLimit = 60_000, totalLimit = 60_000).send(Request(server.at("api/trips"))) } }
        delay(300)
        withTimeout(5_000) { asking.cancelAndJoin() }
        withTimeout(5_000) { while (heard.isEmpty()) delay(20) }
        assertEquals("hung up", heard.single().line)
    }

    @Test
    fun `a download is copied whole, and one the server refuses writes nothing`() = runBlocking {
        answer("/api/backup", 200, "backup")
        val out = ByteArrayOutputStream()
        val http = Http(stepLimit = 2_000)
        assertTrue(http.copy(Request(server.at("api/backup"), mapOf("Cookie" to "waypoint_session=v"))) { out })
        assertEquals("backup", out.toString())
        answer("/api/gone", 404, "no")
        assertFalse(http.copy(Request(server.at("api/gone"))) { fail("nothing to write") })
        assertFalse(http.copy(Request(server.at("api/backup"))) { null })
        assertFalse(http.copy(Request("http://waypoint.example.com/")) { fail("nothing to write") })
    }
}
