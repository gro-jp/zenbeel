// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import com.google.crypto.tink.Aead
import com.google.crypto.tink.aead.AeadConfig
import com.google.crypto.tink.aead.KmsEnvelopeAead
import com.google.crypto.tink.aead.PredefinedAeadParameters

interface UploadCipher {
    fun seal(plaintext: ByteArray): ByteArray
    fun open(ciphertext: ByteArray): ByteArray
}

/** Production implementations wrap DEKs with a device Keystore key. */
interface UploadKeyProtector {
    fun wrap(key: ByteArray, associatedData: ByteArray): ByteArray
    /** Decryption must never create or replace a missing key. */
    fun unwrap(wrapped: ByteArray, associatedData: ByteArray): ByteArray
}

/** Tink creates a fresh XChaCha20-Poly1305 DEK for each envelope. */
class EnvelopeUploadCipher(protector: UploadKeyProtector) : UploadCipher {
    private val envelope: Aead
    init {
        AeadConfig.register()
        envelope = KmsEnvelopeAead.create(PredefinedAeadParameters.XCHACHA20_POLY1305, object : Aead {
            override fun encrypt(plaintext: ByteArray, associatedData: ByteArray) = protector.wrap(plaintext, associatedData)
            override fun decrypt(ciphertext: ByteArray, associatedData: ByteArray) = protector.unwrap(ciphertext, associatedData)
        })
    }
    override fun seal(plaintext: ByteArray): ByteArray {
        require(plaintext.size <= RetainedUpload.MAX_ENCODED_BYTES)
        return HEADER + envelope.encrypt(plaintext, CONTEXT)
    }
    override fun open(ciphertext: ByteArray): ByteArray {
        require(ciphertext.size in (HEADER.size + 1)..RetainedUpload.MAX_ENCRYPTED_BYTES)
        require(ciphertext.copyOfRange(0, HEADER.size).contentEquals(HEADER))
        return envelope.decrypt(ciphertext.copyOfRange(HEADER.size, ciphertext.size), CONTEXT)
    }
    companion object {
        private val HEADER = "ZBUE0001".toByteArray()
        private val CONTEXT = "Zenbeel/upload-envelope/v1/payload".toByteArray()
    }
}
