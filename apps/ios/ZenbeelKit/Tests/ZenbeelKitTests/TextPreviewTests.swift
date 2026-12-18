// SPDX-License-Identifier: MIT OR Apache-2.0
import Foundation
import Testing
@testable import ZenbeelKit

private let previewID = "11111111-1111-4111-8111-111111111111"
private let previewSession = HTTPResult(status: 200, data: Data(#"{"csrf":"token","mode":"local","capabilities":["text-preview-v1"]}"#.utf8))
private func previewResponse(_ text: String, id: String = previewID, size: Int? = nil) throws -> HTTPResult {
    HTTPResult(status: 200, data: try JSONSerialization.data(withJSONObject: [
        "id": id, "name": "private-note.txt", "byte_size": size ?? text.utf8.count, "text": text
    ]))
}

@Suite("Read-only text previews") struct TextPreviewTests {
    @Test func exactTextAndPrivateRequestTracing() async throws {
        for text in ["", "家族 🦀\r\n\t<em>literal</em>", String(repeating: "é", count: 128 * 1024)] {
            let transport = RecordingTransport([previewSession, try previewResponse(text)])
            let client = try LibraryClient(address: "http://localhost:7140", transport: transport)
            let preview = try await client.preview(previewID)
            #expect(preview.id == previewID)
            #expect(preview.name == "private-note.txt")
            #expect(preview.byteSize == text.utf8.count)
            #expect(preview.text == text)
            let requests = await transport.requests
            let request = try #require(requests.first { $0.url?.path == "/files/\(previewID)/preview" })
            #expect(request.httpMethod == "GET")
            #expect(request.value(forHTTPHeaderField: "traceparent")?.count == 55)
            #expect(request.value(forHTTPHeaderField: "baggage")?.hasPrefix("rum.sessionId=") == true)
            let events = try requests.filter { $0.url?.path == "/api/v1/rum" }.map {
                try JSONDecoder().decode([String: String].self, from: $0.httpBody!)
            }
            #expect(events.contains { $0["route"] == "/files/{id}/preview" })
            #expect(!events.flatMap { Array($0.values) }.contains { $0.contains("private-note.txt") || $0.contains("家族") || $0.contains(previewID) })
        }
    }

    @Test func malformedOversizedAndMismatchedRepliesFailClosed() async throws {
        let responses = [
            try previewResponse("good", id: UUID().uuidString),
            try previewResponse("good", size: 3),
            try previewResponse("bad\u{0}text"),
            try previewResponse("bad\u{85}text"),
            try previewResponse(String(repeating: "a", count: 256 * 1024 + 1)),
            HTTPResult(status: 200, data: Data(#"{"id":"11111111-1111-4111-8111-111111111111","name":"invalid.txt","byte_size":3,"text":"\ud800"}"#.utf8)),
            HTTPResult(status: 200, data: Data([0xff])),
            HTTPResult(status: 200, data: Data(#"{"text":"missing metadata"}"#.utf8))
        ]
        for response in responses {
            let client = try LibraryClient(address: "http://localhost:7140", transport: RecordingTransport([previewSession, response]))
            await #expect(throws: ClientError.self) { try await client.preview(previewID) }
        }
    }

    @Test func oldServersAndInvalidIdentifiersNeverRequestAPreview() async throws {
        let old = HTTPResult(status: 200, data: Data(#"{"csrf":"token","mode":"local","capabilities":["upload-idempotency-v1"]}"#.utf8))
        let transport = RecordingTransport([old])
        let client = try LibraryClient(address: "http://localhost:7140", transport: transport)
        await #expect(throws: ClientError.self) { try await client.preview("../wrong") }
        #expect(await transport.requests.isEmpty)
        await #expect(throws: ClientError.self) { try await client.preview(previewID) }
        #expect(await transport.requests.allSatisfy { !($0.url?.path.hasSuffix("/preview") ?? false) })
    }

    @Test func serverFailuresRemainVisibleWithoutADownloadFallback() async throws {
        for status in [404, 413, 415, 500] {
            let failure = HTTPResult(status: status, data: Data(#"{"error":"Download the original to open it."}"#.utf8))
            let transport = RecordingTransport([previewSession, failure])
            let client = try LibraryClient(address: "http://localhost:7140", transport: transport)
            do {
                _ = try await client.preview(previewID)
                Issue.record("Expected a visible preview failure")
            } catch ClientError.http(let received, _) { #expect(received == status) }
            #expect(await transport.requests.filter { $0.url?.path.hasSuffix("/preview") == true }.count == 1)
            #expect(await transport.requests.allSatisfy { !($0.url?.path.hasSuffix("/download") ?? false) })
        }
    }
}
