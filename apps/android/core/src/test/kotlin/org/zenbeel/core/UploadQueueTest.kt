// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import java.nio.file.Files
import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

internal class QueueTestMaster : UploadKeyProtector {
    private val key = SecretKeySpec(ByteArray(32) { 19 }, "AES")
    override fun wrap(key: ByteArray, associatedData: ByteArray): ByteArray {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, this.key); cipher.updateAAD(associatedData)
        return cipher.iv + cipher.doFinal(key)
    }
    override fun unwrap(wrapped: ByteArray, associatedData: ByteArray): ByteArray {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(128, wrapped.copyOfRange(0, 12)))
        cipher.updateAAD(associatedData)
        return cipher.doFinal(wrapped.copyOfRange(12, wrapped.size))
    }
}

class UploadQueueTest {
    @get:Rule val temporary = TemporaryFolder()
    private fun cipher() = EnvelopeUploadCipher(QueueTestMaster())
    private fun upload(name: String, size: Int = 8, workspace: String = "http://127.0.0.1:7140") =
        RetainedUpload(workspace, "All files", UploadRequest(name, ByteArray(size) { 7 }))

    @Test fun listingAndAddingFilesAvoidRepeatedDecryptionButDetectCiphertextChanges() = runBlocking {
        val root = temporary.newFolder().toPath()
        val calls = java.util.concurrent.atomic.AtomicInteger()
        val original = cipher()
        val counted = object : UploadCipher {
            override fun seal(plaintext: ByteArray) = original.seal(plaintext)
            override fun open(ciphertext: ByteArray): ByteArray { calls.incrementAndGet(); return original.open(ciphertext) }
            override fun keyAccessCheck(ciphertext: ByteArray) = original.keyAccessCheck(ciphertext)
        }
        val queue = FileUploadQueue(root, counted)
        val first = queue.save(upload("first.txt")); queue.save(upload("second.txt"))
        queue.list(); queue.list()
        assertEquals("Listing authenticated metadata must not repeatedly decrypt file bodies", 0, calls.get())
        val path = root.resolve(first.key).resolve("pending.enc")
        val valid = Files.readAllBytes(path)
        Files.write(path, valid.copyOf().also { it[it.lastIndex] = (it.last().toInt() xor 1).toByte() })
        assertTrue(queue.list().first().blocked)
        assertEquals(1, calls.get())
        Files.write(path, valid)
        assertFalse(queue.list().first().blocked)
        val reopened = FileUploadQueue(root, counted)
        reopened.list()
        val inspected = calls.get(); reopened.list()
        assertEquals(inspected, calls.get())
    }

    @Test fun cachedMetadataCannotHideAnUnavailableDeviceKeyOrPermitAnotherSave() = runBlocking {
        val master = QueueTestMaster()
        var locked = false
        var wraps = 0
        val protector = object : UploadKeyProtector {
            override fun wrap(key: ByteArray, associatedData: ByteArray): ByteArray {
                wraps++; return master.wrap(key, associatedData)
            }
            override fun unwrap(wrapped: ByteArray, associatedData: ByteArray): ByteArray {
                check(!locked) { "Device key unavailable" }
                return master.unwrap(wrapped, associatedData)
            }
        }
        val root = temporary.newFolder().toPath()
        val queue = FileUploadQueue(root, EnvelopeUploadCipher(protector))
        val first = queue.save(upload("keep.txt"))
        val encrypted = Files.readAllBytes(root.resolve(first.key).resolve("pending.enc"))
        locked = true
        assertTrue(queue.list().single().blocked)
        assertThrows(Exception::class.java) { runBlocking { queue.save(upload("must-not-save.txt")) } }
        assertEquals("A missing device key must not be replaced during another save", 1, wraps)
        assertArrayEquals(encrypted, Files.readAllBytes(root.resolve(first.key).resolve("pending.enc")))
        locked = false
        assertEquals(listOf(first), queue.list())
    }

    @Test fun fiveEncryptedRecordsReopenInOrderAndSixthCannotReplaceAny() = runBlocking {
        val root = temporary.newFolder().toPath(); val queue = FileUploadQueue(root, cipher())
        val requests = (1..5).map { upload("private-$it.txt") }
        val entries = requests.map { queue.save(it) }
        assertEquals(requests.map { it.request.id }, queue.list().map { it.requestId })
        assertThrows(Exception::class.java) { runBlocking { queue.save(upload("overflow.txt")) } }
        val reopened = FileUploadQueue(root, cipher())
        assertEquals(entries, reopened.list())
        entries.zip(requests).forEach { (entry, request) ->
            assertArrayEquals(request.encode(), reopened.load(entry.key)!!.encode())
            val bytes = Files.readAllBytes(root.resolve(entry.key).resolve("pending.enc"))
            assertFalse(bytes.toString(Charsets.ISO_8859_1).contains("private-"))
        }
    }

