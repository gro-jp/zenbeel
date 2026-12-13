// SPDX-License-Identifier: MIT OR Apache-2.0
import Foundation

public enum PNGPrivacy {
    /// Remove metadata chunks from a freshly encoded PNG without changing pixels
    /// or the CRC of any retained chunk. Apple encoders add eXIf even with nil properties.
    public static func stripMetadata(_ data: Data) throws -> Data {
        let signature = Data([137, 80, 78, 71, 13, 10, 26, 10])
        guard data.starts(with: signature) else { throw ClientError.invalid("Invalid PNG signature.") }
        var result = signature
        var cursor = 8
        var header = false
        var pixels = false
        let retained: Set<String> = ["IHDR", "PLTE", "IDAT", "IEND", "tRNS", "sRGB", "gAMA", "cHRM"]
        while cursor + 12 <= data.count {
            let length = data[cursor..<cursor + 4].reduce(0) { ($0 << 8) | Int($1) }
            guard length <= data.count - cursor - 12,
                  let kind = String(data: data[cursor + 4..<cursor + 8], encoding: .ascii) else {
                throw ClientError.invalid("Truncated PNG chunk.")
            }
            if !header {
                guard kind == "IHDR", length == 13 else { throw ClientError.invalid("Invalid PNG header.") }
                header = true
            }
            if kind == "IDAT" { pixels = true }
            if retained.contains(kind) { result.append(data[cursor..<cursor + length + 12]) }
            cursor += length + 12
            if kind == "IEND" {
                guard pixels, length == 0, cursor == data.count else { throw ClientError.invalid("Invalid PNG ending.") }
                return result
            }
        }
        throw ClientError.invalid("Incomplete PNG image.")
    }
}
