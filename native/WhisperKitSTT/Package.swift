// swift-tools-version: 5.10
import PackageDescription

let package = Package(
    name: "WhisperKitSTT",
    platforms: [.macOS(.v14)],
    products: [.executable(name: "whisperkit-stt", targets: ["WhisperKitSTT"])],
    dependencies: [
        .package(url: "https://github.com/argmaxinc/argmax-oss-swift.git", exact: "1.1.1")
    ],
    targets: [
        .executableTarget(name: "WhisperKitSTT", dependencies: [
            .product(name: "WhisperKit", package: "argmax-oss-swift")
        ])
    ]
)
