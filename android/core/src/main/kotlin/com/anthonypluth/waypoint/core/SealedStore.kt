package com.anthonypluth.waypoint.core

import java.io.File
import java.io.IOException
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.GeneralSecurityException
import java.security.ProviderException
import javax.crypto.AEADBadTagException
import javax.crypto.Cipher
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

interface SealingKey {
    fun forSealing(): SecretKey

    fun forOpening(): SecretKey?

    fun lostFor(error: GeneralSecurityException): Boolean

    fun forget()
}

interface Blobs {
    fun read(name: String): ByteArray?

    fun write(name: String, bytes: ByteArray)

    fun delete(name: String)
}

class FileBlobs(private val folder: File) : Blobs {
    override fun read(name: String): ByteArray? = File(folder, name).takeIf { it.exists() }?.readBytes()

    override fun write(name: String, bytes: ByteArray) {
        if (!folder.isDirectory && !folder.mkdirs()) throw IOException("no folder")
        val fresh = File(folder, "$name.new")
        fresh.outputStream().use { out ->
            out.write(bytes)
            out.fd.sync()
        }
        Files.move(fresh.toPath(), File(folder, name).toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
    }

    override fun delete(name: String) {
        File(folder, "$name.new").delete()
        val kept = File(folder, name)
        if (kept.exists() && !kept.delete()) throw IOException("not deleted")
    }
}

sealed interface Kept<out T> {
    data class Found<T>(val value: T) : Kept<T>

    data object Missing : Kept<Nothing>

    data object Unavailable : Kept<Nothing>

    data object Unusable : Kept<Nothing>
}

class SealedStore(private val key: SealingKey, private val blobs: Blobs) {
    fun read(name: String): Kept<ByteArray> {
        val sealed = try {
            blobs.read(name) ?: return Kept.Missing
        } catch (_: IOException) {
            return Kept.Unavailable
        }
        return try {
            val opening = key.forOpening() ?: return Kept.Unusable
            open(name, sealed, opening)?.let { Kept.Found(it) } ?: Kept.Unusable
        } catch (_: AEADBadTagException) {
            Kept.Unusable
        } catch (error: GeneralSecurityException) {
            if (key.lostFor(error)) Kept.Unusable else Kept.Unavailable
        } catch (_: ProviderException) {
            Kept.Unavailable
        } catch (_: IOException) {
            Kept.Unavailable
        }
    }

    fun write(name: String, value: ByteArray): Boolean = try {
        blobs.write(name, seal(name, value, key.forSealing()))
        true
    } catch (_: IOException) {
        false
    } catch (_: GeneralSecurityException) {
        false
    } catch (_: ProviderException) {
        false
    }

    fun delete(name: String): Boolean = try {
        blobs.delete(name)
        true
    } catch (_: IOException) {
        false
    }

    fun forgetKey() = key.forget()

    private fun seal(name: String, value: ByteArray, with: SecretKey): ByteArray {
        val cipher = Cipher.getInstance(CIPHER)
        cipher.init(Cipher.ENCRYPT_MODE, with)
        cipher.updateAAD(name.toByteArray())
        val body = cipher.doFinal(value)
        return byteArrayOf(FORMAT, cipher.iv.size.toByte()) + cipher.iv + body
    }

    private fun open(name: String, sealed: ByteArray, with: SecretKey): ByteArray? {
        if (sealed.size < 2 || sealed[0] != FORMAT) return null
        val start = 2 + sealed[1]
        if (sealed[1] < SHORTEST_IV || sealed.size < start + TAG_BITS / 8) return null
        val cipher = Cipher.getInstance(CIPHER)
        cipher.init(Cipher.DECRYPT_MODE, with, GCMParameterSpec(TAG_BITS, sealed, 2, sealed[1].toInt()))
        cipher.updateAAD(name.toByteArray())
        return cipher.doFinal(sealed, start, sealed.size - start)
    }

    private companion object {
        const val CIPHER = "AES/GCM/NoPadding"
        const val FORMAT: Byte = 1
        const val SHORTEST_IV = 12
        const val TAG_BITS = 128
    }
}
