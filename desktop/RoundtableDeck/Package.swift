// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "RoundtableDeck",
    platforms: [
        .macOS(.v14)
    ],
    products: [
        .executable(name: "RoundtableDeck", targets: ["RoundtableDeck"])
    ],
    targets: [
        .executableTarget(
            name: "RoundtableDeck",
            path: "Sources/RoundtableDeck"
        )
    ]
)
