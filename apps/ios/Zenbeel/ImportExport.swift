// SPDX-License-Identifier: MIT OR Apache-2.0
import SwiftUI
import UniformTypeIdentifiers
import VisionKit
import ImageIO
import ZenbeelKit

struct SharePayload: Identifiable {
    let id = UUID()
    let name: String
    let data: Data
    init(name: String, data: Data) throws {
        if let image = UIImage(data: data) {
            // Rendering fresh pixels removes EXIF/GPS and normalizes orientation.
            let format = UIGraphicsImageRendererFormat(); format.scale = 1
            let renderer = UIGraphicsImageRenderer(size: image.size, format: format)
            let clean = renderer.image { _ in image.draw(in: CGRect(origin: .zero, size: image.size)) }
            let png = NSMutableData()
            guard let pixels = clean.cgImage,
                  let destination = CGImageDestinationCreateWithData(png, UTType.png.identifier as CFString, 1, nil) else {
                throw ClientError.invalid("The image could not be prepared for sharing.")
            }
            CGImageDestinationAddImage(destination, pixels, nil)
            guard CGImageDestinationFinalize(destination) else { throw ClientError.invalid("The image could not be prepared for sharing.") }
            self.data = try PNGPrivacy.stripMetadata(png as Data)
            self.name = (name as NSString).deletingPathExtension + ".png"
        } else {
            if UTType(filenameExtension: (name as NSString).pathExtension)?.conforms(to: .image) == true {
                throw ClientError.invalid("This image cannot be safely prepared for sharing.")
            }
            self.name = name; self.data = data
        }
    }
}

struct ShareSheet: UIViewControllerRepresentable {
    let payload: SharePayload
    func makeUIViewController(context: Context) -> UIActivityViewController {
        let provider = NSItemProvider()
        provider.suggestedName = payload.name
        let data = payload.data
        let type = UTType(filenameExtension: (payload.name as NSString).pathExtension) ?? .data
        provider.registerDataRepresentation(forTypeIdentifier: type.identifier, visibility: .all) { completion in
            completion(data, nil); return nil
        }
        let controller = UIActivityViewController(activityItems: [], applicationActivities: nil)
        controller.activityItemsConfiguration = UIActivityItemsConfiguration(itemProviders: [provider])
        return controller
    }
    func updateUIViewController(_ controller: UIActivityViewController, context: Context) { }
}

enum ScanPDF {
    static func make(_ images: [UIImage]) throws -> Data {
        guard !images.isEmpty else { throw ClientError.invalid("Scan at least one page.") }
        let bounds = CGRect(x: 0, y: 0, width: 612, height: 792)
        let pdf = UIGraphicsPDFRenderer(bounds: bounds).pdfData { renderer in
            for image in images {
                renderer.beginPage()
                let scale = min(572 / image.size.width, 752 / image.size.height)
                let size = CGSize(width: image.size.width * scale, height: image.size.height * scale)
                image.draw(in: CGRect(x: (612 - size.width) / 2, y: (792 - size.height) / 2, width: size.width, height: size.height))
            }
        }
        try InputRules.size(pdf.count)
        return pdf
    }
}
struct DocumentScanner: UIViewControllerRepresentable {
    let completion: (Result<Data, Error>) -> Void
    func makeCoordinator() -> Coordinator { Coordinator(completion) }
    func makeUIViewController(context: Context) -> VNDocumentCameraViewController {
        let controller = VNDocumentCameraViewController(); controller.delegate = context.coordinator; return controller
    }
    func updateUIViewController(_ controller: VNDocumentCameraViewController, context: Context) { }
    // VisionKit invokes these UIKit delegate callbacks on the main thread.
    @MainActor final class Coordinator: NSObject, @preconcurrency VNDocumentCameraViewControllerDelegate {
        let completion: (Result<Data, Error>) -> Void
        init(_ completion: @escaping (Result<Data, Error>) -> Void) { self.completion = completion }
        func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFinishWith scan: VNDocumentCameraScan) {
            completion(Result { try ScanPDF.make((0..<scan.pageCount).map { scan.imageOfPage(at: $0) }) })
        }
        func cancel() { completion(.failure(CancellationError())) }
        func documentCameraViewControllerDidCancel(_ controller: VNDocumentCameraViewController) { cancel() }
        func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFailWithError error: Error) { completion(.failure(error)) }
    }
}
