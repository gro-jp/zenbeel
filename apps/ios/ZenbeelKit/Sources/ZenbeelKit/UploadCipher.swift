// SPDX-License-Identifier: MIT OR Apache-2.0
import Foundation
import Sodium

public protocol UploadCipher: Sendable {
    func seal(_ plaintext: Data) throws -> Data
    func open(_ ciphertext: Data) throws -> Data
}

/// Production implementations protect this key with the device Keychain.
public protocol UploadKeyProvider: Sendable {
    /// Decryption must never replace a missing or unavailable key.
    func masterKey(createIfMissing: Bool) throws -> Data
}

/// Each record has a fresh XChaCha20-Poly1305 DEK, wrapped by the device's KEK.
public struct EnvelopeUploadCipher: UploadCipher {
    private let keyProvider: any UploadKeyProvider
    private static let header = Data("ZBUE0001".utf8)
    private static let keyContext = Array("Zenbeel/upload-envelope/v1/key".utf8)
    private static let wrappedKeySize = 24 + 32 + 16
    public init(keyProvider: any UploadKeyProvider) { self.keyProvider = keyProvider }

    public func seal(_ plaintext: Data) throws -> Data {
        guard plaintext.count <= RetainedUpload.maxEncodedBytes else { throw failure() }
        let aead = Sodium().aead.xchacha20poly1305ietf
        var master = Array(try keyProvider.masterKey(createIfMissing: true))
        var key = aead.key()
        defer { Sodium().utils.zero(&master); Sodium().utils.zero(&key) }
        guard master.count == 32,
              let wrapped: [UInt8] = aead.encrypt(message: key, secretKey: master, additionalData: Self.keyContext),
              wrapped.count == Self.wrappedKeySize else { throw failure() }
        let prefix = Self.header + Data(wrapped)
        guard let payload: [UInt8] = aead.encrypt(message: Array(plaintext), secretKey: key, additionalData: Array(prefix)) else { throw failure() }
        return prefix + Data(payload)
    }

    public func open(_ ciphertext: Data) throws -> Data {
        let prefixSize = Self.header.count + Self.wrappedKeySize
        guard ciphertext.count >= prefixSize + 40, ciphertext.count <= RetainedUpload.maxEncryptedBytes,
              ciphertext.prefix(8) == Self.header else { throw failure() }
        let aead = Sodium().aead.xchacha20poly1305ietf
        var master = Array(try keyProvider.masterKey(createIfMissing: false))
        defer { Sodium().utils.zero(&master) }
        guard master.count == 32,
              var key = aead.decrypt(nonceAndAuthenticatedCipherText: Array(ciphertext.dropFirst(8).prefix(Self.wrappedKeySize)),
                                     secretKey: master, additionalData: Self.keyContext), key.count == 32 else { throw failure() }
        defer { Sodium().utils.zero(&key) }
        guard let plaintext = aead.decrypt(nonceAndAuthenticatedCipherText: Array(ciphertext.dropFirst(prefixSize)),
                                          secretKey: key, additionalData: Array(ciphertext.prefix(prefixSize))) else { throw failure() }
        return Data(plaintext)
    }

    private func failure() -> ClientError { .invalid("The encrypted local copy could not be opened. It was kept.") }
}
