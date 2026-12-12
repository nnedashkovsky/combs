// Shapes strings with CoreText (the engine of Safari, Pages and other macOS apps) and prints glyph ids
// and positions in font units. Used by tests/harness.py to compare with HarfBuzz.
//
//   echo '{"font": "/path/Font.ttf", "texts": ["b́", "AV"]}' | ctshape
//   → [{"g": [69, 612], "x": [0, 615], "y": [0, 0], "adv": 615, "fallback": false}, …]
//
// The font is made from its own bytes (CGFont), never looked up by name, so an installed font with
// the same PostScript name cannot stand in for the file under test.
import CoreText
import Foundation

struct Req: Decodable { let font: String; let texts: [String] }
struct Res: Encodable { let g: [Int]; let x: [Double]; let y: [Double]; let adv: Double; let fallback: Bool }

let input = FileHandle.standardInput.readDataToEndOfFile()
guard let req = try? JSONDecoder().decode(Req.self, from: input) else {
    FileHandle.standardError.write("ctshape: bad request\n".data(using: .utf8)!); exit(2)
}
guard let provider = CGDataProvider(url: URL(fileURLWithPath: req.font) as CFURL),
      let cg = CGFont(provider) else {
    FileHandle.standardError.write("ctshape: cannot read font\n".data(using: .utf8)!); exit(2)
}
let upm = CGFloat(cg.unitsPerEm)
let font = CTFontCreateWithGraphicsFont(cg, upm, nil, nil)  // size = UPM: positions come out in font units
let psName = CTFontCopyPostScriptName(font) as String

var out: [Res] = []
for text in req.texts {
    let attr = NSAttributedString(string: text, attributes: [NSAttributedString.Key(kCTFontAttributeName as String): font])
    let line = CTLineCreateWithAttributedString(attr)
    var g: [Int] = [], xs: [Double] = [], ys: [Double] = []
    var fallback = false
    for run in CTLineGetGlyphRuns(line) as! [CTRun] {
        let attrs = CTRunGetAttributes(run) as NSDictionary
        if let f = attrs[kCTFontAttributeName as String] {
            if (CTFontCopyPostScriptName(f as! CTFont) as String) != psName { fallback = true }
        }
        let n = CTRunGetGlyphCount(run)
        var glyphs = [CGGlyph](repeating: 0, count: n)
        var pos = [CGPoint](repeating: .zero, count: n)
        CTRunGetGlyphs(run, CFRange(location: 0, length: n), &glyphs)
        CTRunGetPositions(run, CFRange(location: 0, length: n), &pos)
        for i in 0..<n { g.append(Int(glyphs[i])); xs.append(Double(pos[i].x)); ys.append(Double(pos[i].y)) }
    }
    let adv = CTLineGetTypographicBounds(line, nil, nil, nil)
    out.append(Res(g: g, x: xs, y: ys, adv: adv, fallback: fallback))
}
FileHandle.standardOutput.write(try! JSONEncoder().encode(out))
