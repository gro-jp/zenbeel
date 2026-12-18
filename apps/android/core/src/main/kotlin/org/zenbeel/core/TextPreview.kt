// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable data class TextPreview(
    val id: String,
    val name: String,
    @SerialName("byte_size") val byteSize: Long,
    val text: String,
) {
    companion object { const val MAX_BYTES = 256 * 1024 }
    fun validatedFor(requestedId: String): TextPreview {
        if (runCatching { InputRules.id(id).lowercase() }.getOrNull() != requestedId.lowercase() ||
            runCatching { InputRules.name(name) }.getOrNull() != name ||
            byteSize !in 0..MAX_BYTES.toLong() || !Charsets.UTF_8.newEncoder().canEncode(text) ||
            text.toByteArray(Charsets.UTF_8).size.toLong() != byteSize ||
            text.any { (it.code < 32 || it.code in 127..159) && it.code !in listOf(9, 10, 13) }) {
            throw ClientException("This text preview could not be verified. Download the original instead.")
        }
        return this
    }
}
