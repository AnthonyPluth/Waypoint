package com.anthonypluth.waypoint

import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.DocumentsContract
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContract
import com.anthonypluth.waypoint.core.SaveOutcome
import java.io.FileNotFoundException
import java.io.OutputStream
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class NewFile(val name: String, val mime: String)

private class PickPlace : ActivityResultContract<NewFile, Uri?>() {
    override fun createIntent(context: Context, input: NewFile): Intent = Intent(Intent.ACTION_CREATE_DOCUMENT)
        .addCategory(Intent.CATEGORY_OPENABLE)
        .setType(input.mime)
        .putExtra(Intent.EXTRA_TITLE, input.name)

    override fun parseResult(resultCode: Int, intent: Intent?): Uri? = intent?.data?.takeIf { resultCode == Activity.RESULT_OK }
}

class Saver(activity: ComponentActivity, private val scope: CoroutineScope) {
    private class Waiting(val write: suspend (() -> OutputStream?) -> Boolean, val done: (SaveOutcome) -> Unit)

    private val content = activity.applicationContext.contentResolver
    private var waiting: Waiting? = null
    private val place = activity.registerForActivityResult(PickPlace(), ::placed)

    fun save(file: NewFile, write: suspend (() -> OutputStream?) -> Boolean, done: (SaveOutcome) -> Unit) {
        if (waiting != null) return done(SaveOutcome.CANCELLED)
        waiting = Waiting(write, done)
        try {
            place.launch(file)
        } catch (_: ActivityNotFoundException) {
            waiting = null
            done(SaveOutcome.FAILED)
        }
    }

    private fun placed(uri: Uri?) {
        val asked = waiting
        waiting = null
        if (uri == null) {
            asked?.done?.invoke(SaveOutcome.CANCELLED)
            return
        }
        scope.launch {
            val saved = asked != null && asked.write { open(uri) }
            if (!saved) withContext(Dispatchers.IO) { discard(uri) }
            asked?.done?.invoke(if (saved) SaveOutcome.SAVED else SaveOutcome.FAILED)
        }
    }

    private fun open(uri: Uri): OutputStream? = try {
        content.openOutputStream(uri, "wt")
    } catch (_: FileNotFoundException) {
        null
    } catch (_: SecurityException) {
        null
    }

    private fun discard(uri: Uri) {
        try {
            DocumentsContract.deleteDocument(content, uri)
        } catch (_: FileNotFoundException) {
            return
        } catch (_: UnsupportedOperationException) {
            return
        } catch (_: SecurityException) {
            return
        }
    }
}
