import AppKit
import CoreGraphics
import ImageIO

// Synthetic raster-only PDF. No files from the project data directory are used.
let bounds = NSSize(width: 1200, height: 780)
let image = NSImage(size: bounds)
image.lockFocus()
NSColor.white.setFill()
NSRect(origin: .zero, size: bounds).fill()
let lines = [
    "监管报送数据质量测试",
    "第一条  合同号与借据号的组合不得重复。",
    "第二条  贷款余额保留两位小数。",
    "2026-11-30     CNY   12345.67"
]
for (index, text) in lines.enumerated() {
    (text as NSString).draw(
        at: NSPoint(x: 82, y: CGFloat(640 - index * 144)),
        withAttributes: [.font: NSFont.systemFont(ofSize: 44), .foregroundColor: NSColor.black])
}
image.unlockFocus()
let page = NSBitmapImageRep(data: image.tiffRepresentation!)!.cgImage!
let area = CGRect(x: 0, y: 0, width: 600, height: 390)
var box = area
let output = URL(fileURLWithPath: CommandLine.arguments[1])
let pdf = CGContext(output as CFURL, mediaBox: &box, nil)!
pdf.beginPDFPage(nil)
pdf.draw(page, in: area)
pdf.endPDFPage()
pdf.closePDF()
