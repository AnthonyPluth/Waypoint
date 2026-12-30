package com.anthonypluth.waypoint

import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.res.Configuration
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.view.View
import android.view.inputmethod.EditorInfo
import android.webkit.CookieManager
import android.webkit.ValueCallback
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.SystemBarStyle
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.browser.auth.AuthTabIntent
import androidx.core.net.toUri
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.isVisible
import androidx.core.widget.doAfterTextChanged
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import com.anthonypluth.waypoint.core.AppClient
import com.anthonypluth.waypoint.core.Http
import com.anthonypluth.waypoint.core.PageMessage
import com.anthonypluth.waypoint.core.Request
import com.anthonypluth.waypoint.core.SaveOutcome
import com.anthonypluth.waypoint.core.Screen
import com.anthonypluth.waypoint.core.TabEnd
import java.io.IOException
import java.io.OutputStream
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class MainActivity : ComponentActivity(), PageHost {
    private val app get() = application as WaypointApplication
    private val downloads = Http(stepLimit = DOWNLOAD_PATIENCE)
    private lateinit var frame: FrameLayout
    private lateinit var saver: Saver
    private var page: Page? = null
    private var waking: Job? = null
    private var choosing: ValueCallback<Array<Uri>>? = null
    private var night = 0

    private val signIn = AuthTabIntent.registerActivityResultLauncher(this, ::signInEnded)
    private val files = registerForActivityResult(ActivityResultContracts.OpenDocument()) { answerChooser(it) }
    private val closePage: () -> Unit = { showPage(null) }

    private val back = object : OnBackPressedCallback(false) {
        override fun handleOnBackPressed() {
            page?.goBack()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        saver = Saver(this, app.scope)
        night = nightOf(resources.configuration)
        frame = FrameLayout(this)
        setContentView(frame)
        onBackPressedDispatcher.addCallback(this, back)
        app.web.closePage = closePage
        app.flow.start()
        lay(R.layout.starting)
        lifecycleScope.launch {
            app.flow.foregrounded()
            app.flow.screen.collect(::show)
        }
        lifecycleScope.launch { repeatOnLifecycle(Lifecycle.State.STARTED) { app.flow.signInPages.collect(::openSignIn) } }
    }

    override fun onStart() {
        super.onStart()
        val resting = page ?: return
        waking = lifecycleScope.launch {
            app.flow.foregrounded()
            resting.wake()
        }
    }

    override fun onStop() {
        waking?.cancel()
        page?.rest()
        super.onStop()
    }

    override fun onDestroy() {
        if (app.web.closePage === closePage) app.web.closePage = null
        answerChooser(null)
        page?.close()
        page = null
        super.onDestroy()
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        if (page == null && nightOf(newConfig) != night) recreate()
    }

    override fun sessionEnded() = app.flow.sessionEnded()

    override fun failed(why: String) = app.flow.failed(why)

    override fun openOutside(url: String) {
        try {
            startActivity(Intent(Intent.ACTION_VIEW, url.toUri()).addCategory(Intent.CATEGORY_BROWSABLE))
        } catch (_: ActivityNotFoundException) {
            tell(R.string.no_app)
        } catch (_: SecurityException) {
            tell(R.string.no_app)
        }
    }

    override fun chooseFile(answer: ValueCallback<Array<Uri>>) {
        answerChooser(null)
        choosing = answer
        try {
            files.launch(arrayOf("*/*"))
        } catch (_: ActivityNotFoundException) {
            answerChooser(null)
        }
    }

    override fun save(picture: PageMessage.Save, done: (SaveOutcome) -> Unit) {
        val write: suspend (() -> OutputStream?) -> Boolean = { open ->
            withContext(Dispatchers.IO) {
                try {
                    open()?.use { it.write(picture.bytes) } != null
                } catch (_: IOException) {
                    false
                }
            }
        }
        saver.save(NewFile(picture.name, picture.mime), write, done)
    }

    override fun download(url: String, file: NewFile) {
        val cookie = CookieManager.getInstance().getCookie(url).orEmpty()
        val request = Request(url, mapOf("Cookie" to cookie, "X-Waypoint" to "1"))
        saver.save(file, { open -> downloads.copy(request, open) }) { outcome ->
            when (outcome) {
                SaveOutcome.SAVED -> tell(R.string.saved)
                SaveOutcome.FAILED -> tell(R.string.not_saved)
                SaveOutcome.CANCELLED -> Unit
            }
        }
    }

    override fun historyChanged(canGoBack: Boolean) {
        back.isEnabled = canGoBack
    }

    private fun show(screen: Screen) {
        if (screen is Screen.Shell) return openPage(screen)
        showPage(null)
        enableEdgeToEdge()
        when (screen) {
            Screen.Starting -> lay(R.layout.starting)
            is Screen.Connect -> showConnect(screen)
            Screen.SignedOut -> lay(R.layout.signed_out).button(R.id.sign_in) { app.flow.signInAgain() }
            is Screen.Failed -> {
                val view = lay(R.layout.failed)
                view.findViewById<TextView>(R.id.why).text = screen.why
                view.button(R.id.try_again) { app.flow.tryAgain() }
                view.button(R.id.use_another) { app.flow.useAnother() }
            }
            is Screen.Shell -> Unit
        }
    }

    private fun showConnect(screen: Screen.Connect) {
        val shown: View? = frame.findViewById(R.id.address)
        if (shown == null) layConnect(screen.address)
        val address = frame.findViewById<EditText>(R.id.address)
        val failure = frame.findViewById<TextView>(R.id.failure)
        val connect = frame.findViewById<Button>(R.id.connect)
        address.isEnabled = !screen.working
        connect.setText(if (screen.working) R.string.connecting else R.string.connect)
        connect.isEnabled = !screen.working && address.text.isNotBlank()
        connect.setOnClickListener { app.flow.connect(address.text.toString()) }
        failure.text = screen.failure
        failure.isVisible = screen.failure != null
    }

    private fun layConnect(typed: String) {
        val view = lay(R.layout.connect)
        val address = view.findViewById<EditText>(R.id.address)
        val connect = view.findViewById<Button>(R.id.connect)
        address.setText(typed)
        address.doAfterTextChanged { connect.isEnabled = address.isEnabled && !it.isNullOrBlank() }
        address.setOnEditorActionListener { _, action, _ ->
            if (action == EditorInfo.IME_ACTION_GO) connect.performClick()
            action == EditorInfo.IME_ACTION_GO
        }
    }

    private fun lay(layout: Int): View {
        frame.removeAllViews()
        val view = layoutInflater.inflate(layout, frame, false)
        ViewCompat.setOnApplyWindowInsetsListener(view) { padded, insets ->
            val edges = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout() or WindowInsetsCompat.Type.ime())
            padded.setPadding(edges.left, edges.top, edges.right, edges.bottom)
            insets
        }
        frame.addView(view)
        return view
    }

    private fun View.button(id: Int, pressed: () -> Unit) = findViewById<Button>(id).setOnClickListener { pressed() }

    private fun openPage(screen: Screen.Shell) {
        if (!app.web.ready) return app.flow.failed(getString(R.string.web_view_missing))
        enableEdgeToEdge(SystemBarStyle.dark(Color.TRANSPARENT), SystemBarStyle.dark(Color.TRANSPARENT))
        showPage(Page(this, screen.server, app.web.version, this))
    }

    private fun showPage(next: Page?) {
        val before = page
        page = next
        back.isEnabled = false
        if (before != null || next != null) frame.removeAllViews()
        before?.close()
        if (next != null) frame.addView(next)
    }

    private fun openSignIn(address: String) {
        try {
            AuthTabIntent.Builder().setEphemeralBrowsingEnabled(true).build().launch(signIn, address.toUri(), AppClient.REDIRECT_SCHEME)
        } catch (_: ActivityNotFoundException) {
            app.flow.tabEnded(TabEnd.NO_BROWSER)
        }
    }

    private fun signInEnded(result: AuthTabIntent.AuthResult) {
        val callback = result.resultUri?.toString()
        when {
            result.resultCode == AuthTabIntent.RESULT_OK && callback != null -> app.flow.returned(callback, fromOwnTab = true)
            result.resultCode == AuthTabIntent.RESULT_CANCELED -> app.flow.tabEnded(TabEnd.CLOSED)
            else -> app.flow.tabEnded(TabEnd.FAILED)
        }
    }

    private fun answerChooser(picked: Uri?) {
        choosing?.onReceiveValue(picked?.let { arrayOf(it) })
        choosing = null
    }

    private fun tell(text: Int) = Toast.makeText(applicationContext, text, Toast.LENGTH_LONG).show()

    private fun nightOf(configuration: Configuration): Int = configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK

    private companion object {
        const val DOWNLOAD_PATIENCE = 120_000
    }
}
