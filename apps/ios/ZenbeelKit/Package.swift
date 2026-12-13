// swift-tools-version: 6.0
// SPDX-License-Identifier: MIT OR Apache-2.0
import PackageDescription

let package = Package(
    name: "ZenbeelKit",
    platforms: [.iOS(.v17), .macOS(.v13)],
    products: [.library(name: "ZenbeelKit", targets: ["ZenbeelKit"])],
    targets: [
        .target(name: "ZenbeelKit"),
        .testTarget(name: "ZenbeelKitTests", dependencies: ["ZenbeelKit"]),
        .testTarget(name: "ZenbeelIntegrationTests", dependencies: ["ZenbeelKit"])
    ]
)
