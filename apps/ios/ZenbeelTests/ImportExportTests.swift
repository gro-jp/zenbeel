// SPDX-License-Identifier: MIT OR Apache-2.0
import XCTest
import ImageIO
import UniformTypeIdentifiers
import UIKit
@testable import Zenbeel

@MainActor final class ImportExportTests: XCTestCase {
    func testSystemShareProviderPreservesNameAndExactDocumentBytes() async throws {
        let original = Data([0, 255, 13, 10, 99])
        let provider = try SharePayload(name: "exact.bin", data: original).itemProvider()
        XCTAssertEqual(provider.suggestedName, "exact.bin")
        let received: Data = try await withCheckedThrowingContinuation { continuation in
            provider.loadDataRepresentation(forTypeIdentifier: UTType.data.identifier) { data, error in
                if let data { continuation.resume(returning: data) }
                else { continuation.resume(throwing: error ?? NSError(domain: "ShareProvider", code: 1)) }
            }
        }
        XCTAssertEqual(received, original)
    }
    func testSharedImageHasNoLocationOrExifAndDocumentsKeepExactBytes() throws {
        let renderer = UIGraphicsImageRenderer(size: CGSize(width: 4, height: 5))
        let image = renderer.image { context in UIColor.green.setFill(); context.fill(CGRect(x: 0, y: 0, width: 4, height: 5)) }
        let data = NSMutableData()
        let destination = try XCTUnwrap(CGImageDestinationCreateWithData(data, UTType.jpeg.identifier as CFString, 1, nil))
        CGImageDestinationAddImage(destination, try XCTUnwrap(image.cgImage), [
            kCGImagePropertyGPSDictionary: [kCGImagePropertyGPSLatitude: 35.0, kCGImagePropertyGPSLatitudeRef: "N"],
            kCGImagePropertyExifDictionary: [kCGImagePropertyExifUserComment: "private location"]
        ] as CFDictionary)
        XCTAssertTrue(CGImageDestinationFinalize(destination))
        let payload = try SharePayload(name: "private.jpg", data: data as Data)
        let source = try XCTUnwrap(CGImageSourceCreateWithData(payload.data as CFData, nil))
        let properties = try XCTUnwrap(CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any])
        XCTAssertNil(properties[kCGImagePropertyGPSDictionary])
        XCTAssertNil(properties[kCGImagePropertyExifDictionary])
        XCTAssertFalse(String(decoding: payload.data, as: UTF8.self).contains("private location"))
        let bytes = Data([0, 255, 13, 10, 99])
        XCTAssertEqual(try SharePayload(name: "exact.bin", data: bytes).data, bytes)
        XCTAssertThrowsError(try SharePayload(name: "corrupt.jpg", data: bytes))
    }
    func testCancellingScanCompletesWithoutProducingAFile() {
        var cancelled = false
        let coordinator = DocumentScanner.Coordinator { result in
            if case .failure(let error) = result { cancelled = error is CancellationError }
        }
        coordinator.cancel()
        XCTAssertTrue(cancelled)
    }
    func testScannedPdfContainsEveryPage() throws {
        let renderer = UIGraphicsImageRenderer(size: CGSize(width: 20, height: 30))
        let image = renderer.image { context in UIColor.white.setFill(); context.fill(CGRect(x: 0, y: 0, width: 20, height: 30)) }
        let pdf = try ScanPDF.make([image, image])
        let provider = try XCTUnwrap(CGDataProvider(data: pdf as CFData))
        XCTAssertEqual(try XCTUnwrap(CGPDFDocument(provider)).numberOfPages, 2)
        XCTAssertThrowsError(try ScanPDF.make([]))
    }
}
