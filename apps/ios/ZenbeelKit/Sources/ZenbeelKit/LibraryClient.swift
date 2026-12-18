// SPDX-License-Identifier: MIT OR Apache-2.0
import Foundation

public struct HTTPResult: Sendable {
    public let status: Int
    public let data: Data
    public init(status: Int, data: Data) { self.status = status; self.data = data }
}
public protocol HTTPTransport: Sendable {
    func send(_ request: URLRequest) async throws -> HTTPResult
}
private final class NoRedirects: NSObject, URLSessionTaskDelegate, Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}
public final class SessionTransport: HTTPTransport {
    private let session: URLSession
    public init() {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.urlCache = nil
        configuration.httpCookieStorage = nil
        configuration.timeoutIntervalForRequest = 30
        configuration.timeoutIntervalForResource = 90
        session = URLSession(configuration: configuration, delegate: NoRedirects(), delegateQueue: nil)
    }
    public func send(_ request: URLRequest) async throws -> HTTPResult {
        let (data, response) = try await session.data(for: request)
        guard let response = response as? HTTPURLResponse else { throw ClientError.offline }
        return HTTPResult(status: response.statusCode, data: data)
    }
}

private struct Session: Decodable { let csrf: String; let mode: String; let capabilities: [String]? }
private struct Trace: Sendable {
    let traceID: String
    let spanID = String(UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased().prefix(16))
    let start = String(UInt64(Date().timeIntervalSince1970 * 1_000_000_000))
    init(traceID: String? = nil) { self.traceID = traceID ?? UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased() }
    var header: String { "00-\(traceID)-\(spanID)-01" }
}

