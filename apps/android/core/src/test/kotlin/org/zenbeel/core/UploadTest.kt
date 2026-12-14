// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import java.io.IOException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test

private const val uploadName = "Private-家族.txt"
private const val uploadFolder = "11111111-1111-4111-8111-111111111111"
private val uploadReceipt = HttpResult(200, """{"id":"22222222-2222-4222-8222-222222222222","parent_id":"$uploadFolder","name":"$uploadName","kind":"file","byte_size":5,"trashed_at":null}""".toByteArray())
private class UploadTransport(vararg replies: HttpResult?) : HttpTransport {
    val requests = mutableListOf<HttpRequest>()
    val replies = replies.toMutableList()
    var capable = true
    var telemetryFails = false
    var blocked: CompletableDeferred<Unit>? = null
    val entered = CompletableDeferred<Unit>()
    val uploads get() = requests.filter { it.url.path == "/api/v1/files" }
    override suspend fun send(request: HttpRequest): HttpResult {
        requests += request
        return when (request.url.path) {
            "/api/v1/session" -> HttpResult(200, """{"csrf":"token","mode":"local","capabilities":${if (capable) "[\"upload-idempotency-v1\"]" else "[]"}}""".toByteArray())
            "/api/v1/rum" -> if (telemetryFails) throw IOException("collector unavailable") else HttpResult(202, byteArrayOf())
            "/api/v1/files" -> {
                entered.complete(Unit); blocked?.await()
                if (replies.isNotEmpty()) replies.removeAt(0) ?: throw IOException("response lost") else uploadReceipt
            }
            else -> throw IOException("library refresh unavailable")
        }
    }
}

class UploadTest {
    private fun request() = UploadRequest(uploadName, byteArrayOf(0, 1, 2, 3, 4), uploadFolder)
    private fun client(transport: UploadTransport) = LibraryClient("http://127.0.0.1:7140", transport)

    @Test fun requestValidationRunsBeforeAnyBytesAreQueued() {
        assertEquals("家族.txt", UploadRequest(" 家族.txt ", byteArrayOf()).name)
        UploadRequest("limit.bin", ByteArray(InputRules.MAX_BYTES))
        assertThrows(ClientException::class.java) { UploadRequest("large.bin", ByteArray(InputRules.MAX_BYTES + 1)) }
        assertThrows(ClientException::class.java) { UploadRequest("bad/name", byteArrayOf()) }
        assertThrows(ClientException::class.java) { UploadRequest("ok", byteArrayOf(), "not-a-folder") }
        assertNotEquals(request().id, request().id)
    }

    @Test fun csrfRefreshAndExplicitRetryKeepOneImmutableRequest() = runBlocking {
        val transport = UploadTransport(HttpResult(403, byteArrayOf()), null, uploadReceipt)
        val api = client(transport)
        val source = byteArrayOf(0, 1, 2, 3, 4)
        val draft = UploadRequest(uploadName, source, uploadFolder)
        val session = UploadSession(RecoveryJournal())
        assertFalse(session.submit(api, draft, "Receipts"))
        assertEquals(UploadPhase.FAILED, session.state.value.phase)
        assertTrue(session.hasPending)
        assertEquals("Only the bounded CSRF refresh may repeat automatically", 2, transport.uploads.size)
        source.fill(99)
        assertTrue(session.retry())
        assertEquals(UploadPhase.SAVED, session.state.value.phase)
        assertEquals(uploadName, session.state.value.receipt!!.name)
        assertFalse(session.hasPending)
        assertFalse(session.retry())
        assertEquals(3, transport.uploads.size)
        assertEquals(setOf(draft.id), transport.uploads.map { it.headers["Idempotency-Key"] }.toSet())
        transport.uploads.forEach { assertArrayEquals(transport.uploads.first().body, it.body) }
        assertTrue(transport.uploads.last().body.toList().windowed(5).any { it == listOf<Byte>(0, 1, 2, 3, 4) })
        transport.requests.filter { it.url.path == "/api/v1/rum" }.forEach {
            assertFalse(it.body.decodeToString().contains(uploadName))
            assertFalse(it.body.decodeToString().contains(draft.id))
            assertFalse(it.headers.containsKey("Idempotency-Key"))
        }
    }

    @Test fun duplicateTapsCannotReplaceAnActiveOrFailedUploadOrItsWorkspace() = runBlocking {
        val transport = UploadTransport(null)
        transport.blocked = CompletableDeferred()
        val session = UploadSession(RecoveryJournal())
        val first = launch { session.submit(client(transport), request(), "Receipts") }
        transport.entered.await()
        assertEquals(UploadPhase.UPLOADING, session.state.value.phase)
        val other = UploadTransport()
        assertFalse(session.submit(client(other), request(), "Another workspace"))
        assertFalse(session.retry())
        assertFalse(session.discard())
        transport.blocked!!.complete(Unit); first.join()
        assertFalse(session.submit(client(other), request(), "Another workspace"))
        assertTrue(other.requests.isEmpty())
        assertEquals("Receipts", session.state.value.destination)
        assertTrue(session.discard())
        assertFalse(session.hasPending)
        assertEquals(UploadPhase.IDLE, session.state.value.phase)
        assertTrue(session.submit(client(other), request(), "Another workspace"))
    }

    @Test fun aSavedReceiptSurvivesRefreshAndTelemetryFailure() = runBlocking {
        val transport = UploadTransport()
        transport.telemetryFails = true
        val api = client(transport)
        val session = UploadSession(RecoveryJournal())
        assertTrue(session.submit(api, request()))
        try { api.library(); fail("refresh must fail") } catch (_: ClientException) { }
        assertEquals(UploadPhase.SAVED, session.state.value.phase)
        assertFalse(session.retry())
        assertFalse(session.discard())
        assertEquals(1, transport.uploads.size)
        assertTrue(session.dismiss())
        assertEquals(UploadPhase.IDLE, session.state.value.phase)
    }

    @Test fun unsupportedServersCannotReceiveUploadsAndRetryRechecksAfterUpgrade() = runBlocking {
        val transport = UploadTransport()
        transport.capable = false
        val session = UploadSession(RecoveryJournal())
        assertFalse(session.submit(client(transport), request()))
        assertTrue(transport.uploads.isEmpty())
        assertTrue(session.state.value.message!!.contains("v0.0.4"))
        transport.capable = true
        assertTrue(session.retry())
        assertEquals(1, transport.uploads.size)
    }

    @Test fun malformedSuccessResponsesStayPendingUntilAReceiptIsVerified() = runBlocking {
        val transport = UploadTransport(HttpResult(200, "{}".toByteArray()), uploadReceipt)
        val session = UploadSession(RecoveryJournal())
        assertFalse(session.submit(client(transport), request()))
        assertTrue(session.hasPending)
        assertTrue(session.retry())
        assertEquals(2, transport.uploads.size)
        assertEquals(transport.uploads.first().headers["Idempotency-Key"], transport.uploads.last().headers["Idempotency-Key"])
    }
}
