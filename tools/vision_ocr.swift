// vision-ocr IMAGE...: Apple Vision text recognition (VNRecognizeTextRequest, accurate, language
// correction on), one JSON line per image: {"image": path, "text": lines joined by newlines}.
// Compiled on first use by tools/ocr.py.
import Foundation
import Vision

for path in CommandLine.arguments.dropFirst() {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = true
    request.recognitionLanguages = ["en-US"]
    var record: [String: String] = ["image": path]
    do {
        try VNImageRequestHandler(url: URL(fileURLWithPath: path), options: [:]).perform([request])
        record["text"] = (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }.joined(separator: "\n")
    } catch {
        record["error"] = "\(error)"
    }
    let data = try JSONSerialization.data(withJSONObject: record, options: [.sortedKeys])
    print(String(decoding: data, as: UTF8.self))
}