public actor LibraryClient {
    private let endpoint: Endpoint
    public nonisolated let workspace: String
    private let transport: any HTTPTransport
    private let sessionID = UUID().uuidString.lowercased()
    private var csrf: String?
    private var capabilities: Set<String> = []
    public init(address: String, transport: any HTTPTransport = SessionTransport()) throws {
        endpoint = try Endpoint(address); self.transport = transport
        var parts = URLComponents(url: endpoint.url, resolvingAgainstBaseURL: false)!
        parts.path = ""; workspace = parts.string!
    }
    private func url(_ path: String, query: [URLQueryItem] = []) -> URL {
        var parts = URLComponents(url: endpoint.url, resolvingAgainstBaseURL: false)!
        parts.path = path; parts.queryItems = query.isEmpty ? nil : query
        return parts.url!
    }
    private func headers(_ request: inout URLRequest, trace: Trace) {
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue(trace.header, forHTTPHeaderField: "traceparent")
        request.setValue("rum.sessionId=\(sessionID)", forHTTPHeaderField: "baggage")
        if let csrf { request.setValue(csrf, forHTTPHeaderField: "x-zenbeel-csrf") }
    }
    private func connect() async throws {
        let trace = Trace()
        var request = URLRequest(url: url("/api/v1/session"))
        headers(&request, trace: trace)
        let result = try await transport.send(request)
        try check(result)
        let session = try JSONDecoder().decode(Session.self, from: result.data)
        guard session.mode == "local", !session.csrf.isEmpty else { throw ClientError.invalid("Unsupported workspace protocol.") }
        csrf = session.csrf
        capabilities = Set(session.capabilities ?? [])
        await emit(trace, name: "mobile.request", route: "/api/v1/session")
    }
    private func check(_ result: HTTPResult) throws {
        guard (200..<300).contains(result.status) else {
            let json = (try? JSONSerialization.jsonObject(with: result.data)) as? [String: String]
            throw ClientError.http(result.status, json?["error"] ?? "The workspace returned HTTP \(result.status). Refresh before retrying a change.")
        }
    }
    private func emit(_ trace: Trace, name: String, route: String, parent: String? = nil, action: String? = nil) async {
        guard csrf != nil else { return }
        var event = ["name": name, "platform": "ios", "trace_id": trace.traceID, "span_id": trace.spanID,
                     "session": sessionID, "start": trace.start, "end": String(UInt64(Date().timeIntervalSince1970 * 1_000_000_000)), "route": route]
        if let parent { event["parent_id"] = parent }
        if let action { event["action"] = action }
        var request = URLRequest(url: url("/api/v1/rum"))
        request.httpMethod = "POST"; request.timeoutInterval = 2
        headers(&request, trace: Trace(traceID: trace.traceID))
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONEncoder().encode(event)
        _ = try? await transport.send(request)
    }
    public func activity(_ action: String, screen: Bool = false) async {
        if csrf == nil { try? await connect() }
        await emit(Trace(), name: screen ? "mobile.screen" : "mobile.action", route: "/", action: action)
    }
    private func send(_ path: String, route: String? = nil, method: String = "GET", query: [URLQueryItem] = [],
                      body: Data? = nil, type: String? = nil, uploadID: String? = nil,
                      requiredCapability: String? = nil) async throws -> Data {
        do {
            if csrf == nil || uploadID != nil || requiredCapability != nil { try await connect() }
            let action = Trace()
            for attempt in 0...1 {
                if let requiredCapability, !capabilities.contains(requiredCapability) {
                    throw ClientError.invalid("Upgrade your workspace to Zenbeel v0.0.11 or later to read text previews.")
                }
                if uploadID != nil && !capabilities.contains("upload-idempotency-v1") {
                    throw ClientError.invalid("Upgrade your workspace to Zenbeel v0.0.4 or later to upload safely.")
                }
                let trace = Trace(traceID: action.traceID)
                var request = URLRequest(url: url(path, query: query))
                request.httpMethod = method; request.httpBody = body
                headers(&request, trace: trace)
                if let type { request.setValue(type, forHTTPHeaderField: "Content-Type") }
                if let uploadID { request.setValue(uploadID, forHTTPHeaderField: "Idempotency-Key") }
                let result: HTTPResult
                do { result = try await transport.send(request) }
                catch {
                    await emit(trace, name: "mobile.request", route: route ?? path, parent: action.spanID)
                    await emit(action, name: "mobile.action", route: route ?? path)
                    throw error
                }
                await emit(trace, name: "mobile.request", route: route ?? path, parent: action.spanID)
                if result.status == 403 && attempt == 0 { csrf = nil; try await connect(); continue }
                await emit(action, name: "mobile.action", route: route ?? path)
                try check(result)
                return result.data
            }
            throw ClientError.invalid("Refresh the workspace connection.")
        } catch let error as ClientError { throw error }
        catch is CancellationError { throw CancellationError() }
        catch {
            if uploadID != nil { throw ClientError.invalid("Upload not confirmed. Check the connection and choose Retry.") }
            throw ClientError.offline
        }
    }
    public func library(folder: String? = nil, search: String = "", trash: Bool = false) async throws -> Library {
        var query = [URLQueryItem(name: "q", value: search), URLQueryItem(name: "trash", value: String(trash))]
        if let folder { query.append(URLQueryItem(name: "folder", value: folder)) }
        return try JSONDecoder().decode(Library.self, from: await send("/api/v1/items", query: query))
    }
    private func form(_ path: String, route: String? = nil, fields: [String: String] = [:]) async throws {
        let allowed = CharacterSet(charactersIn: "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._~")
        let body = fields.sorted { $0.key < $1.key }.map {
            "\($0.key)=\($0.value.addingPercentEncoding(withAllowedCharacters: allowed)!)"
        }.joined(separator: "&")
        _ = try await send(path, route: route, method: "POST", body: Data(body.utf8), type: "application/x-www-form-urlencoded")
    }
    public func createFolder(_ name: String) async throws { try await form("/api/v1/folders", fields: ["name": InputRules.name(name)]) }
    @discardableResult public func upload(name: String, bytes: Data, folder: String? = nil) async throws -> LibraryItem {
        try await upload(request: UploadRequest(name: name, bytes: bytes, folder: folder))
    }
    @discardableResult public func upload(request: UploadRequest) async throws -> LibraryItem {
        let response = try await send("/api/v1/files", method: "POST", body: request.body(),
                                      type: "multipart/form-data; boundary=\(request.boundary)", uploadID: request.id)
        guard let item = try? JSONDecoder().decode(LibraryItem.self, from: response), request.matches(item) else {
            throw ClientError.invalid("The upload response could not be verified. Choose Retry to check its result.")
        }
        return item
    }
    private func itemPath(_ id: String, action: String) throws -> String {
        guard UUID(uuidString: id) != nil else { throw ClientError.invalid("Invalid item.") }
        return "/items/\(id)/\(action)"
    }
    public func rename(_ id: String, name: String) async throws {
        try await form(itemPath(id, action: "rename"), route: "/items/{id}/rename", fields: ["name": InputRules.name(name)])
    }
    public func move(_ id: String, folder: String?) async throws {
        if let folder, UUID(uuidString: folder) == nil { throw ClientError.invalid("Invalid folder.") }
        try await form(itemPath(id, action: "move"), route: "/items/{id}/move", fields: ["folder": folder ?? ""])
    }
    public func trash(_ id: String) async throws { try await form(itemPath(id, action: "trash"), route: "/items/{id}/trash") }
    public func restore(_ id: String) async throws { try await form(itemPath(id, action: "restore"), route: "/items/{id}/restore") }
    public func download(_ id: String) async throws -> Data {
        guard UUID(uuidString: id) != nil else { throw ClientError.invalid("Invalid item.") }
        return try await send("/files/\(id)/download", route: "/files/{id}/download")
    }
    public func preview(_ id: String) async throws -> TextPreview {
        guard UUID(uuidString: id) != nil else { throw ClientError.invalid("Invalid item.") }
        let data = try await send("/files/\(id)/preview", route: "/files/{id}/preview",
                                  requiredCapability: "text-preview-v1")
        return try TextPreview.decode(data, id: id)
    }
}
