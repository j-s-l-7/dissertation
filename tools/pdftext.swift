// Prints the text of each PDF given on the command line (pages separated by form feeds, files by a "\u{1}" line).
// Uses macOS PDFKit, so no third-party PDF library is needed. Build: swiftc -O tools/pdftext.swift -o ../tools/bin/pdftext
import Foundation
import PDFKit

for path in CommandLine.arguments.dropFirst() {
    guard let doc = PDFDocument(url: URL(fileURLWithPath: path)) else {
        FileHandle.standardError.write("cannot open \(path)\n".data(using: .utf8)!)
        print("\u{1}")
        continue
    }
    for i in 0..<doc.pageCount {
        print(doc.page(at: i)?.string ?? "")
        print("\u{0C}")
    }
    print("\u{1}")
}
