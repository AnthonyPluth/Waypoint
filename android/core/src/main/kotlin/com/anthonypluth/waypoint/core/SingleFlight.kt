package com.anthonypluth.waypoint.core

import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.completeWith
import kotlinx.coroutines.launch

class SingleFlight<T>(private val scope: CoroutineScope) {
    private val lock = Any()
    private var flying: CompletableDeferred<T>? = null

    suspend fun run(work: suspend () -> T): T {
        val mine = CompletableDeferred<T>()
        val shared = synchronized(lock) { flying ?: mine.also { flying = it } }
        if (shared === mine) {
            scope.launch {
                val outcome = runCatching { work() }
                synchronized(lock) { flying = null }
                mine.completeWith(outcome)
            }.invokeOnCompletion { mine.cancel() }
        }
        return shared.await()
    }
}
