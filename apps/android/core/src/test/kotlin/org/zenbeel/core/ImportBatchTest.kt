// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import java.io.IOException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.async
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

private class ImportTransport : HttpTransport {
    val sent = mutableListOf<HttpRequest>()
    override suspend fun send(request: HttpRequest): HttpResult {
        sent += request
        return when (request.url.path) {
            "/api/v1/session" -> HttpResult(200, """{"csrf":"token","mode":"local","capabilities":["upload-idempotency-v1"]}""".toByteArray())
            "/api/v1/rum" -> HttpResult(202, byteArrayOf())
            else -> throw IOException("response unavailable")
        }
    }
    val files get() = sent.filter { it.url.path == "/api/v1/files" }
}

class ImportBatchTest {
    @get:Rule val temporary = TemporaryFolder()
    private val folder = LibraryItem("a1111111-1111-4111-8111-111111111111", "Receipts", "folder")
    private fun store() = FileUploadQueue(temporary.newFolder().toPath(), EnvelopeUploadCipher(QueueTestMaster()))

    @Test fun selectionLoadsOneOriginalAtATimeAndSkipCancelNeverSend() = runBlocking {
        val transport = ImportTransport(); val api = LibraryClient("http://127.0.0.1:7140", transport)
        val transfers = TransferSession(store()); transfers.recover()
        val selected = mutableListOf("a", "b", "c"); val opened = mutableListOf<String>()
        val batch = ImportBatch(selected, api, transfers, folder.id, listOf(folder)) { source ->
            opened += source; ImportFile("$source.txt", byteArrayOf(1, 2, 3))
        }
        selected.clear()
        assertTrue(opened.isEmpty()); assertEquals(3, batch.remaining)
        assertTrue(batch.review()); assertTrue(batch.review())
        assertEquals(listOf("a"), opened); assertEquals(folder.id, batch.draft!!.folder)
        assertTrue(batch.skip()); assertEquals(listOf("a", "b"), opened)
        assertEquals(2, batch.position); assertEquals(2, batch.remaining)
        assertTrue(batch.cancel()); assertFalse(batch.hasRemaining); assertNull(batch.draft)
        assertFalse(batch.review()); assertTrue(transport.files.isEmpty())
    }

    @Test fun invalidSelectionsAreRejectedBeforeOpeningAnySource() = runBlocking {
        val api = LibraryClient("http://127.0.0.1:7140", ImportTransport()); val transfers = TransferSession(store())
        for (sources in listOf(emptyList(), listOf("a", "a"), (1..6).map(Int::toString))) {
            assertThrows(ClientException::class.java) {
                ImportBatch(sources, api, transfers) { error("Must not open") }
            }
        }
        assertEquals(5, ImportBatch((1..5).toList(), api, transfers) { ImportFile("x", byteArrayOf()) }.total)
    }

    @Test fun unreadableSourceStaysSelectedForRetryOrSkip() = runBlocking {
        val transport = ImportTransport(); val api = LibraryClient("http://127.0.0.1:7140", transport)
        val transfers = TransferSession(store()); transfers.recover()
        var fail = true; val opened = mutableListOf<String>()
        val batch = ImportBatch(listOf("bad", "good"), api, transfers) {
            opened += it; if (fail) throw IOException("Provider permission expired")
            ImportFile("$it.txt", byteArrayOf(9))
        }
        assertFalse(batch.review()); assertEquals(1, batch.position); assertNotNull(batch.error)
        assertNull(batch.draft); assertEquals(2, batch.remaining)
        fail = false; assertTrue(batch.review()); assertEquals(listOf("bad", "bad"), opened)
        assertTrue(batch.skip()); assertEquals("good.txt", batch.draft!!.name)
        batch.cancel(); assertTrue(transport.files.isEmpty())
    }

    @Test fun saveHandsOffExactReviewedBytesAndCancelKeepsAcceptedCopies() = runBlocking {
        val transport = ImportTransport(); val api = LibraryClient("http://127.0.0.1:7140", transport)
        val queue = store(); val transfers = TransferSession(queue); transfers.recover()
        val bytes = byteArrayOf(0, 7, 9); val opened = mutableListOf<String>()
        val batch = ImportBatch(listOf("first", "second", "third"), api, transfers, folder.id, listOf(folder)) {
            opened += it; ImportFile("$it.txt", bytes)
        }
        batch.review(); bytes.fill(4)
        assertFalse(batch.save("bad/name", folder.id)); assertEquals(1, batch.position)
        assertTrue(transport.files.isEmpty()); assertEquals("first.txt", batch.draft!!.name)
        assertTrue(batch.save("renamed.txt", folder.id)); assertEquals("second.txt", batch.draft!!.name)
        val first = queue.load(queue.list().single().key)!!
        assertEquals("renamed.txt", first.request.name); assertEquals(folder.id, first.request.folder)
        assertTrue(first.request.body().toList().windowed(3).any { it == listOf<Byte>(0, 7, 9) })
        assertTrue(batch.save("second.txt", null)); assertEquals(2, queue.list().size)
        assertEquals(1, transport.files.size)
        batch.cancel(); assertEquals(2, queue.list().size)
        val reopened = TransferSession(queue); reopened.recover()
        assertEquals(2, reopened.pendingCount); assertEquals(1, transport.files.size)
        assertEquals(first.request.id, reopened.items.value.first().entry.requestId)
    }

