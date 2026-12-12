import Foundation
import Vision
import ImageIO
import CoreGraphics

// Receive only a rasterized page from the trusted local desktop renderer.
// No document paths, command-line options, shell invocation or persistent files.
struct Line: Encodable {
    let text: String
    let confidence: Float
    let x: Double
    let y: Double
    let height: Double
}
struct Failure: Error {}

func readPage() throws -> CGImage {
    let maxSize = 20 * 1024 * 1024
    let input = FileHandle.standardInput
    let data = input.readData(ofLength: maxSize + 1)
    guard data.count > 24, data.count <= maxSize, data.starts(with:[137,80,78,71,13,10,26,10]),
          let src = CGImageSourceCreateWithData(data as CFData, nil),
          CGImageSourceGetCount(src) == 1,
          let props = CGImageSourceCopyPropertiesAtIndex(src,0,nil) as? [CFString:Any],
          let width = props[kCGImagePropertyPixelWidth] as? Int,
          let height = props[kCGImagePropertyPixelHeight] as? Int,
          (16...5000).contains(width), (16...5000).contains(height),
          width * height <= 6200000,
          let image = CGImageSourceCreateImageAtIndex(src,0,nil) else { throw Failure() }
    return image
}

do {
    let image = try readPage()
    let task = VNRecognizeTextRequest()
    task.recognitionLevel = .accurate
    task.recognitionLanguages = ["zh-Hans","en-US"]
    task.usesLanguageCorrection = false
    try VNImageRequestHandler(cgImage:image,options:[:]).perform([task])
    let rows = (task.results ?? []).compactMap { result -> Line? in
        guard let line = result.topCandidates(1).first else { return nil }
        let box = result.boundingBox
        return Line(text:line.string,confidence:line.confidence,x:box.minX,y:1-box.midY,height:box.height)
    }
    let bytes=try JSONEncoder().encode(rows)
    guard bytes.count <= 2*1024*1024 else {throw Failure()}
    FileHandle.standardOutput.write(bytes)
} catch {
    FileHandle.standardError.write(Data("本页未能完成本机文字识别。".utf8))
    exit(2)
}
