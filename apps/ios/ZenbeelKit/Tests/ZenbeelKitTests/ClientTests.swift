// SPDX-License-Identifier: MIT OR Apache-2.0
import Foundation
import Testing
@testable import ZenbeelKit

actor RecordingTransport: HTTPTransport {
    var requests: [URLRequest] = []
    var responses: [HTTPResult]
    let telemetryStatus: Int
    init(_ responses: [HTTPResult], telemetryStatus: Int = 202) { self.responses = responses; self.telemetryStatus = telemetryStatus }
    func send(_ request: URLRequest) async throws -> HTTPResult {
        requests.append(request)
        if request.url?.path == "/api/v1/rum" { return HTTPResult(status: telemetryStatus, data: Data()) }
        guard !responses.isEmpty else { throw URLError(.notConnectedToInternet) }
        return responses.removeFirst()
    }
}

private let session = HTTPResult(status: 200, data: Data(#"{"csrf":"test-token","mode":"local","version":"0.0.2"}"#.utf8))
private let emptyLibrary = HTTPResult(status: 200, data: Data(#"{"items":[],"folders":[],"parent":null,"total_files":0,"total_bytes":0,"trash_count":0,"search":"","trash":false}"#.utf8))

@Suite("Native API contract") struct ClientTests {
    @Test func localAddressPolicy() throws {
        for address in ["http://127.0.0.1:7140", "http://localhost:7140/", "http://[::1]:7140"] {
            #expect(try Endpoint(address).url.port == 7140)
        }
        for address in ["http://192.168.1.10:7140", "https://example.org", "http://localhost.evil", "http://user:pass@localhost", "http://localhost/path", "http://localhost?q=secret", "http://localhost#x", "file:///etc/passwd"] {
            #expect(throws: ClientError.self) { try Endpoint(address) }
        }
    }
    @Test func nameAndUploadBoundaries() throws {
        #expect(try InputRules.name("  家族.txt  ") == "家族.txt")
        #expect(try InputRules.name(String(repeating: "é", count: 200)).count == 200)
        for name in ["", "..", "x/y", "x\\y", "x\ny", String(repeating: "a", count: 201)] {
            #expect(throws: ClientError.self) { try InputRules.name(name) }
        }
        try InputRules.size(0)
        try InputRules.size(25 * 1024 * 1024)
        #expect(throws: ClientError.self) { try InputRules.size(25 * 1024 * 1024 + 1) }
    }
    @Test func queryEncodingAndTracePropagation() async throws {
        let transport = RecordingTransport([session, emptyLibrary])
        let client = try LibraryClient(address: "http://127.0.0.1:7140", transport: transport)
        let library = try await client.library(search: "a&b + 家族", trash: true)
        #expect(library.items.isEmpty)
        let requests = await transport.requests
        let request = try #require(requests.first { $0.url?.path == "/api/v1/items" })
        let parts = try #require(URLComponents(url: request.url!, resolvingAgainstBaseURL: false))
        #expect(parts.queryItems?.first { $0.name == "q" }?.value == "a&b + 家族")
        #expect(parts.queryItems?.first { $0.name == "trash" }?.value == "true")
        #expect(request.value(forHTTPHeaderField: "traceparent")?.count == 55)
        #expect(request.value(forHTTPHeaderField: "baggage")?.hasPrefix("rum.sessionId=") == true)
        #expect(request.value(forHTTPHeaderField: "Accept") == "application/json")
        let event = try #require(requests.last { $0.url?.path == "/api/v1/rum" && String(decoding: $0.httpBody ?? Data(), as: UTF8.self).contains("mobile.request") })
        let json = try #require(JSONSerialization.jsonObject(with: event.httpBody!) as? [String: String])
        #expect(json["platform"] == "ios")
        #expect(json["route"] == "/api/v1/items")
        #expect(!String(decoding: event.httpBody!, as: UTF8.self).contains("家族"))
        #expect(request.value(forHTTPHeaderField: "traceparent") == "00-\(json["trace_id"]!)-\(json["span_id"]!)-01")
    }
    @Test func csrfRefreshIsBoundedAndUnsafeFailuresAreNotRetried() async throws {
        let denied = HTTPResult(status: 403, data: Data(#"{"error":"Refresh"}"#.utf8))
        let unavailable = HTTPResult(status: 503, data: Data(#"{"error":"Unavailable"}"#.utf8))
        let transport = RecordingTransport([session, denied, session, unavailable])
        let client = try LibraryClient(address: "http://localhost:7140", transport: transport)
        await #expect(throws: ClientError.self) { try await client.createFolder("Invoices") }
        let requests = await transport.requests
        #expect(requests.filter { $0.url?.path == "/api/v1/folders" }.count == 2)
        #expect(requests.filter { $0.url?.path == "/api/v1/session" }.count == 2)
        #expect(requests.first { $0.url?.path == "/api/v1/folders" }?.value(forHTTPHeaderField: "x-zenbeel-csrf") == "test-token")
    }
    @Test func offlineFailureIsVisibleWithoutAnAutomaticMutationRetry() async throws {
        let transport = RecordingTransport([session])
        let client = try LibraryClient(address: "http://localhost:7140", transport: transport)
        await #expect(throws: ClientError.self) { try await client.createFolder("Offline") }
        #expect(await transport.requests.filter { $0.url?.path == "/api/v1/folders" }.count == 1)
    }
    @Test func binaryMultipartPreservesEmptyAndArbitraryBytes() throws {
        let bytes = Data([0, 255, 13, 10, 42])
        let part = try Multipart.file(name: "家族.txt", bytes: bytes, folder: nil, boundary: "test-boundary")
        #expect(part.range(of: bytes) != nil)
        #expect(String(decoding: part, as: UTF8.self).contains("filename=\"家族.txt\""))
        #expect(part.suffix(19) == Data("--test-boundary--\r\n".utf8).suffix(19))
        #expect(try Multipart.file(name: "empty.txt", bytes: Data(), folder: nil, boundary: "b").count > 0)
        #expect(throws: ClientError.self) { try Multipart.file(name: "bad\r\nname", bytes: bytes, folder: nil, boundary: "b") }
    }
    @Test func telemetryFailureDoesNotTurnSuccessfulMutationIntoRetry() async throws {
        let transport = RecordingTransport([session, HTTPResult(status: 200, data: Data("{}".utf8))], telemetryStatus: 503)
        let client = try LibraryClient(address: "http://localhost:7140", transport: transport)
        try await client.createFolder("成功")
        #expect(await transport.requests.filter { $0.url?.path == "/api/v1/folders" }.count == 1)
    }
}
