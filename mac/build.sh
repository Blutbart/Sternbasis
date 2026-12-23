#!/bin/sh
# Baut „Sternbasis.app“ ohne Xcode (nur Command Line Tools) mit eingebautem Python.
# Aufruf: sh mac/build.sh [--zip] [install]
#   --zip    legt zusätzlich „Sternbasis-<version>.zip“ an
#   install  kopiert die App nach /Applications (sonst ~/Applications)
# Gebaut wird außerhalb von iCloud unter ~/Library/Caches/thebrain-build/.
set -eu

ZIP=0
INSTALL=0
for arg in "$@"; do
  case "$arg" in
    --zip) ZIP=1 ;;
    install) INSTALL=1 ;;
    *) echo "Unbekannte Option: $arg" >&2; exit 2 ;;
  esac
done

if [ "$(uname -s)" != "Darwin" ]; then echo "Der Bau läuft nur auf macOS." >&2; exit 1; fi
if [ "$(uname -m)" != "arm64" ]; then echo "Gebaut wird nur für Apple-Chips (arm64)." >&2; exit 1; fi

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/.." && pwd)
. "$HERE/python.env"
PY_MINOR=$(echo "$PY_VERSION" | cut -d. -f1-2)
VERSION=$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$REPO/thebrain/__init__.py")
[ -n "$VERSION" ] || { echo "Version in thebrain/__init__.py nicht gefunden." >&2; exit 1; }

BUILD="$HOME/Library/Caches/thebrain-build"
CACHE="$BUILD/downloads"
APP="$BUILD/Sternbasis.app"
RES="$APP/Contents/Resources"
mkdir -p "$CACHE"

echo "1/7 Python $PY_VERSION laden"
ARCHIVE="$CACHE/$PBS_FILE"
if [ ! -f "$ARCHIVE" ]; then
  # Das „+“ im Dateinamen muss in der Adresse codiert sein.
  URL="https://github.com/astral-sh/python-build-standalone/releases/download/$PBS_TAG/$(echo "$PBS_FILE" | sed 's/+/%2B/g')"
  curl -fL --retry 3 -o "$ARCHIVE.part" "$URL"
  mv "$ARCHIVE.part" "$ARCHIVE"
fi
ACTUAL=$(shasum -a 256 "$ARCHIVE" | cut -d' ' -f1)
if [ "$ACTUAL" != "$PBS_SHA256" ]; then
  echo "Prüfsumme stimmt nicht für $PBS_FILE" >&2
  echo "  erwartet:    $PBS_SHA256" >&2
  echo "  tatsächlich: $ACTUAL" >&2
  rm -f "$ARCHIVE"
  exit 1
fi

echo "2/7 App-Gerüst und Python entpacken"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$RES"
tar -xzf "$ARCHIVE" -C "$RES"
LIB="$RES/python/lib/python$PY_MINOR"
for d in test idlelib tkinter ensurepip turtledemo; do rm -rf "${LIB:?}/$d"; done
# dbm braucht die App nicht; das Modul ist mit GNU gdbm (GPL) gebaut, siehe DRITTANBIETER.md
rm -f "$LIB"/lib-dynload/_dbm.*.so "$LIB"/lib-dynload/_gdbm.*.so
find "$RES/python" -name "__pycache__" -type d -prune -exec rm -rf {} +

echo "3/7 Kern kopieren"
SITE="$LIB/site-packages"
mkdir -p "$SITE"
rsync -a --exclude "__pycache__" --exclude "*.pyc" "$REPO/thebrain/" "$SITE/thebrain/"
cp "$REPO/LICENSE" "$REPO/DRITTANBIETER.md" "$RES/"

echo "4/7 Hülle übersetzen"
swiftc -O -target arm64-apple-macos14.0 \
  -framework AppKit -framework WebKit -framework Carbon -framework ServiceManagement -framework UniformTypeIdentifiers -framework PDFKit -framework UserNotifications -framework Vision \
  -o "$APP/Contents/MacOS/TheBrain" "$HERE/Sources/main.swift"

echo "5/7 Symbol und Info.plist"
ICONWORK="$BUILD/icon"
rm -rf "$ICONWORK"
mkdir -p "$ICONWORK/AppIcon.iconset"
cp "$HERE/icon.png" "$ICONWORK/icon.png"
for s in 16 32 128 256 512; do
  sips -z $s $s "$ICONWORK/icon.png" --out "$ICONWORK/AppIcon.iconset/icon_${s}x${s}.png" >/dev/null
  d=$((s * 2))
  sips -z $d $d "$ICONWORK/icon.png" --out "$ICONWORK/AppIcon.iconset/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONWORK/AppIcon.iconset" -o "$RES/AppIcon.icns"
sed "s/__VERSION__/$VERSION/g" "$HERE/Info.plist" > "$APP/Contents/Info.plist"
printf 'APPL????' > "$APP/Contents/PkgInfo"

echo "   Python-Dateien vorübersetzen"
"$RES/python/bin/python3" -I -m compileall -q -j 0 "$LIB" >/dev/null || echo "   Hinweis: einige Dateien ließen sich nicht vorübersetzen."

echo "6/7 Signieren (ad hoc)"
find "$RES/python" -type f \( -name "*.so" -o -name "*.dylib" -o -perm -u+x \) | while IFS= read -r f; do
  if file -b "$f" | grep -q "Mach-O"; then
    codesign --force --sign - --timestamp=none "$f"
  fi
done
codesign --force --sign - --timestamp=none "$APP"
codesign --verify --deep --strict "$APP"
echo "   Signatur geprüft."

if [ "$ZIP" = 1 ]; then
  echo "7/7 ZIP anlegen"
  ZIPFILE="$BUILD/Sternbasis-$VERSION.zip"
  rm -f "$ZIPFILE"
  ditto -c -k --keepParent "$APP" "$ZIPFILE"
  echo "   $ZIPFILE"
fi

if [ "$INSTALL" = 1 ]; then
  TARGET=/Applications
  [ -w "$TARGET" ] || TARGET="$HOME/Applications"
  mkdir -p "$TARGET"
  if pgrep -f "(Sternbasis|The Brain 2.0).app/Contents/MacOS/TheBrain" >/dev/null 2>&1; then
    echo "Bitte Sternbasis zuerst beenden (früher: The Brain 2.0)." >&2
    exit 1
  fi
  rm -rf "$TARGET/Sternbasis.app"
  ditto "$APP" "$TARGET/Sternbasis.app"
  # Bei macOS anmelden, damit Spotlight und Launchpad die App sofort finden.
  LSREG=/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister
  [ -x "$LSREG" ] && "$LSREG" -f "$TARGET/Sternbasis.app" || echo "Hinweis: Anmeldung bei macOS (lsregister) nicht möglich." >&2
  echo "Installiert: $TARGET/Sternbasis.app"
  if [ -d "$TARGET/The Brain 2.0.app" ]; then echo "Die App hieß früher „The Brain 2.0“. Die alte kann in den Papierkorb, alle Daten bleiben."; fi
fi

echo "Fertig: $APP"
