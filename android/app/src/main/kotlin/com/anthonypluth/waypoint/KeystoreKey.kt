package com.anthonypluth.waypoint

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyPermanentlyInvalidatedException
import android.security.keystore.KeyProperties
import com.anthonypluth.waypoint.core.SealingKey
import java.io.IOException
import java.security.GeneralSecurityException
import java.security.KeyStore
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey

class KeystoreKey : SealingKey {
    private val keys: KeyStore by lazy { KeyStore.getInstance(PROVIDER).apply { load(null) } }

    override fun forSealing(): SecretKey = forOpening() ?: made()

    override fun forOpening(): SecretKey? = keys.getKey(ALIAS, null) as SecretKey?

    override fun lostFor(error: GeneralSecurityException): Boolean = error is KeyPermanentlyInvalidatedException

    override fun forget() {
        try {
            keys.deleteEntry(ALIAS)
        } catch (_: GeneralSecurityException) {
            return
        } catch (_: IOException) {
            return
        }
    }

    private fun made(): SecretKey {
        val wanted = KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(KEY_BITS)
            .build()
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, PROVIDER).apply { init(wanted) }.generateKey()
    }

    private companion object {
        const val PROVIDER = "AndroidKeyStore"
        const val ALIAS = "waypoint-session"
        const val KEY_BITS = 256
    }
}