    @Test fun fullQueuePausesRemainingSelectionWithoutReadingOrDroppingIt() = runBlocking {
        val transport = ImportTransport(); val api = LibraryClient("http://127.0.0.1:7140", transport)
        val queue = store()
        repeat(4) { queue.save(RetainedUpload(api.workspace, "All files", UploadRequest("old-$it", byteArrayOf(1)))) }
        val transfers = TransferSession(queue); transfers.recover(); val opened = mutableListOf<String>()
        val batch = ImportBatch(listOf("a", "b"), api, transfers) { opened += it; ImportFile(it, byteArrayOf(8)) }
        batch.review(); assertTrue(batch.save("a", null))
        assertEquals(listOf("a"), opened); assertEquals(1, batch.remaining); assertNull(batch.draft); assertNotNull(batch.error)
        assertFalse(batch.review()); assertEquals(listOf("a"), opened)
        transfers.discard(transfers.items.value.first().id)
        assertTrue(batch.review()); assertEquals(listOf("a", "b"), opened)
        assertTrue(transport.files.isEmpty())
    }

    @Test fun byteCapacityRejectionKeepsReviewAndOversizedSourcesCanBeSkipped() = runBlocking {
        val transport = ImportTransport(); val api = LibraryClient("http://127.0.0.1:7140", transport)
        val queue = store()
        for (size in listOf(InputRules.MAX_BYTES, InputRules.MAX_BYTES - 1)) {
            queue.save(RetainedUpload(api.workspace, "All files", UploadRequest("old-$size", ByteArray(size))))
        }
        val transfers = TransferSession(queue); transfers.recover()
        val batch = ImportBatch(listOf("too-big", "two-bytes"), api, transfers) {
            ImportFile(it, ByteArray(if (it == "too-big") InputRules.MAX_BYTES + 1 else 2))
        }
        assertFalse(batch.review()); assertEquals(2, batch.remaining)
        assertTrue(batch.skip()); assertFalse(batch.save("two-bytes", null))
        assertEquals(1, batch.remaining); assertEquals(2, batch.draft!!.size); assertEquals(2, queue.list().size)
        assertTrue(transport.files.isEmpty())
    }

    @Test fun aBusyReadCannotBeSkippedCancelledOrStartedTwice() = runBlocking {
        val api = LibraryClient("http://127.0.0.1:7140", ImportTransport()); val transfers = TransferSession(store()); transfers.recover()
        val entered = CompletableDeferred<Unit>(); val release = CompletableDeferred<Unit>(); var reads = 0
        val batch = ImportBatch(listOf("a", "b"), api, transfers) {
            reads++; entered.complete(Unit); release.await(); ImportFile(it, byteArrayOf())
        }
        val reading = async { batch.review() }; entered.await()
        assertFalse(batch.cancel()); assertFalse(batch.skip()); assertFalse(batch.review())
        release.complete(Unit); assertTrue(reading.await()); assertEquals(1, reads)
        assertEquals(2, batch.remaining); assertEquals("a", batch.draft!!.name)
    }

    @Test fun reviewEditsSurvivePauseAndStaleViewsCannotEditTheNextFile() = runBlocking {
        val transport = ImportTransport(); val api = LibraryClient("http://127.0.0.1:7140", transport)
        val transfers = TransferSession(store()); transfers.recover()
        val batch = ImportBatch(listOf("a", "b"), api, transfers, folders = listOf(folder)) { ImportFile(it, byteArrayOf(1)) }
        batch.review(); val first = batch.draft!!
        assertTrue(batch.edit(first, "renamed.txt", folder.id))
        batch.review(); assertEquals("renamed.txt", batch.reviewName); assertEquals(folder.id, batch.reviewFolder)
        batch.skip(); assertFalse(batch.edit(first, "stale.txt", null))
        assertEquals("b", batch.reviewName); assertNull(batch.reviewFolder)
        assertTrue(transport.files.isEmpty())
    }
}
