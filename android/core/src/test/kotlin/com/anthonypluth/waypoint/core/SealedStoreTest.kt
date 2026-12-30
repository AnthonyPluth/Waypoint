package com.anthonypluth.waypoint.core

import java.io.File
import java.nio.file.Path
import org.junit.jupiter.api.Assertions.assertArrayEquals
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNotEquals
import org.junit.jupiter.api.Assertions.assertSame
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir

class SealedStoreTest {
    private val key = FakeKey()
    private val blobs = MemoryBlobs()
    private val store = SealedStore(key, blobs)

    @Test
    fun `what is written comes back, and is not readable on disk`() {
        assertSame(Kept.Missing, store.read("session"))
        assertTrue(store.write("session", "canary-token".toByteArray()))
        assertArrayEquals("canary-token".toByteArray(), (store.read("session") as Kept.Found).value)
        val first = blobs.held.getValue("session")
        assertFalse(first.toString(Charsets.ISO_8859_1).contains("canary"))
        store.write("session", "canary-token".toByteArray())
        assertNotEquals(first.toList(), blobs.held.getValue("session").toList())
        assertTrue(store.delete("session"))
        assertSame(Kept.Missing, store.read("session"))
    }

    @Test
    fun `a changed, cut short or swapped file can't be used`() {
        store.write("session", "one".toByteArray())
        val whole = blobs.held.getValue("session")
        for (at in whole.indices) {
            blobs.held["session"] = whole.copyOf().also { it[at] = (it[at] + 1).toByte() }
            assertSame(Kept.Unusable, store.read("session"), "byte $at")
        }
        for (length in 0 until whole.size) {
            blobs.held["session"] = whole.copyOf(length)
            assertSame(Kept.Unusable, store.read("session"), "length $length")
        }
        blobs.held["sign-in"] = whole
        assertSame(Kept.Unusable, store.read("sign-in"))
    }

    @Test
    fun `a key or disk that can't be read now is not a lost sign-in`() {
        store.write("session", "one".toByteArray())
        key.busy = true
        assertSame(Kept.Unavailable, store.read("session"))
        assertFalse(store.write("session", "two".toByteArray()))
        key.busy = false
        blobs.broken = true
        assertSame(Kept.Unavailable, store.read("session"))
        assertFalse(store.write("session", "two".toByteArray()))
        assertFalse(store.delete("session"))
        blobs.broken = false
        assertEquals("one", (store.read("session") as Kept.Found).value.toString(Charsets.UTF_8))
    }

    @Test
    fun `a key that is gone or was invalidated is one`() {
        store.write("session", "one".toByteArray())
        key.invalidated = true
        assertSame(Kept.Unusable, store.read("session"))
        key.forget()
        assertSame(Kept.Unusable, store.read("session"))
    }

    @Test
    fun `files are replaced whole and deleted with their leftovers`(@TempDir folder: Path) {
        val place = File(folder.toFile(), "sealed")
        val files = FileBlobs(place)
        assertEquals(null, files.read("session"))
        files.delete("session")
        files.write("session", byteArrayOf(1, 2, 3))
        files.write("session", byteArrayOf(4))
        assertArrayEquals(byteArrayOf(4), files.read("session"))
        assertEquals(listOf("session"), place.list()?.toList())
        File(place, "session.new").writeText("left over")
        files.delete("session")
        assertEquals(emptyList<String>(), place.list()?.toList())
    }
}
