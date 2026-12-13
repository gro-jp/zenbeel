// SPDX-License-Identifier: MIT OR Apache-2.0
// Regenerate the original app icon with: swift scripts/mobile/icon.swift
import AppKit
import CoreGraphics
import ImageIO
import UniformTypeIdentifiers
let context = CGContext(data: nil, width: 1024, height: 1024, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
context.scaleBy(x: 1024 / 108, y: 1024 / 108)
context.translateBy(x: 0, y: 108); context.scaleBy(x: 1, y: -1)
func color(_ red: CGFloat, _ green: CGFloat, _ blue: CGFloat) -> CGColor { CGColor(red: red / 255, green: green / 255, blue: blue / 255, alpha: 1) }
context.setFillColor(color(28, 81, 69)); context.fill(CGRect(x: 0, y: 0, width: 108, height: 108))
context.setFillColor(color(246, 245, 238))
context.beginPath(); context.move(to: CGPoint(x: 31, y: 24)); context.addLine(to: CGPoint(x: 64, y: 24)); context.addLine(to: CGPoint(x: 78, y: 38)); context.addLine(to: CGPoint(x: 78, y: 85)); context.addLine(to: CGPoint(x: 31, y: 85)); context.closePath(); context.fillPath()
context.setFillColor(color(147, 181, 163)); context.beginPath(); context.move(to: CGPoint(x: 64, y: 24)); context.addLine(to: CGPoint(x: 64, y: 38)); context.addLine(to: CGPoint(x: 78, y: 38)); context.closePath(); context.fillPath()
context.setStrokeColor(color(28, 81, 69)); context.setLineWidth(4); context.setLineCap(.round)
for (y, end) in [(50, 67), (61, 67), (72, 58)] { context.move(to: CGPoint(x: 41, y: y)); context.addLine(to: CGPoint(x: end, y: y)); context.strokePath() }
let path = URL(fileURLWithPath: "apps/ios/Zenbeel/Assets.xcassets/AppIcon.appiconset/icon.png")
try FileManager.default.createDirectory(at: path.deletingLastPathComponent(), withIntermediateDirectories: true)
let destination = CGImageDestinationCreateWithURL(path as CFURL, UTType.png.identifier as CFString, 1, nil)!
CGImageDestinationAddImage(destination, context.makeImage()!, nil)
precondition(CGImageDestinationFinalize(destination))
