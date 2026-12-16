// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.app

import androidx.test.platform.app.InstrumentationRegistry
import java.io.IOException
import java.security.KeyStore
import java.security.MessageDigest
import java.util.UUID
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test
import org.zenbeel.core.EnvelopeUploadCipher
import org.zenbeel.core.FileUploadJournal
import org.zenbeel.core.FileUploadQueue
import org.zenbeel.core.InputRules
import org.zenbeel.core.ImportBatch
import org.zenbeel.core.ImportFile
import org.zenbeel.core.HttpResult
import org.zenbeel.core.HttpTransport
import org.zenbeel.core.LibraryClient
import org.zenbeel.core.RetainedUpload
import org.zenbeel.core.TransferSession
import org.zenbeel.core.UploadRequest

class UploadKeyStoreTest {
    @Test fun batchReviewAndSaveOfTwoMaximumFilesFitsTheDeviceHeap() = runBlocking {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val alias = "org.zenbeel.test.upload.${UUID.randomUUID()}"
        val directory = context.noBackupFilesDir.resolve("batch-test-${UUID.randomUUID()}")
        val keys = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        var attempts = 0
        val client = LibraryClient("http://127.0.0.1:7140", HttpTransport { request ->
            when (request.url.path) {
                "/api/v1/session" -> HttpResult(200, """{"csrf":"fixture","mode":"local","capabilities":["upload-idempotency-v1"]}""".toByteArray())
                "/api/v1/rum" -> HttpResult(202, byteArrayOf())
                else -> {
                    attempts++
                    assertEquals(InputRules.MAX_BYTES, request.body.count { it == 42.toByte() })
                    throw IOException("Fixture withheld the upload response")
                }
            }
        })
        try {
            val queue = FileUploadQueue(directory.toPath(), EnvelopeUploadCipher(AndroidUploadKeyProtector(alias)))
            val transfers = TransferSession(queue); assertTrue(transfers.recover())
            val batch = ImportBatch(listOf(1, 2), client, transfers) {
                ImportFile("limit-$it.bin", ByteArray(InputRules.MAX_BYTES) { 42 })
            }
            assertTrue(batch.review())
            saveDisplayedMaximum(batch, "limit-1.bin")
            assertEquals(2, batch.position)
            saveDisplayedMaximum(batch, "limit-2.bin")
            assertFalse(batch.hasRemaining)
            assertEquals("The second accepted file must wait for explicit Resume", 1, attempts)
            assertEquals(50L * 1024 * 1024, queue.list().sumOf { it.size.toLong() })
            val recovered = TransferSession(queue); assertTrue(recovered.recover())
            assertEquals(2, recovered.pendingCount)
        } finally { keys.deleteEntry(alias); directory.deleteRecursively() }
    }

    private suspend fun saveDisplayedMaximum(batch: ImportBatch<Int>, name: String) {
        // A rendered review still references its draft while Save reads the next
        // source. Keep that reference alive to exercise the actual overlap.
        val displayed = batch.draft!!
        assertTrue(batch.save(name, null))
        assertEquals(InputRules.MAX_BYTES, displayed.size)
    }

    @Test fun twoMaximumUploadsCanBeQueuedAndRecoveredWithinTheDeviceHeap() = runBlocking {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val alias = "org.zenbeel.test.upload.${UUID.randomUUID()}"
        val directory = context.noBackupFilesDir.resolve("queue-test-${UUID.randomUUID()}")
        val keys = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        try {
            val queue = FileUploadQueue(directory.toPath(), EnvelopeUploadCipher(AndroidUploadKeyProtector(alias)))
            val ids = (1..2).map { enqueueMaximum(queue, it) }
            val reopened = FileUploadQueue(directory.toPath(), EnvelopeUploadCipher(AndroidUploadKeyProtector(alias)))
            val entries = reopened.list()
            assertEquals(ids, entries.map { it.requestId })
            assertEquals(50L * 1024 * 1024, entries.sumOf { it.size.toLong() })
            for (entry in entries) {
                assertEquals(InputRules.MAX_BYTES, reopened.load(entry.key)!!.request.size)
                reopened.clear(entry.key, entry.requestId)
            }
            assertTrue(reopened.list().isEmpty())
        } finally { keys.deleteEntry(alias); directory.deleteRecursively() }
    }

    private suspend fun enqueueMaximum(queue: FileUploadQueue, number: Int): String {
        val upload = RetainedUpload("http://127.0.0.1:7140", "All files",
            UploadRequest("limit-$number.bin", ByteArray(InputRules.MAX_BYTES) { (it % 251).toByte() }))
        return queue.save(upload).requestId!!
    }

    @Test fun maximumUploadReopensWithExactBytesWithinTheDeviceHeap() = runBlocking {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val alias = "org.zenbeel.test.upload.${UUID.randomUUID()}"
        val directory = context.noBackupFilesDir.resolve("journal-test-${UUID.randomUUID()}")
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        try {
            val original = RetainedUpload("http://127.0.0.1:7140", "All files",
                UploadRequest("limit.bin", ByteArray(InputRules.MAX_BYTES) { (it % 251).toByte() }))
            val expected = MessageDigest.getInstance("SHA-256").digest(original.encode())
            val journal = FileUploadJournal(directory.toPath(), EnvelopeUploadCipher(AndroidUploadKeyProtector(alias)))
            journal.save(original)
            // A new journal instance must also validate an already-published
            // full-size request without relying on an in-memory fingerprint.
            FileUploadJournal(directory.toPath(), EnvelopeUploadCipher(AndroidUploadKeyProtector(alias))).save(original)
            val reopened = FileUploadJournal(directory.toPath(), EnvelopeUploadCipher(AndroidUploadKeyProtector(alias)))
            val recovered = reopened.load()!!
            assertEquals(InputRules.MAX_BYTES, recovered.request.size)
            assertEquals(original.request.id, recovered.request.id)
            assertArrayEquals(expected, MessageDigest.getInstance("SHA-256").digest(recovered.encode()))
            reopened.clear(original.request.id)
            assertNull(reopened.load())
        } finally { store.deleteEntry(alias); directory.deleteRecursively() }
    }

    @Test fun deviceKeyReopensTheJournalAndMissingKeysNeverResetIt() = runBlocking {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val alias = "org.zenbeel.test.upload.${UUID.randomUUID()}"
        val directory = context.noBackupFilesDir.resolve("journal-test-${UUID.randomUUID()}")
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val original = RetainedUpload("http://127.0.0.1:7140", "All files", UploadRequest("private.txt", byteArrayOf(0, 1, -1, 13)))
        try {
            val journal = FileUploadJournal(directory.toPath(), EnvelopeUploadCipher(AndroidUploadKeyProtector(alias)))
            assertNull(journal.load())
            assertFalse(store.containsAlias(alias))
            journal.save(original)
            assertTrue(store.containsAlias(alias))
            val encrypted = directory.resolve("pending.enc").readBytes()
            val reopened = FileUploadJournal(directory.toPath(), EnvelopeUploadCipher(AndroidUploadKeyProtector(alias)))
            assertArrayEquals(original.encode(), reopened.load()!!.encode())
            store.deleteEntry(alias)
            assertThrows(Exception::class.java) { runBlocking { reopened.load() } }
            assertFalse("Recovery must not replace a missing device key", store.containsAlias(alias))
            assertArrayEquals(encrypted, directory.resolve("pending.enc").readBytes())
            reopened.clear(null)
            assertNull(reopened.load())
        } finally { store.deleteEntry(alias); directory.deleteRecursively() }
    }
}
