// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import com.google.crypto.tink.subtle.Random
import com.google.crypto.tink.subtle.XChaCha20Poly1305
import java.nio.ByteBuffer

interface UploadCipher {
    fun seal(plaintext: ByteArray): ByteArray
    fun open(ciphertext: ByteArray): ByteArray
    /** An optional small key-access probe. Without one, metadata is decrypted again. */
    fun keyAccessCheck(ciphertext: ByteArray): (() -> Unit)? = null
}

/** Production implementations wrap DEKs with a device Keystore key. */
interface UploadKeyProtector {
    fun wrap(key: ByteArray, associatedData: ByteArray): ByteArray
    /** Decryption must never create or replace a missing key. */
    fun unwrap(wrapped: ByteArray, associatedData: ByteArray): ByteArray
}

/** A fresh XChaCha20-Poly1305 DEK, wrapped with the device's AES-256-GCM KEK. */
class EnvelopeUploadCipher(private val protector: UploadKeyProtector) : UploadCipher {
    override fun keyAccessCheck(ciphertext: ByteArray): () -> Unit {
        require(ciphertext.size >= HEADER.size + WRAPPED_KEY_SIZE)
        require(ciphertext.copyOfRange(0, HEADER.size).contentEquals(HEADER))
        val wrapped = ciphertext.copyOfRange(HEADER.size, HEADER.size + WRAPPED_KEY_SIZE)
        // Retain only the wrapped DEK, never a plaintext key or file body.
        return {
            val key = protector.unwrap(wrapped, KEY_CONTEXT)
            try { require(key.size == 32) } finally { key.fill(0) }
        }
    }
    override fun seal(plaintext: ByteArray): ByteArray {
        require(plaintext.size <= RetainedUpload.MAX_ENCODED_BYTES)
        val key = Random.randBytes(32)
        try {
            val wrapped = protector.wrap(key, KEY_CONTEXT)
            require(wrapped.size == WRAPPED_KEY_SIZE)
            val prefix = HEADER + wrapped
            val payload = XChaCha20Poly1305(key).encrypt(plaintext, prefix)
            return ByteBuffer.allocate(prefix.size + payload.size).put(prefix).put(payload).array()
        } finally { key.fill(0) }
    }
    override fun open(ciphertext: ByteArray): ByteArray {
        val prefixSize = HEADER.size + WRAPPED_KEY_SIZE
        require(ciphertext.size in (prefixSize + 40)..RetainedUpload.MAX_ENCRYPTED_BYTES)
        require(ciphertext.copyOfRange(0, HEADER.size).contentEquals(HEADER))
        val prefix = ciphertext.copyOfRange(0, prefixSize)
        val key = protector.unwrap(prefix.copyOfRange(HEADER.size, prefixSize), KEY_CONTEXT)
        try {
            require(key.size == 32)
            return XChaCha20Poly1305(key).decrypt(ciphertext.copyOfRange(prefixSize, ciphertext.size), prefix)
        } finally { key.fill(0) }
    }
    companion object {
        // Select Tink's public Java AEAD explicitly: the Android JCE provider's
        // full-payload buffering exceeds a 192 MiB app heap at the 25 MiB limit.
        // Tink owns nonce generation and authentication; no cipher is implemented here.
        private val HEADER = "ZBUE0001".toByteArray()
        private val KEY_CONTEXT = "Zenbeel/upload-envelope/v1/key".toByteArray()
        private const val WRAPPED_KEY_SIZE = 12 + 32 + 16
    }
}
