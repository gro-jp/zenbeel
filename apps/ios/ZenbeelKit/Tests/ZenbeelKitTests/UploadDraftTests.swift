// SPDX-License-Identifier: MIT OR Apache-2.0
import Foundation
import Testing
@testable import ZenbeelKit

@Suite("Review before uploading") struct UploadDraftTests {
    private let folder = LibraryItem(id: "a1111111-1111-4111-8111-111111111111", parentID: nil, name: "Receipts", kind: "folder", byteSize: 0, trashedAt: nil)

    @Test func reviewKeepsOriginalBytesAndFolderChoicesUntilConfirmation() throws {
        var bytes = Data([0, 1, 2, 3, 4])
        var folders = [folder]
        let draft = try UploadDraft(name: "Original.bin", bytes: bytes, folder: folder.id, folders: folders)
        bytes[0] = 99; folders.removeAll()
        #expect(draft.name == "Original.bin")
        #expect(draft.folder == folder.id)
        #expect(draft.folders == [folder])
        #expect(draft.size == 5)
        let request = try draft.request(name: " Reviewed-家族.pdf ", folder: folder.id.uppercased())
        #expect(request.name == "Reviewed-家族.pdf")
        #expect(request.folder == folder.id)
        #expect(try draft.destination(request.folder) == "Receipts")
        #expect(try request.body().range(of: Data([0, 1, 2, 3, 4])) != nil)
        #expect(try !String(decoding: request.body(), as: UTF8.self).contains("Original.bin"))
        let root = try draft.request(name: "root.bin", folder: nil)
        #expect(root.folder == nil)
        #expect(try draft.destination(nil) == "All files")
        #expect(request.id != root.id)
    }

    @Test func invalidNamesRemainEditableWithoutLosingTheSource() throws {
        let draft = try UploadDraft(name: "bad/name", bytes: Data([42]))
        for name in ["", "../file", "bad\nname", String(repeating: "x", count: 201)] {
            #expect(throws: ClientError.self) { try draft.request(name: name, folder: nil) }
        }
        let corrected = try draft.request(name: "fixed.txt", folder: nil)
        #expect(corrected.size == 1)
        #expect(try corrected.body().contains(42))
    }

    @Test func destinationsMustBeActiveFoldersFromTheCapturedWorkspace() throws {
        let file = LibraryItem(id: "22222222-2222-4222-8222-222222222222", parentID: nil, name: "File", kind: "file", byteSize: 0, trashedAt: nil)
        let trashed = LibraryItem(id: "33333333-3333-4333-8333-333333333333", parentID: nil, name: "Trash", kind: "folder", byteSize: 0, trashedAt: "2026-12-14T00:00:00Z")
        let malformed = LibraryItem(id: "invalid", parentID: nil, name: "Invalid", kind: "folder", byteSize: 0, trashedAt: nil)
        let draft = try UploadDraft(name: "file.txt", bytes: Data(), folders: [folder, folder, file, trashed, malformed])
        #expect(draft.folders == [folder])
        for id in [file.id, trashed.id, malformed.id, "44444444-4444-4444-8444-444444444444"] {
            #expect(throws: ClientError.self) { try draft.request(name: "file.txt", folder: id) }
            #expect(throws: ClientError.self) { try draft.destination(id) }
        }
        #expect(throws: ClientError.self) { try UploadDraft(name: "file.txt", bytes: Data(), folder: file.id, folders: [folder]) }
    }

    @Test func reviewEnforcesTheSameByteLimitAsAnUpload() throws {
        #expect(try UploadDraft(name: "empty", bytes: Data()).size == 0)
        #expect(try UploadDraft(name: "limit", bytes: Data(count: InputRules.maxBytes)).size == InputRules.maxBytes)
        #expect(throws: ClientError.self) { try UploadDraft(name: "large", bytes: Data(count: InputRules.maxBytes + 1)) }
    }
}
