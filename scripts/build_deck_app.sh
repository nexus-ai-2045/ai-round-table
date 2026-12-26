#!/usr/bin/env bash
set -euo pipefail

# RoundtableDeck.app（macOS アプリバンドル）を dist/RoundtableDeck.app へ生成する。
SCRIPT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PKG_DIR="$SCRIPT_DIR/desktop/RoundtableDeck"
APP_DIR="$SCRIPT_DIR/dist/RoundtableDeck.app"
CONTENTS_DIR="$APP_DIR/Contents"
MACOS_DIR="$CONTENTS_DIR/MacOS"

echo "[build] Compiling RoundtableDeck (release)..."
cd "$PKG_DIR"
swift build -c release

BIN_PATH="$PKG_DIR/.build/release/RoundtableDeck"
if [[ ! -x "$BIN_PATH" ]]; then
  echo "ERROR: release binary not found at $BIN_PATH" >&2
  exit 1
fi

python3 - "$APP_DIR" <<'PY'
import pathlib, shutil, sys
p = pathlib.Path(sys.argv[1])
if p.exists():
    shutil.rmtree(p)
PY

mkdir -p "$MACOS_DIR"
cp "$BIN_PATH" "$MACOS_DIR/RoundtableDeck"
chmod 755 "$MACOS_DIR/RoundtableDeck"

cat > "$CONTENTS_DIR/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleExecutable</key>
  <string>RoundtableDeck</string>
  <key>CFBundleIdentifier</key>
  <string>dev.nexusai.roundtable-deck</string>
  <key>CFBundleName</key>
  <string>Roundtable Deck</string>
  <key>CFBundleDisplayName</key>
  <string>Roundtable Deck</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>0.4.0</string>
  <key>CFBundleVersion</key>
  <string>1</string>
  <key>LSMinimumSystemVersion</key>
  <string>14.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
</dict>
</plist>
PLIST

echo "APP_BUNDLE_CREATED: $APP_DIR"
ls -la "$MACOS_DIR"
