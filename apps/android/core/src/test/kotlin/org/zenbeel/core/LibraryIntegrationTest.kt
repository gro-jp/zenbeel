// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import java.util.UUID
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test

class LibraryIntegrationTest {
    @Test fun textPreviewsPreserveOriginalsAndRespectTrash() = runBlocking {
        val client = LibraryClient(requireNotNull(System.getenv("ZENBEEL_MOBILE_URL")))
        listOf(byteArrayOf() to 200, "家族 🦀\r\n\t<em>literal</em>".toByteArray() to 200,
            byteArrayOf(0, -1) to 415, ByteArray(TextPreview.MAX_BYTES + 1) { 97 } to 413).forEach { (bytes, status) ->
            val item = client.upload("KotlinPreview-" + UUID.randomUUID() + ".txt", bytes)
            if (status == 200) {
                val preview = client.preview(item.id)
                assertEquals(item.id, preview.id); assertEquals(item.name, preview.name); assertEquals(item.byteSize, preview.byteSize)
                assertArrayEquals(bytes, preview.text.toByteArray())
            } else {
                try { client.preview(item.id); fail("Unsupported preview must fail") }
                catch (failure: ClientException) { assertEquals(status, failure.status) }
            }
            assertArrayEquals(bytes, client.download(item.id))
            client.trash(item.id)
            try { client.preview(item.id); fail("Trash must remain inaccessible") }
            catch (failure: ClientException) { assertEquals(404, failure.status) }
        }
    }

    @Test fun lostResponseRetryKeepsOneFileAndItsOriginalReceipt() = runBlocking {
        val address = requireNotNull(System.getenv("ZENBEEL_MOBILE_URL"))
        val network = UrlTransport()
        var lost = false
        val keys = mutableListOf<String?>()
        val client = LibraryClient(address, HttpTransport { request ->
            val response = network.send(request)
            if (request.url.path == "/api/v1/files" && response.status == 200) {
                keys += request.headers["Idempotency-Key"]
                if (!lost) { lost = true; throw java.io.IOException("Successful response was lost") }
            }
            response
        })
        val prefix = "KotlinRetry-${UUID.randomUUID()}"
        client.createFolder(prefix)
        val folder = client.library().folders.first { it.name == prefix }
        val bytes = byteArrayOf(0, -1, 10, 42, 99)
        val request = UploadRequest("$prefix.bin", bytes, folder.id)
        val session = UploadSession(RecoveryJournal())
        assertFalse(session.submit(client, request, folder.name))
        assertTrue(session.hasPending)
        val saved = client.library(folder = folder.id).items.single { it.name == request.name }
        assertTrue(session.retry())
        assertEquals(saved, session.state.value.receipt)
        assertEquals(listOf(request.id, request.id), keys)
        assertEquals(1, client.library(folder = folder.id).items.size)
        client.rename(saved.id, "$prefix-renamed.bin")
        assertEquals(saved, client.upload(request))
        assertEquals("$prefix-renamed.bin", client.library(folder = folder.id).items.single().name)
        assertArrayEquals(bytes, client.download(saved.id))
        client.move(saved.id, null); client.trash(saved.id); client.trash(folder.id)
    }

    @Test fun fileLifecycle() = runBlocking {
        val address = requireNotNull(System.getenv("ZENBEEL_MOBILE_URL")) { "Integration server is required" }
        val client = LibraryClient(address)
        val prefix = "Kotlin-${UUID.randomUUID()}"
        client.createFolder(prefix)
        val folder = client.library().folders.first { it.name == prefix }
        val bytes = byteArrayOf(0, -1, 13, 10, 99)
        client.upload("$prefix.bin", bytes)
        val file = client.library(search = "$prefix.bin").items.first { it.kind == "file" }
        assertArrayEquals(bytes, client.download(file.id))
        client.rename(file.id, "$prefix-renamed.bin")
        client.move(file.id, folder.id)
        assertTrue(client.library(folder = folder.id).items.any { it.id == file.id && it.name == "$prefix-renamed.bin" })
        client.trash(file.id)
        assertTrue(client.library(trash = true).items.any { it.id == file.id })
        client.restore(file.id)
        assertArrayEquals(bytes, client.download(file.id))
        try { client.trash(folder.id); fail("nonempty folders must be rejected") }
        catch (failure: ClientException) { assertEquals(409, failure.status) }
        client.move(file.id, null)
        client.trash(file.id); client.trash(folder.id)
    }
}
