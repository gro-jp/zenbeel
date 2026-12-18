// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import java.util.UUID
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.*
import org.junit.Test

private const val previewId = "11111111-1111-4111-8111-111111111111"
private val previewSession = HttpResult(200, """{"csrf":"token","mode":"local","capabilities":["text-preview-v1"]}""".toByteArray())
private fun previewResponse(text: String, id: String = previewId, size: Int = text.toByteArray().size) =
    HttpResult(200, buildJsonObject { put("id", id); put("name", "private-note.txt"); put("byte_size", size); put("text", text) }.toString().toByteArray())
private class PreviewTransport(vararg responses: HttpResult) : HttpTransport {
    val requests = mutableListOf<HttpRequest>()
    val pending = responses.toMutableList()
    override suspend fun send(request: HttpRequest): HttpResult {
        requests += request
        if (request.url.path == "/api/v1/rum") return HttpResult(202, byteArrayOf())
        check(pending.isNotEmpty())
        return pending.removeAt(0)
    }
}

class TextPreviewTest {
    @Test fun exactTextAndPrivateRequestTracing() = runBlocking {
        listOf("", "家族 🦀\r\n\t<em>literal</em>", "é".repeat(128 * 1024)).forEach { text ->
            val transport = PreviewTransport(previewSession, previewResponse(text))
            val preview = LibraryClient("http://localhost:7140", transport).preview(previewId)
            assertEquals(previewId, preview.id)
            assertEquals("private-note.txt", preview.name)
            assertEquals(text.toByteArray().size.toLong(), preview.byteSize)
            assertEquals(text, preview.text)
            val request = transport.requests.first { it.url.path.endsWith("/preview") }
            assertEquals("GET", request.method)
            assertEquals(55, request.headers["traceparent"]!!.length)
            assertTrue(request.headers["baggage"]!!.startsWith("rum.sessionId="))
            val events = transport.requests.filter { it.url.path == "/api/v1/rum" }.map { it.body.decodeToString() }
            assertTrue(events.any { it.contains("/files/{id}/preview") })
            assertFalse(events.any { it.contains("private-note.txt") || it.contains("家族") || it.contains(previewId) })
        }
    }
    @Test fun malformedOversizedAndMismatchedRepliesFailClosed() = runBlocking {
        listOf(
            previewResponse("good", UUID.randomUUID().toString()), previewResponse("good", size = 3),
            previewResponse("bad\u0000text"), previewResponse("bad\u0085text"),
            previewResponse("a".repeat(256 * 1024 + 1)),
            HttpResult(200, """{"id":"11111111-1111-4111-8111-111111111111","name":"invalid.txt","byte_size":3,"text":"\ud800"}""".toByteArray()),
            HttpResult(200, byteArrayOf(-1)),
            HttpResult(200, """{"text":"missing metadata"}""".toByteArray()),
        ).forEach { response ->
            try { LibraryClient("http://localhost:7140", PreviewTransport(previewSession, response)).preview(previewId); fail("Invalid preview must fail") }
            catch (_: ClientException) { }
        }
    }
    @Test fun oldServersAndInvalidIdentifiersNeverRequestAPreview() = runBlocking {
        val old = HttpResult(200, """{"csrf":"token","mode":"local","capabilities":["upload-idempotency-v1"]}""".toByteArray())
        val transport = PreviewTransport(old)
        val client = LibraryClient("http://localhost:7140", transport)
        try { client.preview("../wrong"); fail("Invalid identifier") } catch (_: ClientException) { }
        assertTrue(transport.requests.isEmpty())
        try { client.preview(previewId); fail("Old server") } catch (_: ClientException) { }
        assertFalse(transport.requests.any { it.url.path.endsWith("/preview") })
    }
    @Test fun serverFailuresRemainVisibleWithoutADownloadFallback() = runBlocking {
        listOf(404, 413, 415, 500).forEach { status ->
            val transport = PreviewTransport(previewSession, HttpResult(status, """{"error":"Download the original to open it."}""".toByteArray()))
            try { LibraryClient("http://localhost:7140", transport).preview(previewId); fail("Failure must be visible") }
            catch (failure: ClientException) { assertEquals(status, failure.status) }
            assertEquals(1, transport.requests.count { it.url.path.endsWith("/preview") })
            assertFalse(transport.requests.any { it.url.path.endsWith("/download") })
        }
    }
}
