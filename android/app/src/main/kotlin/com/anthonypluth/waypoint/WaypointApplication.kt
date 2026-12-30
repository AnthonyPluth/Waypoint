package com.anthonypluth.waypoint

import android.app.Application
import com.anthonypluth.waypoint.core.AppFlow
import com.anthonypluth.waypoint.core.FileBlobs
import com.anthonypluth.waypoint.core.Http
import com.anthonypluth.waypoint.core.LiveServerApi
import com.anthonypluth.waypoint.core.SealedStore
import com.anthonypluth.waypoint.core.Session
import com.anthonypluth.waypoint.core.SessionStore
import java.io.File
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob

class WaypointApplication : Application() {
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    val web by lazy { WebData(this) }
    val flow by lazy { AppFlow(session, scope) }

    private val session by lazy {
        val store = SealedStore(KeystoreKey(), FileBlobs(File(noBackupFilesDir, "sealed")))
        Session(LiveServerApi(Http()), SessionStore(store), web, scope)
    }
}
