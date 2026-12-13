// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import java.io.ByteArrayOutputStream
import java.net.URI
import java.util.UUID
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

class ClientException(message: String, val status: Int? = null) : Exception(message)
class Endpoint(address: String) {
    val uri: URI
    init {
        val parsed = try { URI(address.trim()) } catch (_: Exception) { null }
        if (parsed == null || parsed.scheme != "http" || parsed.host !in setOf("127.0.0.1", "localhost", "[::1]", "::1") ||
            parsed.userInfo != null || parsed.rawQuery != null || parsed.fragment != null || parsed.path !in setOf("", "/") ||
            (parsed.port != -1 && parsed.port !in 1..65535)) {
            throw ClientException("Use a local workspace URL, such as http://127.0.0.1:7140. Authentication and remote connections come later.")
        }
        uri = parsed
    }
}
object InputRules {
    const val MAX_BYTES = 25 * 1024 * 1024
    fun name(raw: String): String {
        val name = raw.trim()
        if (name.isEmpty() || name in setOf(".", "..") || name.codePointCount(0, name.length) > 200 ||
            name.any { it.isISOControl() || it == '/' || it == '\\' }) {
            throw ClientException("Use 1–200 characters without slashes or control characters.")
        }
        return name
    }
    fun size(size: Int) { if (size !in 0..MAX_BYTES) throw ClientException("Files must be 25 MiB or smaller.") }
    fun id(value: String): String {
        if (runCatching { UUID.fromString(value).toString() }.getOrNull() != value.lowercase()) throw ClientException("Invalid item.")
        return value
    }
}
@Serializable data class LibraryItem(
    val id: String, val name: String, val kind: String,
    @SerialName("parent_id") val parentId: String? = null,
    @SerialName("byte_size") val byteSize: Long = 0,
    @SerialName("trashed_at") val trashedAt: String? = null,
) { val isFolder: Boolean get() = kind == "folder" }
@Serializable data class Library(
    val items: List<LibraryItem> = emptyList(), val folders: List<LibraryItem> = emptyList(), val parent: LibraryItem? = null,
    @SerialName("total_files") val totalFiles: Int = 0,
    @SerialName("total_bytes") val totalBytes: Long = 0,
    @SerialName("trash_count") val trashCount: Int = 0,
    val search: String = "", val trash: Boolean = false,
)
object Multipart {
    fun file(rawName: String, bytes: ByteArray, folder: String?, boundary: String): ByteArray {
        val name = InputRules.name(rawName).replace("\"", "\\\"")
        InputRules.size(bytes.size)
        val output = ByteArrayOutputStream()
        fun text(value: String) = output.write(value.toByteArray(Charsets.UTF_8))
        if (folder != null) text("--$boundary\r\nContent-Disposition: form-data; name=\"folder\"\r\n\r\n${InputRules.id(folder)}\r\n")
        text("--$boundary\r\nContent-Disposition: form-data; name=\"file\"; filename=\"$name\"\r\nContent-Type: application/octet-stream\r\n\r\n")
        output.write(bytes)
        text("\r\n--$boundary--\r\n")
        return output.toByteArray()
    }
}
