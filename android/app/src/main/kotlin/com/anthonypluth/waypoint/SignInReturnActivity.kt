package com.anthonypluth.waypoint

import android.app.Activity
import android.content.Intent
import android.os.Bundle

class SignInReturnActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val callback = intent?.data?.toString()
        if (savedInstanceState == null && callback != null) {
            val flow = (application as WaypointApplication).flow
            flow.start()
            flow.returned(callback, fromOwnTab = false)
        }
        val flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
        startActivity(Intent(this, MainActivity::class.java).addFlags(flags))
        finish()
    }
}
