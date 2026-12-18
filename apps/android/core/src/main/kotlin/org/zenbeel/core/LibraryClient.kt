// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI
import java.net.URLEncoder
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.Serializable
import kotlinx.serialization.SerializationException
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json

data class HttpRequest(val url: URI, val method: String = "GET", val headers: Map<String, String> = emptyMap(), val body: ByteArray = byteArrayOf())
data class HttpResult(val status: Int, val body: ByteArray)
fun interface HttpTransport { suspend fun send(request: HttpRequest): HttpResult }
class UrlTransport : HttpTransport {
    override suspend fun send(request: HttpRequest): HttpResult = withContext(Dispatchers.IO) {
        val connection = request.url.toURL().openConnection() as HttpURLConnection
        try {
            connection.instanceFollowRedirects = false
            connection.useCaches = false
            connection.connectTimeout = if (request.url.path == "/api/v1/rum") 2000 else 15000
            connection.readTimeout = if (request.url.path == "/api/v1/rum") 2000 else 30000
            connection.requestMethod = request.method
            request.headers.forEach { (name, value) -> connection.setRequestProperty(name, value) }
            if (request.method == "POST") {
                connection.doOutput = true
                connection.setFixedLengthStreamingMode(request.body.size)
                connection.outputStream.use { it.write(request.body) }
            }
            val status = connection.responseCode
            val stream = if (status in 200..299) connection.inputStream else connection.errorStream
            HttpResult(status, stream?.use { it.readBytes() } ?: byteArrayOf())
        } finally { connection.disconnect() }
    }
}
@Serializable private data class Session(val csrf: String, val mode: String, val capabilities: List<String> = emptyList())
@Serializable private data class ErrorBody(val error: String)
private class Trace(val traceId: String = UUID.randomUUID().toString().replace("-", "")) {
    val spanId = UUID.randomUUID().toString().replace("-", "").take(16)
    val start = (System.currentTimeMillis() * 1_000_000).toString()
    val header get() = "00-$traceId-$spanId-01"
}
class LibraryClient(address: String, private val transport: HttpTransport = UrlTransport()) {
    private val endpoint = Endpoint(address)
    val workspace: String get() = "${endpoint.uri.scheme}://${endpoint.uri.rawAuthority}"
    private val json = Json { ignoreUnknownKeys = true }
    private val sessionId = UUID.randomUUID().toString()
    private var csrf: String? = null
    private var capabilities: Set<String> = emptySet()
    private val mutex = Mutex()
    private fun encode(value: String) = URLEncoder.encode(value, "UTF-8")
    private fun url(path: String, query: Map<String, String> = emptyMap()): URI = URI(
        "${endpoint.uri.scheme}://${endpoint.uri.rawAuthority}$path" +
            if (query.isEmpty()) "" else query.entries.joinToString("&", prefix = "?") { "${encode(it.key)}=${encode(it.value)}" }
    )
    private fun headers(trace: Trace): Map<String, String> = buildMap {
        put("Accept", "application/json"); put("traceparent", trace.header); put("baggage", "rum.sessionId=$sessionId")
        csrf?.let { put("x-zenbeel-csrf", it) }
    }
    private fun check(result: HttpResult) {
        if (result.status !in 200..299) {
            val message = runCatching { json.decodeFromString<ErrorBody>(result.body.decodeToString()).error }.getOrNull()
            throw ClientException(message ?: "The workspace returned HTTP ${result.status}. Refresh before retrying a change.", result.status)
        }
    }
    private suspend fun connect() {
        val trace = Trace()
        val result = transport.send(HttpRequest(url("/api/v1/session"), headers = headers(trace)))
        check(result)
        val session = json.decodeFromString<Session>(result.body.decodeToString())
        if (session.mode != "local" || session.csrf.isEmpty()) throw ClientException("Unsupported workspace protocol.")
        csrf = session.csrf
        capabilities = session.capabilities.toSet()
        emit(trace, "mobile.request", "/api/v1/session")
    }
    private suspend fun emit(trace: Trace, name: String, route: String, parent: String? = null, action: String? = null) {
        if (csrf == null) return
        val event = mutableMapOf("name" to name, "platform" to "android", "trace_id" to trace.traceId, "span_id" to trace.spanId,
            "session" to sessionId, "start" to trace.start, "end" to (System.currentTimeMillis() * 1_000_000).toString(), "route" to route)
        parent?.let { event["parent_id"] = it }; action?.let { event["action"] = it }
        try {
            transport.send(HttpRequest(url("/api/v1/rum"), "POST", headers(Trace(trace.traceId)) + ("Content-Type" to "application/json"), json.encodeToString(event).toByteArray()))
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { /* Telemetry failure never retries a file mutation. */ }
    }
    suspend fun activity(action: String, screen: Boolean = false) = mutex.withLock {
        try { if (csrf == null) connect(); emit(Trace(), if (screen) "mobile.screen" else "mobile.action", "/", action = action) }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { /* Offline screen actions do not block navigation. */ }
    }
    private suspend fun send(path: String, route: String = path, method: String = "GET", query: Map<String, String> = emptyMap(),
                             body: ByteArray = byteArrayOf(), type: String? = null, uploadId: String? = null,
                             requiredCapability: String? = null): ByteArray = mutex.withLock {
        try {
            // A retry must also discover a workspace upgraded since its failed attempt.
            if (csrf == null || uploadId != null || requiredCapability != null) connect()
            val action = Trace()
            for (attempt in 0..1) {
                if (requiredCapability != null && requiredCapability !in capabilities) {
                    throw ClientException("Upgrade your workspace to Zenbeel v0.0.11 or later to read text previews.")
                }
                if (uploadId != null && "upload-idempotency-v1" !in capabilities) {
                    throw ClientException("Upgrade your workspace to Zenbeel v0.0.4 or later to upload safely.")
                }
                val trace = Trace(action.traceId)
                val requestHeaders = headers(trace) + (type?.let { mapOf("Content-Type" to it) } ?: emptyMap()) +
                    (uploadId?.let { mapOf("Idempotency-Key" to it) } ?: emptyMap())
                val request = HttpRequest(url(path, query), method, requestHeaders, body)
                val result = try { transport.send(request) } catch (error: Exception) {
                    emit(trace, "mobile.request", route, action.spanId); emit(action, "mobile.action", route); throw error
                }
                emit(trace, "mobile.request", route, action.spanId)
                if (result.status == 403 && attempt == 0) { csrf = null; connect(); continue }
                emit(action, "mobile.action", route)
                check(result)
                return@withLock result.body
            }
            throw ClientException("Refresh the workspace connection.")
        } catch (error: ClientException) { throw error }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (_: IOException) { throw ClientException(if (uploadId != null) "Upload not confirmed. Check the connection and choose Retry."
            else "Cannot reach your workspace. Check the connection, then refresh before retrying a change.") }
    }
    suspend fun preview(id: String): TextPreview {
        InputRules.id(id)
        val response = send("/files/$id/preview", "/files/{id}/preview", requiredCapability = "text-preview-v1")
        if (response.size > 2 * 1024 * 1024) throw ClientException("This text preview could not be verified. Download the original instead.")
        val preview = runCatching { json.decodeFromString<TextPreview>(response.decodeToString(throwOnInvalidSequence = true)) }.getOrNull()
            ?: throw ClientException("This text preview could not be verified. Download the original instead.")
        return preview.validatedFor(id)
    }
    suspend fun library(folder: String? = null, search: String = "", trash: Boolean = false): Library {
        val query = mutableMapOf("q" to search, "trash" to trash.toString())
        folder?.let { query["folder"] = InputRules.id(it) }
        return json.decodeFromString(send("/api/v1/items", query = query).decodeToString())
    }
    private suspend fun form(path: String, route: String = path, fields: Map<String, String> = emptyMap()) {
        val body = fields.entries.joinToString("&") { "${encode(it.key)}=${encode(it.value)}" }.toByteArray()
        send(path, route, "POST", body = body, type = "application/x-www-form-urlencoded")
    }
    suspend fun createFolder(name: String) = form("/api/v1/folders", fields = mapOf("name" to InputRules.name(name)))
    suspend fun upload(name: String, bytes: ByteArray, folder: String? = null) = upload(UploadRequest(name, bytes, folder))
    suspend fun upload(request: UploadRequest): LibraryItem {
        val response = send("/api/v1/files", method = "POST", body = request.body(),
            type = "multipart/form-data; boundary=${request.boundary}", uploadId = request.id)
        val item = try { json.decodeFromString<LibraryItem>(response.decodeToString()) }
        catch (_: SerializationException) { throw ClientException("The upload response could not be verified. Choose Retry to check its result.") }
        if (!request.matches(item)) throw ClientException("The upload response could not be verified. Choose Retry to check its result.")
        return item
    }
    suspend fun rename(id: String, name: String) = form("/items/${InputRules.id(id)}/rename", "/items/{id}/rename", mapOf("name" to InputRules.name(name)))
    suspend fun move(id: String, folder: String?) = form("/items/${InputRules.id(id)}/move", "/items/{id}/move", mapOf("folder" to (folder?.let(InputRules::id) ?: "")))
    suspend fun trash(id: String) = form("/items/${InputRules.id(id)}/trash", "/items/{id}/trash")
    suspend fun restore(id: String) = form("/items/${InputRules.id(id)}/restore", "/items/{id}/restore")
    suspend fun download(id: String) = send("/files/${InputRules.id(id)}/download", "/files/{id}/download")
}
