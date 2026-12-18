// SPDX-License-Identifier: MIT OR Apache-2.0
import Foundation

public struct TextPreview: Decodable, Sendable, Identifiable {
    public static let maxBytes = 256 * 1024
    public let id: String
    public let name: String
    public let byteSize: Int64
    public let text: String
    enum CodingKeys: String, CodingKey { case id, name, text; case byteSize = "byte_size" }

    static func decode(_ data: Data, id: String) throws -> TextPreview {
        guard data.count <= 2 * 1024 * 1024,
              let result = try? JSONDecoder().decode(TextPreview.self, from: data),
              UUID(uuidString: result.id) == UUID(uuidString: id),
              let name = try? InputRules.name(result.name), name == result.name,
              result.byteSize >= 0, result.byteSize <= Int64(maxBytes),
              result.byteSize == Int64(result.text.utf8.count),
              !result.text.unicodeScalars.contains(where: {
                  ($0.value < 32 || (127...159).contains($0.value)) && ![9, 10, 13].contains($0.value)
              }) else {
            throw ClientError.invalid("This text preview could not be verified. Download the original instead.")
        }
        return result
    }
}
