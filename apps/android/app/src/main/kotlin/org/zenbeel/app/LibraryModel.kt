// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.app

import android.app.Application
import android.net.Uri
import android.provider.OpenableColumns
import androidx.core.content.edit
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.zenbeel.core.InputRules
import org.zenbeel.core.Library
import org.zenbeel.core.LibraryClient
import org.zenbeel.core.LibraryItem

class LibraryModel(application: Application) : AndroidViewModel(application) {
    private val preferences = application.getSharedPreferences("workspace", 0)
    var address by mutableStateOf(preferences.getString("url", "http://127.0.0.1:7140")!!)
    private var client = LibraryClient(address)
    var library by mutableStateOf<Library?>(null)
    var error by mutableStateOf<String?>(null)
    var busy by mutableStateOf(false)
    var search by mutableStateOf("")
    var folder by mutableStateOf<String?>(null)
    var section by mutableStateOf("library")
    var share by mutableStateOf<SharePayload?>(null)
    init { refresh(); activity("library", screen = true) }
    fun activity(name: String, screen: Boolean = false) { viewModelScope.launch { client.activity(name, screen) } }
    fun navigate(destination: String) {
        section = destination; folder = null; search = ""; activity(destination, true)
        if (destination != "settings") refresh()
    }
    fun connect() {
        if (busy) return
        try {
            client = LibraryClient(address)
            preferences.edit { putString("url", address) }
            library = null; folder = null; search = ""; activity("connect"); refresh()
        } catch (failure: Exception) { error = failure.message }
    }
    fun refresh() = perform { }
    private fun perform(operation: suspend (LibraryClient) -> Unit) {
        if (busy) return
        busy = true; error = null
        viewModelScope.launch {
            try { operation(client); library = client.library(folder, search, section == "trash") }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (failure: Exception) { error = failure.message ?: "The operation failed. Refresh before retrying." }
            finally { busy = false }
        }
    }
    fun createFolder(name: String) = perform { it.createFolder(name) }
    fun upload(name: String, bytes: ByteArray) {
        val destination = folder
        perform { it.upload(name, bytes, destination) }
    }
    fun rename(item: LibraryItem, name: String) = perform { it.rename(item.id, name) }
    fun move(item: LibraryItem, destination: String?) = perform { it.move(item.id, destination) }
    fun trash(item: LibraryItem) = perform { it.trash(item.id) }
    fun restore(item: LibraryItem) = perform { it.restore(item.id) }
    fun open(item: LibraryItem) { activity("open_item"); folder = item.id; search = ""; refresh() }
    fun importFile(uri: Uri) {
        val resolver = getApplication<Application>().contentResolver
        val destination = folder
        perform { api ->
            val (name, bytes) = withContext(Dispatchers.IO) {
                var name = "Import-${System.currentTimeMillis()}.bin"
                resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use { cursor ->
                    if (cursor.moveToFirst()) {
                        cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME).takeIf { it >= 0 }?.let { name = cursor.getString(it) }
                        cursor.getColumnIndex(OpenableColumns.SIZE).takeIf { it >= 0 && !cursor.isNull(it) }?.let {
                            require(cursor.getLong(it) <= InputRules.MAX_BYTES) { "Files must be 25 MiB or smaller." }
                        }
                    }
                }
                val bytes = requireNotNull(resolver.openInputStream(uri)).use { stream ->
                    val output = java.io.ByteArrayOutputStream()
                    val buffer = ByteArray(8192)
                    while (true) {
                        val length = stream.read(buffer); if (length < 0) break
                        InputRules.size(output.size() + length); output.write(buffer, 0, length)
                    }
                    output.toByteArray()
                }
                name to bytes
            }
            api.upload(name, bytes, destination)
        }
    }
    fun download(item: LibraryItem) {
        if (busy) return
        busy = true; error = null; activity("share")
        viewModelScope.launch {
            try { share = withContext(Dispatchers.IO) { SharePayload.prepare(item.name, client.download(item.id)) } }
            catch (failure: Exception) { error = failure.message }
            finally { busy = false }
        }
    }
}
