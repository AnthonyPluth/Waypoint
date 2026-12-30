package com.anthonypluth.waypoint

import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.ApplicationInfo
import android.graphics.Bitmap
import android.graphics.Color
import android.net.Uri
import android.net.http.SslError
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.webkit.RenderProcessGoneDetail
import android.webkit.ServiceWorkerController
import android.webkit.SslErrorHandler
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import androidx.core.graphics.Insets
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.webkit.WebMessageCompat
import androidx.webkit.WebViewCompat
import com.anthonypluth.waypoint.core.Destination
import com.anthonypluth.waypoint.core.LinkPolicy
import com.anthonypluth.waypoint.core.Origin
import com.anthonypluth.waypoint.core.PageInsets
import com.anthonypluth.waypoint.core.PageMessage
import com.anthonypluth.waypoint.core.SaveOutcome
import com.anthonypluth.waypoint.core.SavedFile
import com.anthonypluth.waypoint.core.ServerAddress
import com.anthonypluth.waypoint.core.ServerError
import java.io.ByteArrayInputStream

interface PageHost {
    fun sessionEnded()

    fun failed(why: String)

    fun openOutside(url: String)

    fun chooseFile(answer: ValueCallback<Array<Uri>>)

    fun save(picture: PageMessage.Save, done: (SaveOutcome) -> Unit)

    fun download(url: String, file: NewFile)

    fun historyChanged(canGoBack: Boolean)
}

@SuppressLint("ViewConstructor")
class Page(context: Context, private val server: ServerAddress, webViewVersion: String?, private val host: PageHost) : FrameLayout(context) {
    private val web = WebView(context)
    private var closed = false

    init {
        setBackgroundColor(Color.BLACK)
        web.setBackgroundColor(Color.BLACK)
        if (!PageInsets.leftToPage(webViewVersion)) keepInsets()
        WebView.setWebContentsDebuggingEnabled(context.applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0)
        settle(web.settings)
        listen()
        web.webViewClient = Client()
        web.webChromeClient = Chooser()
        web.setDownloadListener { url, _, disposition, mime, _ -> offered(url, disposition, mime) }
        addView(web, LayoutParams(MATCH_PARENT, MATCH_PARENT))
        web.loadUrl("$server/")
    }

    fun goBack() = web.goBack()

    fun rest() = web.onPause()

    fun wake() {
        if (!closed) web.onResume()
    }

    fun close() {
        if (closed) return
        closed = true
        web.stopLoading()
        removeAllViews()
        web.destroy()
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun settle(settings: WebSettings) {
        settings.javaScriptEnabled = true
        settings.domStorageEnabled = true
        settings.allowFileAccess = false
        settings.allowContentAccess = false
        settings.mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
        settings.setGeolocationEnabled(false)
        val worker = ServiceWorkerController.getInstance().serviceWorkerWebSettings
        worker.allowFileAccess = false
        worker.allowContentAccess = false
    }

    @SuppressLint("RequiresFeature")
    private fun listen() {
        val here = setOf(server.origin.toString())
        WebViewCompat.addWebMessageListener(web, PageMessage.LISTENER, here) { _, message, source, mainFrame, answer ->
            val text = if (message.type == WebMessageCompat.TYPE_STRING) message.data else null
            when (val said = PageMessage.read(text, source.toString(), mainFrame, server)) {
                PageMessage.SessionEnded -> later(host::sessionEnded)
                PageMessage.BadSave -> answer.postMessage(SaveOutcome.FAILED.reply)
                is PageMessage.Save -> host.save(said) { if (!closed) answer.postMessage(it.reply) }
                null -> Unit
            }
        }
        WebViewCompat.addDocumentStartJavaScript(web, PageMessage.script, here)
    }

    private fun keepInsets() {
        ViewCompat.setOnApplyWindowInsetsListener(this) { view, insets ->
            val types = WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout() or WindowInsetsCompat.Type.ime()
            val taken = insets.getInsets(types)
            view.setPadding(taken.left, taken.top, taken.right, taken.bottom)
            WindowInsetsCompat.Builder(insets)
                .setInsets(WindowInsetsCompat.Type.systemBars(), Insets.NONE)
                .setInsets(WindowInsetsCompat.Type.displayCutout(), Insets.NONE)
                .setInsets(WindowInsetsCompat.Type.ime(), Insets.NONE)
                .build()
        }
    }

    private fun offered(url: String, disposition: String?, mime: String?) {
        when (LinkPolicy.of(url, server)) {
            Destination.STAY -> host.download(url, NewFile(SavedFile.offered(disposition, url), SavedFile.mime(mime)))
            Destination.OUTSIDE -> host.openOutside(url)
            Destination.SESSION_ENDED, Destination.REFUSED -> Unit
        }
    }

    private fun later(work: () -> Unit) {
        post { if (!closed) work() }
    }

    private fun unreachable(why: String) = later { host.failed(ServerError.NotReachable(why).text) }

    private inner class Client : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            val url = request.url.toString()
            val destination = LinkPolicy.of(url, server)
            if (destination == Destination.STAY) return false
            if (!request.isForMainFrame) return true
            if (destination == Destination.SESSION_ENDED) later(host::sessionEnded)
            if (destination == Destination.OUTSIDE) host.openOutside(url)
            return true
        }

        override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? {
            if (LinkPolicy.loads(request.url.toString(), server, request.isForMainFrame)) return null
            return WebResourceResponse("text/plain", "utf-8", 403, "Blocked", emptyMap(), ByteArrayInputStream(ByteArray(0)))
        }

        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (request.isForMainFrame) unreachable(context.getString(R.string.no_answer))
        }

        override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, response: WebResourceResponse) {
            if (request.isForMainFrame && response.statusCode >= SERVER_ERROR) unreachable(context.getString(R.string.server_said, response.statusCode))
        }

        override fun onReceivedSslError(view: WebView, handler: SslErrorHandler, error: SslError) {
            handler.cancel()
            if (Origin.of(error.url) == server.origin) unreachable(context.getString(R.string.not_trusted))
        }

        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
            later { host.failed(context.getString(R.string.page_stopped)) }
            return true
        }

        override fun onPageStarted(view: WebView, url: String, favicon: Bitmap?) = host.historyChanged(view.canGoBack())

        override fun doUpdateVisitedHistory(view: WebView, url: String, isReload: Boolean) = host.historyChanged(view.canGoBack())
    }

    private inner class Chooser : WebChromeClient() {
        override fun onShowFileChooser(view: WebView, answer: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
            host.chooseFile(answer)
            return true
        }
    }

    private companion object {
        const val SERVER_ERROR = 500
    }
}
