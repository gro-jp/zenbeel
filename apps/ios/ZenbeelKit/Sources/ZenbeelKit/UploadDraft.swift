// SPDX-License-Identifier: MIT OR Apache-2.0
import Foundation

/// A source kept in memory while its name and destination are reviewed.
/// Creating a draft never sends bytes or creates an upload request.
public struct UploadDraft: Identifiable, Sendable {
    public let id = UUID()
    public let name: String
    public let folder: String?
    public let folders: [LibraryItem]
    public let size: Int
    private let content: Data

    public init(name: String, bytes: Data, folder: String? = nil, folders: [LibraryItem] = []) throws {
        try InputRules.size(bytes.count)
        var seen: Set<String> = []
        self.folders = folders.compactMap { item in
            guard item.isFolder, item.trashedAt == nil, let id = UUID(uuidString: item.id)?.uuidString.lowercased(),
                  seen.insert(id).inserted else { return nil }
            return LibraryItem(id: id, parentID: item.parentID, name: item.name, kind: item.kind, byteSize: item.byteSize, trashedAt: nil)
        }
        self.folder = try Self.selection(folder, from: self.folders)
        self.name = name; size = bytes.count; content = bytes
    }

    private static func selection(_ folder: String?, from folders: [LibraryItem]) throws -> String? {
        guard let folder else { return nil }
        guard let id = UUID(uuidString: folder)?.uuidString.lowercased(), folders.contains(where: { $0.id == id }) else {
            throw ClientError.invalid("Choose a destination from this workspace.")
        }
        return id
    }

    public func request(name: String, folder: String?) throws -> UploadRequest {
        try UploadRequest(name: name, bytes: content, folder: Self.selection(folder, from: folders))
    }

    public func destination(_ folder: String?) throws -> String {
        guard let id = try Self.selection(folder, from: folders) else { return "All files" }
        guard let selected = folders.first(where: { $0.id == id }) else {
            throw ClientError.invalid("Choose a destination from this workspace.")
        }
        return selected.name
    }
}
