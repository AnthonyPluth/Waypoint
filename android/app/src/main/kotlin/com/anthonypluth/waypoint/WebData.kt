package com.anthonypluth.waypoint

import android.content.Context
import android.webkit.CookieManager
import android.webkit.WebStorage
import android.webkit.WebView
import androidx.webkit.WebStorageCompat
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import com.anthonypluth.waypoint.core.ServerAddress
import com.anthonypluth.waypoint.core.ServerError
import com.anthonypluth.waypoint.core.WebCookie
import com.anthonypluth.waypoint.core.WebSession
import kotlin.coroutines.resume
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull

class WebData(private val context: Context) : WebSession {
    var closePage: (() -> Unit)? = null

    val ready: Boolean get() = version != null && NEEDED.all(WebViewFeature::isFeatureSupported)

    val version: String? get() = WebViewCompat.getCurrentWebViewPackage(context)?.versionName

    override suspend fun install(cookie: WebCookie, server: ServerAddress) = withContext(Dispatchers.Main) {
        if (!ready) return@withContext
        val header = cookie.header()
        val cookies = CookieManager.getInstance()
        val taken = suspendCancellableCoroutine { waiting ->
            cookies.setCookie(server.toString(), header) { waiting.resume(it) }
        }
        if (!taken) throw ServerError.NotWaypoint()
        cookies.flush()
    }

    override suspend fun clear() = withContext(Dispatchers.Main) {
        closePage?.invoke()
        if (version == null) return@withContext
        withTimeoutOrNull(PATIENCE) {
            suspendCancellableCoroutine { waiting ->
                val done = Runnable { if (waiting.isActive) waiting.resume(Unit) }
                if (WebViewFeature.isFeatureSupported(WebViewFeature.DELETE_BROWSING_DATA)) {
                    WebStorageCompat.deleteBrowsingData(WebStorage.getInstance(), done)
                } else {
                    clearOlder(done)
                }
            }
        }
        CookieManager.getInstance().flush()
    }

    private fun clearOlder(done: Runnable) {
        WebStorage.getInstance().deleteAllData()
        WebView(context).apply { clearCache(true) }.destroy()
        CookieManager.getInstance().removeAllCookies { done.run() }
    }

    private companion object {
        const val PATIENCE = 10_000L
        val NEEDED = listOf(
            WebViewFeature.WEB_MESSAGE_LISTENER,
            WebViewFeature.DOCUMENT_START_SCRIPT,
            WebViewFeature.DELETE_BROWSING_DATA,
        )
    }
}
