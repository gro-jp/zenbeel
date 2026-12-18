// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

/** A source held in memory for review; only explicit confirmation creates a request. */
class UploadDraft(val name: String, bytes: ByteArray, folder: String? = null, folders: List<LibraryItem> = emptyList()) {
    val size = bytes.size.also(InputRules::size)
    private val choices = folders.filter {
        it.isFolder && it.trashedAt == null && runCatching { InputRules.id(it.id) }.isSuccess
    }.map { it.copy(id = it.id.lowercase()) }.distinctBy { it.id }
    val folders: List<LibraryItem> get() = choices.toList()
    val folder = selection(folder)
    private val content = UploadContent(bytes)

    private fun selection(folder: String?): String? {
        if (folder == null) return null
        val id = folder.lowercase()
        if (choices.none { it.id == id }) throw ClientException("Choose a destination from this workspace.")
        return id
    }

    fun request(name: String, folder: String?) = UploadRequest.reviewed(name, content, selection(folder))
    fun destination(folder: String?): String {
        val id = selection(folder) ?: return "All files"
        return choices.first { it.id == id }.name
    }
}
