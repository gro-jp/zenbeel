// SPDX-License-Identifier: MIT OR Apache-2.0
import Foundation
import Testing
@testable import ZenbeelKit

struct PNGPrivacyTests {
    private let signature = Data([137, 80, 78, 71, 13, 10, 26, 10])
    private func chunk(_ kind: String, _ body: Data) -> Data {
        var length = UInt32(body.count).bigEndian
        var bytes = withUnsafeBytes(of: &length) { Data($0) }
        bytes.append(Data(kind.utf8)); bytes.append(body); bytes.append(Data(repeating: 0, count: 4))
        return bytes
    }
    @Test func metadataChunksAreRemovedAndImageChunksRemainByteIdentical() throws {
        let header = chunk("IHDR", Data(repeating: 0, count: 13))
        let pixels = chunk("IDAT", Data([1, 2, 3]))
        let end = chunk("IEND", Data())
        let clean = signature + header + pixels + end
        let image = signature + header + chunk("eXIf", Data("private GPS".utf8)) + chunk("tEXt", Data("private note".utf8)) + pixels + end
        #expect(try PNGPrivacy.stripMetadata(image) == clean)
        #expect(try PNGPrivacy.stripMetadata(clean) == clean)
    }
    @Test func malformedOrTruncatedPngIsRejected() {
        for data in [Data(), Data("not a PNG".utf8), signature, signature + chunk("IHDR", Data(repeating: 0, count: 13)).dropLast(), signature + chunk("IEND", Data())] {
            #expect(throws: ClientError.self) { try PNGPrivacy.stripMetadata(data) }
        }
    }
}