    @Test fun fiftyMiBLimitIsInclusiveAndWorkspaceCannotChange() = runBlocking {
        val queue = FileUploadQueue(temporary.newFolder().toPath(), cipher())
        repeat(2) { queue.save(upload("limit-$it.bin", InputRules.MAX_BYTES)) }
        assertEquals(50L * 1024 * 1024, queue.list().sumOf { it.size.toLong() })
        assertThrows(Exception::class.java) { runBlocking { queue.save(upload("one-byte.bin", 1)) } }
        assertThrows(Exception::class.java) { runBlocking { queue.save(upload("other.txt", workspace = "http://127.0.0.1:7170")) } }
        assertEquals(2, queue.list().size)
    }

    @Test fun legacyRecordIsRecoveredWithoutRewritingItsCiphertextOrIdentity() = runBlocking {
        val root = temporary.newFolder().toPath(); val legacy = upload("v007.txt")
        FileUploadJournal(root, cipher()).save(legacy)
        val original = Files.readAllBytes(root.resolve("pending.enc"))
        val queue = FileUploadQueue(root, cipher()); val first = queue.list().single()
        assertEquals(legacy.request.id, first.requestId)
        assertArrayEquals(legacy.encode(), queue.load(first.key)!!.encode())
        queue.save(upload("v008.txt"))
        assertArrayEquals(original, Files.readAllBytes(root.resolve("pending.enc")))
        queue.clear(first.key, legacy.request.id)
        assertEquals("v008.txt", queue.list().single().name)
    }

    @Test fun corruptEntryIsIsolatedAndDiscardCannotRemoveAChangedRecord() = runBlocking {
        val root = temporary.newFolder().toPath(); val queue = FileUploadQueue(root, cipher())
        val first = queue.save(upload("damaged.txt")); val second = queue.save(upload("healthy.txt"))
        val path = root.resolve(first.key).resolve("pending.enc")
        val valid = Files.readAllBytes(path)
        val damaged = valid.copyOf().also { it[it.lastIndex] = (it.last().toInt() xor 1).toByte() }
        Files.write(path, damaged)
        val entries = queue.list()
        assertTrue(entries.first().blocked); assertFalse(entries.last().blocked)
        assertEquals("healthy.txt", queue.load(second.key)!!.request.name)
        assertThrows(Exception::class.java) { runBlocking { queue.save(upload("new.txt")) } }
        Files.write(path, valid)
        assertThrows(Exception::class.java) { runBlocking { queue.clear(first.key, null) } }
        Files.write(path, damaged); queue.clear(first.key, null)
        assertEquals(listOf(second), queue.list())
    }

    @Test fun retryIsIdempotentAndRemovingAnItemPreservesFifoOrder(): Unit = runBlocking {
        val queue = FileUploadQueue(temporary.newFolder().toPath(), cipher())
        val first = upload("first.txt"); val a = queue.save(first)
        val b = queue.save(upload("second.txt"))
        assertEquals(a, queue.save(first)); assertEquals(2, queue.list().size)
        queue.clear(a.key, a.requestId); queue.clear(a.key, a.requestId)
        val c = queue.save(upload("third.txt"))
        assertEquals(listOf(b, c), queue.list())
        assertThrows(Exception::class.java) { runBlocking { queue.load("../outside") } }
        assertThrows(Exception::class.java) { runBlocking { queue.clear("../outside", null) } }
    }

    @Test fun independentWritersCannotExceedTheQueueCapacity() = runBlocking {
        val root = temporary.newFolder().toPath()
        val saved = coroutineScope {
            (1..9).map { number -> async { runCatching { FileUploadQueue(root, cipher()).save(upload("$number.txt")) }.isSuccess } }.map { it.await() }
        }
        assertEquals(5, saved.count { it })
        assertEquals(5, FileUploadQueue(root, cipher()).list().size)
    }

    @Test fun anInconsistentRecoveredWorkspaceIsRejectedWithoutRemovingRecords() = runBlocking {
        val root = temporary.newFolder().toPath(); val queue = FileUploadQueue(root, cipher())
        val first = queue.save(upload("original.txt"))
        val foreign = upload("foreign.txt", workspace = "http://127.0.0.1:7170")
        val key = "queue-00000000000000000002-" + foreign.request.id
        FileUploadJournal(root.resolve(key), cipher()).save(foreign)
        assertThrows(Exception::class.java) { runBlocking { queue.list() } }
        assertTrue(Files.exists(root.resolve(first.key).resolve("pending.enc")))
        assertTrue(Files.exists(root.resolve(key).resolve("pending.enc")))
    }

    @Test fun duplicateIdsAndExcessBytesFailRecoveryWithoutDeletingRecords() = runBlocking {
        for (duplicate in listOf(true, false)) {
            val root = temporary.newFolder().toPath()
            val original = upload("retained.bin", if (duplicate) 8 else InputRules.MAX_BYTES)
            for (index in 1..3) {
                val value = if (duplicate) original else upload("retained-$index.bin", InputRules.MAX_BYTES)
                val key = "queue-" + "%020d".format(index) + "-" + value.request.id
                FileUploadJournal(root.resolve(key), cipher()).save(value)
            }
            val before = Files.walk(root).use { paths -> paths.filter { it.fileName.toString() == "pending.enc" }.count() }
            assertThrows(Exception::class.java) { runBlocking { FileUploadQueue(root, cipher()).list() } }
            assertEquals(before, Files.walk(root).use { paths -> paths.filter { it.fileName.toString() == "pending.enc" }.count() })
        }
    }
}
