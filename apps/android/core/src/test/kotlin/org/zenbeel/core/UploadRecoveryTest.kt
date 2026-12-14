// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import java.io.IOException
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.*
import org.junit.Test

private const val recoveryFolder = "11111111-1111-4111-8111-111111111111"
private const val recoveryName = "Private-家族.txt"
internal class RecoveryJournal : UploadJournal {
    var bytes: ByteArray? = null
    var failLoad = false
    var failSave = false
    var failClear = false
    var failAfterSave = false
    var saves = 0
    override suspend fun load(): RetainedUpload? {
        if (failLoad) throw IOException("key unavailable")
        return bytes?.let(RetainedUpload::decode)
    }
    override suspend fun save(upload: RetainedUpload) {
        saves++
        if (failSave) throw IOException("disk full")
        val encoded = upload.encode()
        check(bytes == null || bytes!!.contentEquals(encoded)) { "occupied upload journal" }
        bytes = encoded
        if (failAfterSave) throw IOException("directory sync failed")
    }
    override suspend fun clear(requestId: String?) {
        if (failClear) throw IOException("cannot remove retained copy")
        if (requestId != null && bytes != null) check(RetainedUpload.decode(bytes!!).request.id == requestId)
        bytes = null
    }
}
private class RecoveryTransport(var failUpload: Boolean = false) : HttpTransport {
    val requests = mutableListOf<HttpRequest>()
    var beforeUpload: (() -> Unit)? = null
    val uploads get() = requests.filter { it.url.path == "/api/v1/files" }
    fun actions(name: String) = requests.count { it.url.path == "/api/v1/rum" &&
        Json.parseToJsonElement(it.body.decodeToString()).jsonObject["action"]?.jsonPrimitive?.content == name }
    override suspend fun send(request: HttpRequest): HttpResult {
        requests += request
        return when (request.url.path) {
            "/api/v1/session" -> HttpResult(200, """{"csrf":"token","mode":"local","capabilities":["upload-idempotency-v1"]}""".toByteArray())
            "/api/v1/rum" -> HttpResult(202, byteArrayOf())
            "/api/v1/files" -> {
                beforeUpload?.invoke()
                if (failUpload) throw IOException("committed response lost")
                HttpResult(200, """{"id":"22222222-2222-4222-8222-222222222222","parent_id":"$recoveryFolder","name":"$recoveryName","kind":"file","byte_size":4,"trashed_at":null}""".toByteArray())
            }
            else -> throw IOException("unexpected request")
        }
    }
}

class UploadRecoveryTest {
    private fun request() = UploadRequest(recoveryName, byteArrayOf(0, 1, 2, 3), recoveryFolder)
    private fun retained(request: UploadRequest = request()) = RetainedUpload("http://127.0.0.1:7140", "Receipts", request)
    private fun client(transport: RecoveryTransport) = LibraryClient("http://127.0.0.1:7140", transport)

    @Test fun recordRoundTripRetainsIdentityExactBytesAndWorkspace() {
        val source = byteArrayOf(0, 1, 2, 3)
        val original = retained(UploadRequest(recoveryName, source, recoveryFolder))
        source.fill(99)
        val recovered = RetainedUpload.decode(original.encode())
        assertEquals(original.workspace, recovered.workspace)
        assertEquals("Receipts", recovered.destination)
        assertEquals(original.request.id, recovered.request.id)
        assertEquals(original.request.name, recovered.request.name)
        assertEquals(recoveryFolder, recovered.request.folder)
        assertArrayEquals(original.request.body(), recovered.request.body())
        assertThrows(ClientException::class.java) { RetainedUpload("https://example.com", "Receipts", request()) }
        assertThrows(ClientException::class.java) { RetainedUpload("http://127.0.0.1:7140", "bad/name", request()) }
    }

    @Test fun malformedTruncatedAndOversizedRecordsAreRejected() {
        val valid = retained().encode()
        val wrongVersion = valid.copyOf().also { it[0] = 0 }
        for (bytes in listOf(byteArrayOf(), ByteArray(12), wrongVersion, valid.copyOf(valid.size - 1), valid + 0)) {
            assertThrows(ClientException::class.java) { RetainedUpload.decode(bytes) }
        }
        val limit = retained(UploadRequest("limit.bin", ByteArray(InputRules.MAX_BYTES)))
        assertEquals(InputRules.MAX_BYTES, RetainedUpload.decode(limit.encode()).request.size)
        assertThrows(ClientException::class.java) { RetainedUpload.decode(ByteArray(InputRules.MAX_BYTES + 65536)) }
    }

