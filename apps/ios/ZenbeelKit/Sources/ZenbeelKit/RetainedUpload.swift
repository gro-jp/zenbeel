// SPDX-License-Identifier: MIT OR Apache-2.0
import Foundation

/// The serialized request contains private bytes and must only be stored encrypted.
public struct RetainedUpload: Sendable {
    public let workspace: String
    public let destination: String
    public let request: UploadRequest
    private static let magic = Data("ZBUP0001".utf8)
    private static let maxMetadata = 4096
    public static let maxEncodedBytes = InputRules.maxBytes + maxMetadata + 12
    public static let maxEncryptedBytes = maxEncodedBytes + 4096

    private struct Metadata: Codable {
        let workspace: String
        let destination: String
        let id: String
        let name: String
        let folder: String?
        let size: Int
    }

    public init(workspace: String, destination: String, request: UploadRequest) throws {
        let endpoint = try Endpoint(workspace)
        var parts = URLComponents(url: endpoint.url, resolvingAgainstBaseURL: false)!
        parts.path = ""
        self.workspace = parts.string!
        self.destination = try InputRules.name(destination)
        self.request = request
    }

    public func encode() throws -> Data {
        let encoder = JSONEncoder(); encoder.outputFormatting = [.sortedKeys]
        let metadata = try encoder.encode(Metadata(workspace: workspace, destination: destination,
            id: request.id, name: request.name, folder: request.folder, size: request.size))
        guard metadata.count <= Self.maxMetadata else { throw ClientError.invalid("The retained upload metadata is too large.") }
        let length = UInt32(metadata.count)
        var result = Self.magic
        result.append(contentsOf: [UInt8((length >> 24) & 255), UInt8((length >> 16) & 255), UInt8((length >> 8) & 255), UInt8(length & 255)])
        result.append(metadata)
        result.append(request.persistenceBytes)
        return result
    }

    public static func decode(_ data: Data) throws -> RetainedUpload {
        do {
            guard (12...maxEncodedBytes).contains(data.count), data.prefix(8) == magic else { throw ClientError.invalid("Invalid header") }
            let header = Array(data.prefix(12))
            let length = (Int(header[8]) << 24) | (Int(header[9]) << 16) | (Int(header[10]) << 8) | Int(header[11])
            guard (1...maxMetadata).contains(length), length <= data.count - 12 else { throw ClientError.invalid("Invalid metadata length") }
            let metadata = try JSONDecoder().decode(Metadata.self, from: Data(data.dropFirst(12).prefix(length)))
            try InputRules.size(metadata.size)
            guard data.count - 12 - length == metadata.size else { throw ClientError.invalid("Invalid content length") }
            let request = try UploadRequest(name: metadata.name, bytes: Data(data.dropFirst(12 + length)), folder: metadata.folder, id: metadata.id)
            return try RetainedUpload(workspace: metadata.workspace, destination: metadata.destination, request: request)
        } catch {
            throw ClientError.invalid("The retained upload is invalid or uses an unsupported format. Its local copy was kept.")
        }
    }
}

/// Operations complete only after the encrypted record and its directory are durable.
public protocol UploadJournal: Sendable {
    func load() async throws -> RetainedUpload?
    func save(_ upload: RetainedUpload) async throws
    /// A non-nil identity must match the current record before removal.
    func clear(requestID: String?) async throws
}
