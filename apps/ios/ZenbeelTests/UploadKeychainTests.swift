// SPDX-License-Identifier: MIT OR Apache-2.0
import XCTest
import CryptoKit
import Security
import ZenbeelKit
@testable import Zenbeel

@MainActor final class UploadKeychainTests: XCTestCase {
    func testMaximumUploadReopensWithExactBytesUsingTheDeviceKey() async throws {
        let service = "org.zenbeel.test.upload.\(UUID().uuidString)"
        let query: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                    kSecAttrService as String: service, kSecAttrAccount as String: "master-v1"]
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent("journal-test-\(UUID().uuidString)")
        defer { SecItemDelete(query as CFDictionary); try? FileManager.default.removeItem(at: directory) }
        let original = try RetainedUpload(workspace: "http://127.0.0.1:7140", destination: "All files",
            request: UploadRequest(name: "limit.bin", bytes: Data(repeating: 219, count: InputRules.maxBytes)))
        let expected = SHA256.hash(data: try original.encode())
        try await FileUploadJournal(directory: directory, cipher: EnvelopeUploadCipher(keyProvider: KeychainUploadKeyProvider(service: service))).save(original)
        let reopened = FileUploadJournal(directory: directory, cipher: EnvelopeUploadCipher(keyProvider: KeychainUploadKeyProvider(service: service)))
        let retained = try await reopened.load()
        let recovered = try XCTUnwrap(retained)
        XCTAssertEqual(recovered.request.size, InputRules.maxBytes)
        XCTAssertEqual(recovered.request.id, original.request.id)
        XCTAssertEqual(SHA256.hash(data: try recovered.encode()), expected)
        try await reopened.clear(requestID: original.request.id)
        let removed = try await reopened.load(); XCTAssertNil(removed)
    }

    func testDeviceKeyReopensTheJournalAndMissingKeysNeverResetIt() async throws {
        let service = "org.zenbeel.test.upload.\(UUID().uuidString)"
        let query: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                    kSecAttrService as String: service, kSecAttrAccount as String: "master-v1"]
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent("journal-test-\(UUID().uuidString)")
        defer { SecItemDelete(query as CFDictionary); try? FileManager.default.removeItem(at: directory) }
        let cipher = EnvelopeUploadCipher(keyProvider: KeychainUploadKeyProvider(service: service))
        let original = try RetainedUpload(workspace: "http://127.0.0.1:7140", destination: "All files",
            request: UploadRequest(name: "private.txt", bytes: Data([0, 1, 255, 13])))
        let journal = FileUploadJournal(directory: directory, cipher: cipher)
        let empty = try await journal.load(); XCTAssertNil(empty)
        XCTAssertEqual(SecItemCopyMatching(query as CFDictionary, nil), errSecItemNotFound)
        try await journal.save(original)
        var attributesQuery = query; attributesQuery[kSecReturnAttributes as String] = true
        var result: CFTypeRef?
        XCTAssertEqual(SecItemCopyMatching(attributesQuery as CFDictionary, &result), errSecSuccess)
        let attributes = try XCTUnwrap(result as? [String: Any])
        XCTAssertEqual(attributes[kSecAttrAccessible as String] as? String, kSecAttrAccessibleWhenUnlockedThisDeviceOnly as String)
        let encrypted = try Data(contentsOf: directory.appendingPathComponent("pending.enc"))
        let reopened = FileUploadJournal(directory: directory, cipher: EnvelopeUploadCipher(keyProvider: KeychainUploadKeyProvider(service: service)))
        let recovered = try await reopened.load()
        XCTAssertEqual(try recovered?.encode(), try original.encode())
        XCTAssertEqual(SecItemDelete(query as CFDictionary), errSecSuccess)
        do { _ = try await reopened.load(); XCTFail("A missing key must block recovery") } catch {}
        XCTAssertEqual(SecItemCopyMatching(query as CFDictionary, nil), errSecItemNotFound)
        XCTAssertEqual(try Data(contentsOf: directory.appendingPathComponent("pending.enc")), encrypted)
        try await reopened.clear(requestID: nil)
        let removed = try await reopened.load(); XCTAssertNil(removed)
    }
}