    @Test fun reopenRequiresExplicitRetryAndReusesTheOriginalRequestAndWorkspace() = runBlocking {
        val journal = RecoveryJournal()
        val firstTransport = RecoveryTransport(failUpload = true)
        val draft = request()
        firstTransport.beforeUpload = { assertNotNull("persist before the network attempt", journal.bytes) }
        val first = UploadSession(journal)
        assertFalse(first.submit(client(firstTransport), draft, "Receipts"))
        val stored = journal.bytes!!.copyOf()
        val transport = RecoveryTransport()
        val opened = mutableListOf<String>()
        val reopened = UploadSession(journal) { address -> opened += address; LibraryClient(address, transport) }
        assertTrue(reopened.hasPending)
        assertTrue(reopened.recover())
        assertEquals(listOf("http://127.0.0.1:7140"), opened)
        assertEquals(UploadPhase.FAILED, reopened.state.value.phase)
        assertEquals("http://127.0.0.1:7140", reopened.state.value.workspace)
        assertTrue(transport.uploads.isEmpty())
        assertArrayEquals(stored, journal.bytes)
        assertFalse(reopened.submit(LibraryClient("http://127.0.0.1:7170", transport), request()))
        assertTrue(reopened.retry())
        assertEquals(draft.id, transport.uploads.single().headers["Idempotency-Key"])
        assertArrayEquals(firstTransport.uploads.single().body, transport.uploads.single().body)
        assertNull(journal.bytes)
        assertFalse(reopened.hasPending)
    }

    @Test fun aFailedDurabilityBarrierPreventsTransmissionAndRetryKeepsItsIdentity() = runBlocking {
        val journal = RecoveryJournal().apply { failSave = true }
        val transport = RecoveryTransport()
        val draft = request()
        val session = UploadSession(journal)
        assertFalse(session.submit(client(transport), draft))
        assertTrue(transport.uploads.isEmpty())
        assertTrue(session.hasPending)
        journal.failSave = false
        transport.beforeUpload = { assertNotNull(journal.bytes) }
        assertTrue(session.retry())
        assertEquals(draft.id, transport.uploads.single().headers["Idempotency-Key"])
        assertEquals(2, journal.saves)
    }

    @Test fun anInterruptedCommitCanBeRecoveredWithoutReplacingTheRecord() = runBlocking {
        val journal = RecoveryJournal().apply { failAfterSave = true }
        val transport = RecoveryTransport()
        val draft = request()
        assertFalse(UploadSession(journal).submit(client(transport), draft))
        assertTrue(transport.uploads.isEmpty())
        val stored = journal.bytes!!.copyOf()
        val reopened = UploadSession(journal) { LibraryClient(it, transport) }
        assertTrue(reopened.recover())
        assertArrayEquals(stored, journal.bytes)
        assertTrue(reopened.retry())
        assertEquals(draft.id, transport.uploads.single().headers["Idempotency-Key"])
        assertEquals(1, journal.saves)
    }

    @Test fun unavailableRecoveryBlocksReplacementAndCanBeRetriedWithoutSending() = runBlocking {
        val journal = RecoveryJournal().apply { bytes = retained().encode(); failLoad = true }
        val original = journal.bytes!!.copyOf()
        val transport = RecoveryTransport()
        val session = UploadSession(journal) { LibraryClient(it, transport) }
        assertFalse(session.recover())
        assertEquals(UploadPhase.BLOCKED, session.state.value.phase)
        assertTrue(session.hasPending)
        assertFalse(session.submit(client(transport), request()))
        assertFalse(session.retry())
        assertArrayEquals(original, journal.bytes)
        journal.failLoad = false
        assertTrue(session.recover())
        assertEquals(UploadPhase.FAILED, session.state.value.phase)
        assertTrue(transport.uploads.isEmpty())
    }

    @Test fun aSavedReceiptRemainsSavedWhenLocalCleanupFails() = runBlocking {
        val journal = RecoveryJournal().apply { failClear = true }
        val transport = RecoveryTransport()
        val session = UploadSession(journal)
        assertTrue(session.submit(client(transport), request()))
        assertEquals(UploadPhase.SAVED, session.state.value.phase)
        assertTrue(session.state.value.cleanupPending)
        assertTrue(session.hasPending)
        assertFalse(session.dismiss())
        assertFalse(session.retry())
        assertFalse(session.submit(client(transport), request()))
        assertFalse(session.cleanup())
        assertEquals("A failed cleanup action must be traced", 1, transport.actions("upload_cleanup"))
        journal.failClear = false
        assertTrue(session.cleanup())
        assertEquals(2, transport.actions("upload_cleanup"))
        assertFalse(session.hasPending)
        assertTrue(session.dismiss())
        assertEquals(1, transport.uploads.size)
        assertNull(journal.bytes)
    }

    @Test fun discardRequiresDurableLocalRemovalAndNeverDeletesAServerFile() = runBlocking {
        val journal = RecoveryJournal().apply { bytes = retained().encode(); failClear = true }
        val transport = RecoveryTransport()
        val session = UploadSession(journal) { LibraryClient(it, transport) }
        assertTrue(session.recover())
        assertFalse(session.discard())
        assertEquals("A failed discard action must be traced", 1, transport.actions("upload_discard"))
        assertTrue(session.hasPending)
        assertNotNull(journal.bytes)
        journal.failClear = false
        assertTrue(session.discard())
        assertEquals(2, transport.actions("upload_discard"))
        assertFalse(session.hasPending)
        assertNull(journal.bytes)
        assertTrue(transport.uploads.isEmpty())
        assertTrue(transport.requests.none { it.url.path.startsWith("/items/") })
    }
}
