// swift-tools-version: 6.0
// SPDX-License-Identifier: MIT OR Apache-2.0
import PackageDescription

let package = Package(
    name: "ZenbeelKit",
    platforms: [.iOS(.v17), .macOS(.v13)],
    products: [.library(name: "ZenbeelKit", targets: ["ZenbeelKit"])],
    dependencies: [
        .package(url: "https://github.com/jedisct1/swift-sodium.git", revision: "19d6edbb70bce36891993518cd399a043153007a")
    ],
    targets: [
        .target(name: "ZenbeelKit", dependencies: [.product(name: "Sodium", package: "swift-sodium")]),
        .testTarget(name: "ZenbeelKitTests", dependencies: ["ZenbeelKit"]),
        .testTarget(name: "ZenbeelIntegrationTests", dependencies: ["ZenbeelKit"])
    ]
)
