// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.app

import android.app.Application
import android.os.Build
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import java.security.GeneralSecurityException
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import org.zenbeel.core.EnvelopeUploadCipher
import org.zenbeel.core.FileUploadJournal
import org.zenbeel.core.FileUploadQueue
import org.zenbeel.core.UploadJournal
import org.zenbeel.core.UploadKeyProtector

class AndroidUploadKeyProtector(private val alias: String = "org.zenbeel.app.pending-upload.kek.v1") : UploadKeyProtector {
    private fun master(createIfMissing: Boolean): SecretKey = synchronized(keyLock) {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val existing = store.getKey(alias, null)
        if (existing != null) return@synchronized existing as? SecretKey ?: throw GeneralSecurityException("Invalid upload key")
        if (!createIfMissing) throw GeneralSecurityException("The device upload key is unavailable")
        val specification = KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256)
            .setRandomizedEncryptionRequired(true)
        if (Build.VERSION.SDK_INT >= 28) specification.setUnlockedDeviceRequired(true)
        KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").apply {
            init(specification.build())
        }.generateKey()
    }
    override fun wrap(key: ByteArray, associatedData: ByteArray): ByteArray {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, master(createIfMissing = true))
        cipher.updateAAD(associatedData)
        require(cipher.iv.size == 12)
        return cipher.iv + cipher.doFinal(key)
    }
    override fun unwrap(wrapped: ByteArray, associatedData: ByteArray): ByteArray {
        require(wrapped.size >= 28)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, master(createIfMissing = false), GCMParameterSpec(128, wrapped, 0, 12))
        cipher.updateAAD(associatedData)
        return cipher.doFinal(wrapped, 12, wrapped.size - 12)
    }
    companion object { private val keyLock = Any() }
}

object UploadStorage {
    fun queue(application: Application): FileUploadQueue = FileUploadQueue(
        application.noBackupFilesDir.resolve("pending-upload-v1").toPath(),
        EnvelopeUploadCipher(AndroidUploadKeyProtector()),
    )
    fun journal(application: Application): UploadJournal = FileUploadJournal(
        application.noBackupFilesDir.resolve("pending-upload-v1").toPath(),
        EnvelopeUploadCipher(AndroidUploadKeyProtector()),
    )
}
