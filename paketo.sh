#!/bin/bash
# Ndërton paketat për Mac (.dmg), Windows (.zip) dhe Linux (.tar.gz) në dist/.
set -euo pipefail
cd "$(dirname "$0")"
W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
A="$W/dmg/Media Extractor.app/Contents"
mkdir -p "$A/MacOS" "$A/Resources/static" "$W/i.iconset" dist
cp server.py setup.sh "$A/Resources/"; cp static/*.html "$A/Resources/static/"

cat > "$A/MacOS/launcher" <<'SH'
#!/bin/bash
R="$(cd "$(dirname "$0")/../Resources" && pwd)"
if ! /usr/bin/xcode-select -p >/dev/null 2>&1; then
  /usr/bin/xcode-select --install >/dev/null 2>&1
  /usr/bin/osascript -e 'display dialog "Duhet Python nga Apple (Command Line Tools). Kliko Install në dritaren që u hap, prit të mbarojë, pastaj hape përsëri Media Extractor." buttons {"OK"} default button 1 with title "Media Extractor"' >/dev/null
  exit 0
fi
export MX_HOME="$HOME/Library/Application Support/Media Extractor"
mkdir -p "$MX_HOME"
PYTHONDONTWRITEBYTECODE=1 nohup /usr/bin/python3 "$R/server.py" >"$MX_HOME/log.txt" 2>&1 </dev/null &
SH
chmod +x "$A/MacOS/launcher" "$A/Resources/setup.sh"

cat > "$A/Info.plist" <<'P'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Media Extractor</string>
<key>CFBundleIdentifier</key><string>local.media-extractor</string>
<key>CFBundleExecutable</key><string>launcher</string>
<key>CFBundleIconFile</key><string>icon</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>1.0</string>
<key>CFBundleVersion</key><string>1</string>
<key>LSMinimumSystemVersion</key><string>12.0</string>
<key>LSUIElement</key><true/>
<key>LSArchitecturePriority</key><array><string>arm64</string><string>x86_64</string></array>
</dict></plist>
P

cat > "$W/icon.js" <<'J'
ObjC.import("AppKit");
function run(a) {
  const n = 1024, r = $.NSBitmapImageRep.alloc.initWithBitmapDataPlanesPixelsWidePixelsHighBitsPerSampleSamplesPerPixelHasAlphaIsPlanarColorSpaceNameBytesPerRowBitsPerPixel(null, n, n, 8, 4, true, false, $.NSDeviceRGBColorSpace, 0, 0);
  $.NSGraphicsContext.setCurrentContext($.NSGraphicsContext.graphicsContextWithBitmapImageRep(r));
  const c = (r, g, b) => $.NSColor.colorWithSRGBRedGreenBlueAlpha(r, g, b, 1);
  $.NSGradient.alloc.initWithStartingColorEndingColor(c(.631, 0, 1), c(.851, .102, .659))
    .drawInBezierPathAngle($.NSBezierPath.bezierPathWithRoundedRectXRadiusYRadius($.NSMakeRect(100, 100, 824, 824), 185, 185), -45);
  $.NSColor.whiteColor.setFill;
  const p = $.NSBezierPath.bezierPath;
  [[452,760],[572,760],[572,540],[700,540],[512,350],[324,540],[452,540]].forEach(([x, y], i) => i ? p.lineToPoint($.NSMakePoint(x, y)) : p.moveToPoint($.NSMakePoint(x, y)));
  p.closePath; p.fill;
  $.NSBezierPath.bezierPathWithRoundedRectXRadiusYRadius($.NSMakeRect(312, 250, 400, 60), 30, 30).fill;
  r.representationUsingTypeProperties($.NSBitmapImageFileTypePNG, $()).writeToFileAtomically(a[0], true);
}
J
osascript -l JavaScript "$W/icon.js" "$W/icon.png" >/dev/null
for s in 16 32 128 256 512; do
  sips -z $s $s "$W/icon.png" --out "$W/i.iconset/icon_${s}x$s.png" >/dev/null
  sips -z $((s*2)) $((s*2)) "$W/icon.png" --out "$W/i.iconset/icon_${s}x$s@2x.png" >/dev/null
done
iconutil -c icns "$W/i.iconset" -o "$A/Resources/icon.icns"

cat > "$W/dmg/Lexo.txt" <<'T'
MEDIA EXTRACTOR (Mac, macOS 12 ose më i ri)

1. Tërhiq "Media Extractor" te dosja Applications dhe hape prej andej.
2. Herën e parë macOS e bllokon, sepse aplikacioni nuk është i verifikuar nga Apple.
   Nëse i beson atij që ta dërgoi: System Settings > Privacy & Security > Open Anyway.
3. Aplikacioni hapet në shfletues. Kliko "Instalo mjetet" (rreth 135 MB, vetëm një herë).
4. Ngjit linkun, zgjidh formatin, shkarko.

Për telefon: kliko "Ndize" te "Përdore nga telefoni ose tableti".
Skedarët ruhen te Downloads/Media Extractor.
Shkarko vetëm përmbajtje që e ke tënden ose ke leje ta përdorësh.
T
ln -s /Applications "$W/dmg/Applications"
codesign --force --sign - "$W/dmg/Media Extractor.app"
codesign --verify --strict "$W/dmg/Media Extractor.app"
hdiutil create -quiet -ov -volname "Media Extractor" -srcfolder "$W/dmg" -format UDZO "dist/Media Extractor Mac.dmg"

# Windows
D="$W/win/Media Extractor"
mkdir -p "$D/app/static"
cp server.py windows/setup.ps1 windows/start.ps1 "$D/app/"; cp static/*.html "$D/app/static/"
# cmd dhe shënimet duan CRLF
sed 's/$/\r/' "windows/Media Extractor.cmd" > "$D/Media Extractor.cmd"
sed 's/$/\r/' windows/Lexo.txt > "$D/Lexo.txt"
rm -f "dist/Media Extractor Windows.zip"
(cd "$W/win" && zip -qrX "$OLDPWD/dist/Media Extractor Windows.zip" "Media Extractor")

# Linux
L="$W/linux/media-extractor"
mkdir -p "$L/app/static"
cp server.py setup.sh "$L/app/"; cp static/*.html "$L/app/static/"; cp linux/nis.sh linux/Lexo.txt "$L/"
COPYFILE_DISABLE=1 tar --no-xattrs --uid 0 --gid 0 --uname root --gname root -czf "dist/Media Extractor Linux.tar.gz" -C "$W/linux" media-extractor
echo "Gati: dist/"
