// SPDX-License-Identifier: MIT OR Apache-2.0
import Foundation
import Security
import ZenbeelKit

struct KeychainUploadKeyProvider: UploadKeyProvider {
    let service: String
    init(service: String = "org.zenbeel.app.pending-upload.kek.v1") { self.service = service }
    func masterKey(createIfMissing: Bool) throws -> Data {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: "master-v1",
            kSecAttrSynchronizable as String: false,
        ]
        var search = query
        search[kSecReturnData as String] = true
        search[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status = SecItemCopyMatching(search as CFDictionary, &result)
        if status == errSecSuccess {
            guard let key = result as? Data, key.count == 32 else { throw unavailable() }
            return key
        }
        guard status == errSecItemNotFound, createIfMissing else { throw unavailable() }
        var key = Data(count: 32)
        let randomStatus = key.withUnsafeMutableBytes { SecRandomCopyBytes(kSecRandomDefault, $0.count, $0.baseAddress!) }
        guard randomStatus == errSecSuccess else { throw unavailable() }
        var insertion = query
        insertion[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        insertion[kSecValueData as String] = key
        let inserted = SecItemAdd(insertion as CFDictionary, nil)
        if inserted == errSecDuplicateItem { return try masterKey(createIfMissing: false) }
        guard inserted == errSecSuccess else { throw unavailable() }
        return key
    }
    private func unavailable() -> ClientError { .invalid("The device upload key is unavailable. Unlock the device and retry recovery.") }
}

enum UploadStorage {
    static func queue() -> FileUploadQueue {
        FileUploadQueue(directory: URL.applicationSupportDirectory.appendingPathComponent("pending-upload-v1"),
                        cipher: EnvelopeUploadCipher(keyProvider: KeychainUploadKeyProvider()))
    }
    static func journal() -> FileUploadJournal {
        FileUploadJournal(directory: URL.applicationSupportDirectory.appendingPathComponent("pending-upload-v1"),
                          cipher: EnvelopeUploadCipher(keyProvider: KeychainUploadKeyProvider()))
    }
}
