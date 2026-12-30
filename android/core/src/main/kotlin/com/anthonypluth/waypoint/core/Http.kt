package com.anthonypluth.waypoint.core

import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.ConnectException
import java.net.HttpURLConnection
import java.net.SocketTimeoutException
import java.net.URI
import java.net.UnknownHostException
import javax.net.ssl.SSLException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withTimeoutOrNull

data class Request(
    val url: String,
    val headers: Map<String, String> = emptyMap(),
    val form: List<Pair<String, String>>? = null,
    val post: Boolean = form != null,
) {
    internal val body: ByteArray get() = Forms.encode(form.orEmpty()).toByteArray()
}

class Reply(val status: Int, private val body: ByteArray) {
    val text: String get() = body.toString(Charsets.UTF_8)
}

class Http(
    private val io: CoroutineDispatcher = Dispatchers.IO,
    private val stepLimit: Int = STEP_LIMIT,
    private val totalLimit: Long = TOTAL_LIMIT,
    private val pause: Long = PAUSE,
) {
    suspend fun send(request: Request): Reply =
        withTimeoutOrNull(totalLimit) { attempt(request) } ?: throw ServerError.NotReachable(SILENT)

    private suspend fun attempt(request: Request): Reply {
        var left = RETRIES
        while (true) {
            try {
                return exchange(request) { Reply(it.responseCode, limitedBody(it)) }
            } catch (error: IOException) {
                if (left == 0 || !neverArrived(error)) throw ServerError.NotReachable(reason(error))
                left--
                delay(pause)
            }
        }
    }

    suspend fun copy(request: Request, into: () -> OutputStream?): Boolean = try {
        exchange(request) { connection ->
            if (connection.responseCode != HttpURLConnection.HTTP_OK) return@exchange false
            val sink = into() ?: return@exchange false
            sink.use { out -> connection.inputStream.use { pour(it, out, Long.MAX_VALUE) } }
            true
        }
    } catch (_: IOException) {
        false
    } catch (_: ServerError) {
        false
    }

    private suspend fun <T> exchange(request: Request, read: CoroutineScope.(HttpURLConnection) -> T): T = coroutineScope {
        val connection = open(request)
        val work = async(io) {
            if (request.post) connection.outputStream.use { it.write(request.body) }
            read(connection)
        }
        try {
            work.await()
        } catch (cancelled: CancellationException) {
            connection.disconnect()
            throw cancelled
        }
    }

    private fun open(request: Request): HttpURLConnection {
        val origin = Origin.of(request.url) ?: throw ServerError.BadAddress()
        if (!origin.mayTravel) throw ServerError.NotEncrypted()
        val connection = runCatching { URI(request.url).toURL().openConnection() as HttpURLConnection }.getOrElse { throw ServerError.BadAddress() }
        connection.connectTimeout = stepLimit
        connection.readTimeout = stepLimit
        connection.instanceFollowRedirects = false
        connection.useCaches = false
        connection.setRequestProperty("Connection", "close")
        request.headers.forEach(connection::setRequestProperty)
        if (request.post) {
            connection.requestMethod = "POST"
            connection.doOutput = true
            connection.setFixedLengthStreamingMode(request.body.size)
            if (request.form != null) connection.setRequestProperty("Content-Type", "application/x-www-form-urlencoded")
        }
        return connection
    }

    private fun CoroutineScope.limitedBody(connection: HttpURLConnection): ByteArray {
        val refused = connection.responseCode >= HttpURLConnection.HTTP_BAD_REQUEST
        val stream: InputStream = (if (refused) connection.errorStream else connection.inputStream) ?: return ByteArray(0)
        val body = ByteArrayOutputStream()
        val whole = stream.use { pour(it, body, LARGEST_REPLY) }
        return if (whole) body.toByteArray() else throw IOException("too large")
    }

    private fun CoroutineScope.pour(from: InputStream, into: OutputStream, most: Long): Boolean {
        val chunk = ByteArray(DEFAULT_BUFFER_SIZE)
        var poured = 0L
        while (true) {
            ensureActive()
            val count = from.read(chunk)
            if (count < 0) return true
            poured += count
            if (poured > most) return false
            into.write(chunk, 0, count)
        }
    }

    companion object {
        const val STEP_LIMIT = 15_000
        const val TOTAL_LIMIT = 45_000L
        const val PAUSE = 1_500L
        const val LARGEST_REPLY = 4L * 1024 * 1024
        internal const val SILENT = "the server did not answer"
        private const val RETRIES = 2

        private fun neverArrived(error: IOException): Boolean = error is ConnectException || error is UnknownHostException

        internal fun reason(error: IOException): String = when (error) {
            is UnknownHostException -> "this phone is offline, or no server has that name"
            is ConnectException -> "nothing answered there"
            is SocketTimeoutException -> SILENT
            is SSLException -> "this phone doesn’t trust its security certificate"
            else -> "the connection broke off"
        }
    }
}
