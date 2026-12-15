// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import java.io.IOException
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

private class QueueTransport : HttpTransport {
    val requests = mutableListOf<HttpRequest>()
    var expected = emptyMap<String, UploadRequest>()
    var fail = true
    val uploads get() = requests.filter { it.url.path == "/api/v1/files" }
    override suspend fun send(request: HttpRequest): HttpResult {
        requests += request
        return when (request.url.path) {
            "/api/v1/session" -> HttpResult(200, """{"csrf":"token","mode":"local","capabilities":["upload-idempotency-v1"]}""".toByteArray())
            "/api/v1/rum" -> HttpResult(202, byteArrayOf())
            "/api/v1/files" -> {
                if (fail) throw IOException("response lost")
                val upload = requireNotNull(expected[request.headers["Idempotency-Key"]])
                HttpResult(200, """{"id":"${upload.id}","parent_id":null,"name":"${upload.name}","kind":"file","byte_size":${upload.size},"trashed_at":null}""".toByteArray())
            }
            else -> throw IOException("Unexpected request")
        }
    }
}
private class FailingQueue(private val base: UploadQueueStore) : UploadQueueStore {
    var failSave = false
    var failClear = false
    override suspend fun list() = base.list()
    override suspend fun load(key: String) = base.load(key)
    override suspend fun save(upload: RetainedUpload): QueueEntry {
        val entry = base.save(upload)
        if (failSave) throw QueueSaveFailure(entry.key, "Directory sync failed")
        return entry
    }
    override suspend fun clear(key: String, requestId: String?) {
        if (failClear) throw IOException("Cannot remove retained copy")
        base.clear(key, requestId)
    }
}

class TransferSessionTest {
    @get:Rule val temporary = TemporaryFolder()
    private fun request(name: String) = UploadRequest(name, byteArrayOf(0, 1, 2, 3))
    private fun queue() = FileUploadQueue(temporary.newFolder().toPath(), EnvelopeUploadCipher(QueueTestMaster()))
    private fun client(transport: QueueTransport) = LibraryClient("http://127.0.0.1:7140", transport)

    @Test fun moreFilesCanBeQueuedAndRestartWaitsForExplicitSequentialResume() = runBlocking {
        val root = temporary.newFolder().toPath()
        val store = FileUploadQueue(root, EnvelopeUploadCipher(QueueTestMaster()))
        val transport = QueueTransport(); val api = client(transport)
        val requests = listOf("first.txt", "second.txt", "third.txt").map(::request)
        transport.expected = requests.associateBy { it.id }
        val first = TransferSession(store) { api }
        assertFalse(first.submit(api, requests[0])); assertTrue(first.canAdd)
        assertTrue(first.submit(api, requests[1])); assertTrue(first.submit(api, requests[2]))
        assertEquals(listOf(UploadPhase.FAILED, UploadPhase.QUEUED, UploadPhase.QUEUED), first.items.value.map { it.state.phase })
        assertEquals(1, transport.uploads.size)
        val initialBody = transport.uploads.single().body
        val reopened = TransferSession(FileUploadQueue(root, EnvelopeUploadCipher(QueueTestMaster()))) { api }
        assertTrue(reopened.recover()); assertEquals(1, transport.uploads.size)
        assertEquals(requests.map { it.id }, reopened.items.value.map { it.entry.requestId })
        transport.fail = false
        assertTrue(reopened.resume())
        assertEquals(requests.map { it.id }, transport.uploads.drop(1).map { it.headers["Idempotency-Key"] })
        assertArrayEquals(initialBody, transport.uploads[1].body)
        assertFalse(reopened.hasPending); assertTrue(store.list().isEmpty())
    }

    @Test fun resumeStopsAfterAnUnconfirmedResultAndDoesNotSendLaterItems() = runBlocking {
        val store = queue(); val transport = QueueTransport(); val api = client(transport)
        for (name in listOf("first.txt", "second.txt")) store.save(RetainedUpload(api.workspace, "All files", request(name)))
        val session = TransferSession(store) { api }
        assertTrue(session.recover()); assertFalse(session.resume())
        assertEquals(1, transport.uploads.size); assertEquals(2, store.list().size)
        assertTrue(session.hasPending)
    }

    @Test fun partialPersistenceNeverSendsAndRetryUsesTheSameRecord() = runBlocking {
        val store = FailingQueue(queue()).apply { failSave = true }
        val transport = QueueTransport(); val api = client(transport); val upload = request("exact.txt")
        transport.expected = mapOf(upload.id to upload); transport.fail = false
        val session = TransferSession(store) { api }
        assertFalse(session.submit(api, upload))
        assertTrue(transport.uploads.isEmpty()); assertFalse(session.canAdd)
        store.failSave = false
        assertTrue(session.retry())
        assertEquals(upload.id, transport.uploads.single().headers["Idempotency-Key"])
        assertTrue(store.list().isEmpty())
    }

    @Test fun confirmedSaveCleanupNeverUploadsAgainAndDiscardNeverDeletesServerData() = runBlocking {
        val store = FailingQueue(queue()).apply { failClear = true }
        val transport = QueueTransport(); val api = client(transport); val upload = request("saved.txt")
        transport.expected = mapOf(upload.id to upload); transport.fail = false
        val session = TransferSession(store) { api }
        assertTrue(session.submit(api, upload))
        assertEquals(UploadPhase.SAVED, session.state.value.phase); assertTrue(session.state.value.cleanupPending)
        assertFalse(session.retry()); assertFalse(session.cleanup())
        store.failClear = false; assertTrue(session.cleanup())
        assertEquals(1, transport.uploads.size)
        transport.fail = true
        assertFalse(session.submit(api, request("discard.txt")))
        assertTrue(session.discard())
        assertTrue(transport.requests.none { it.url.path.startsWith("/items/") })
        assertFalse(session.hasPending)
    }
}
