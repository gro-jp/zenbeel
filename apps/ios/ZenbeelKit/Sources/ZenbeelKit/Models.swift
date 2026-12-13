// SPDX-License-Identifier: MIT OR Apache-2.0
import Foundation

public enum ClientError: Error, LocalizedError, Sendable {
    case invalid(String), http(Int, String), offline
    public var errorDescription: String? {
        switch self {
        case .invalid(let message), .http(_, let message): message
        case .offline: "Cannot reach your workspace. Check the connection, then retry. A failed upload may have reached the server; refresh before uploading again."
        }
    }
}

public struct Endpoint: Sendable {
    public let url: URL
    public init(_ address: String) throws {
        guard let parts = URLComponents(string: address.trimmingCharacters(in: .whitespacesAndNewlines)),
              parts.scheme == "http", ["127.0.0.1", "localhost", "[::1]", "::1"].contains(parts.host),
              parts.user == nil, parts.password == nil, parts.query == nil, parts.fragment == nil,
              parts.path.isEmpty || parts.path == "/", let url = parts.url,
              parts.port == nil || (1...65535).contains(parts.port!) else {
            throw ClientError.invalid("Use a local workspace URL, such as http://127.0.0.1:7140. Authentication and remote connections come later.")
        }
        self.url = url
    }
}

public enum InputRules {
    public static let maxBytes = 25 * 1024 * 1024
    public static func name(_ raw: String) throws -> String {
        let name = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty, name != ".", name != "..", name.unicodeScalars.count <= 200,
              !name.unicodeScalars.contains(where: { CharacterSet.controlCharacters.contains($0) || $0 == "/" || $0 == "\\" }) else {
            throw ClientError.invalid("Use 1–200 characters without slashes or control characters.")
        }
        return name
    }
    public static func size(_ bytes: Int) throws {
        guard (0...maxBytes).contains(bytes) else { throw ClientError.invalid("Files must be 25 MiB or smaller.") }
    }
}

public struct LibraryItem: Codable, Sendable, Identifiable, Hashable {
    public let id: String
    public let parentID: String?
    public let name: String
    public let kind: String
    public let byteSize: Int64
    public let trashedAt: String?
    enum CodingKeys: String, CodingKey {
        case id, name, kind
        case parentID = "parent_id", byteSize = "byte_size", trashedAt = "trashed_at"
    }
    public var isFolder: Bool { kind == "folder" }
}

public struct Library: Decodable, Sendable {
    public let items: [LibraryItem]
    public let folders: [LibraryItem]
    public let parent: LibraryItem?
    public let totalFiles: Int
    public let totalBytes: Int64
    public let trashCount: Int
    public let search: String
    public let trash: Bool
    enum CodingKeys: String, CodingKey {
        case items, folders, parent, search, trash
        case totalFiles = "total_files", totalBytes = "total_bytes", trashCount = "trash_count"
    }
}

public enum Multipart {
    public static func file(name rawName: String, bytes: Data, folder: String?, boundary: String) throws -> Data {
        let name = try InputRules.name(rawName).replacingOccurrences(of: "\"", with: "\\\"")
        try InputRules.size(bytes.count)
        var data = Data()
        if let folder {
            guard UUID(uuidString: folder) != nil else { throw ClientError.invalid("Invalid folder.") }
            data.append(Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"folder\"\r\n\r\n\(folder)\r\n".utf8))
        }
        data.append(Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"\(name)\"\r\nContent-Type: application/octet-stream\r\n\r\n".utf8))
        data.append(bytes)
        data.append(Data("\r\n--\(boundary)--\r\n".utf8))
        return data
    }
}
