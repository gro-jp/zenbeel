// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import java.nio.ByteBuffer
import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json

/** A single immutable request. Its serialized form must only be stored encrypted. */
class RetainedUpload(workspace: String, destination: String, val request: UploadRequest) {
    val workspace = Endpoint(workspace).uri.let { "${it.scheme}://${it.rawAuthority}" }
    val destination = InputRules.name(destination)

    @Serializable private data class Metadata(
        val workspace: String, val destination: String, val id: String, val name: String,
        val folder: String? = null, val size: Int,
    )

    fun encode(): ByteArray {
        val metadata = Json.encodeToString(Metadata(workspace, destination, request.id, request.name, request.folder, request.size)).toByteArray()
        if (metadata.size > MAX_METADATA) throw ClientException("The retained upload metadata is too large.")
        return ByteBuffer.allocate(12 + metadata.size + request.size).put(MAGIC).putInt(metadata.size)
            .put(metadata).also(request::writePersistenceBytes).array()
    }

    companion object {
        private val MAGIC = "ZBUP0001".toByteArray()
        private const val MAX_METADATA = 4096
        const val MAX_ENCODED_BYTES = InputRules.MAX_BYTES + MAX_METADATA + 12
        const val MAX_ENCRYPTED_BYTES = MAX_ENCODED_BYTES + 4096
        fun decode(bytes: ByteArray): RetainedUpload {
            try {
                require(bytes.size in 12..MAX_ENCODED_BYTES)
                val input = ByteBuffer.wrap(bytes)
                require(ByteArray(8).also(input::get).contentEquals(MAGIC))
                val length = input.int
                require(length in 1..MAX_METADATA && length <= input.remaining())
                val metadata = Json.decodeFromString<Metadata>(ByteArray(length).also(input::get).decodeToString(throwOnInvalidSequence = true))
                InputRules.size(metadata.size)
                require(input.remaining() == metadata.size)
                val content = ByteArray(metadata.size).also(input::get)
                val request = UploadRequest.restore(metadata.name, content, metadata.folder, metadata.id)
                return RetainedUpload(metadata.workspace, metadata.destination, request)
            } catch (_: Exception) {
                throw ClientException("The retained upload is invalid or uses an unsupported format. Its local copy was kept.")
            }
        }
    }
}

/** Operations return only after the encrypted record and its directory are durable. */
interface UploadJournal {
    suspend fun load(): RetainedUpload?
    suspend fun save(upload: RetainedUpload)
    /** A non-null identity must match the current record before removal. */
    suspend fun clear(requestId: String?)
}
