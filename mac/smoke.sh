#!/bin/sh
# Rauchtest für die gebaute App (läuft im Mac-Job der CI und lokal).
# Aufruf: sh mac/smoke.sh
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/.." && pwd)
APP="$HOME/Library/Caches/thebrain-build/The Brain 2.0.app"
PY="$APP/Contents/Resources/python/bin/python3"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

echo "Signatur"
codesign --verify --deep --strict "$APP"

echo "Lizenztexte im App-Paket"
PYLIB=$(ls -d "$APP"/Contents/Resources/python/lib/python3.* | head -n 1)
for f in "$APP/Contents/Resources/LICENSE" "$APP/Contents/Resources/DRITTANBIETER.md" "$PYLIB/LICENSE.txt"; do
  [ -f "$f" ] || { echo "Fehlt: $f" >&2; exit 1; }
done
if ls "$PYLIB/lib-dynload/"_dbm.* >/dev/null 2>&1; then echo "_dbm sollte entfernt sein." >&2; exit 1; fi

echo "Kern startet mit eingebautem Python"
THEBRAIN_HOME="$WORK/home" THEBRAIN_TOKEN=rauchtest "$PY" -I -B -m thebrain serve --port 0 > "$WORK/out.txt" 2> "$WORK/err.txt" &
PID=$!
i=0
while [ $i -lt 150 ]; do
  if grep -q "^THEBRAIN_READY port=[0-9][0-9]*$" "$WORK/out.txt" 2>/dev/null; then break; fi
  sleep 0.1
  i=$((i + 1))
done
if ! grep -q "^THEBRAIN_READY port=" "$WORK/out.txt"; then
  echo "Keine Bereitmeldung." >&2
  cat "$WORK/err.txt" >&2
  kill "$PID" 2>/dev/null || true
  exit 1
fi
head -n 1 "$WORK/out.txt"
kill -TERM "$PID"
wait "$PID"
echo "Kern sauber beendet."

echo "Kern beendet sich ohne App"
# THEBRAIN_PARENT_PID=999999 ist nicht der echte Elternprozess: wie nach hartem Beenden der App
THEBRAIN_HOME="$WORK/home" THEBRAIN_TOKEN=rauchtest THEBRAIN_PARENT_PID=999999 "$PY" -I -B -m thebrain serve --port 0 > "$WORK/out2.txt" 2>> "$WORK/err.txt" &
PID=$!
i=0
while kill -0 "$PID" 2>/dev/null && [ $i -lt 150 ]; do
  sleep 0.1
  i=$((i + 1))
done
if kill -0 "$PID" 2>/dev/null; then
  echo "Kern läuft ohne App weiter." >&2
  kill "$PID" 2>/dev/null || true
  exit 1
fi
echo "Kern hat sich selbst beendet."

if pgrep -x TheBrain >/dev/null 2>&1; then
  echo "The Brain läuft schon, Prüfung des Beendens wird übersprungen."
else
  BIN="$APP/Contents/MacOS/TheBrain"
  core_running() { pgrep -f "$APP/Contents/Resources/python/bin/python3 -I -B -m thebrain serve" >/dev/null 2>&1; }
  wait_core() {
    i=0
    while ! core_running && [ $i -lt 150 ]; do sleep 0.1; i=$((i + 1)); done
    core_running
  }

  echo "Fenster öffnen: Die Oberfläche lädt und zeigt ein Beispiel-Brain"
  mkdir "$WORK/daten"
  "$PY" -I -B "$REPO/werkzeuge/beispiel.py" "$WORK/Mein Wissen"
  THEBRAIN_HOME="$WORK/daten" "$PY" -I -B -m thebrain vault add "$WORK/Mein Wissen" --name "Mein Wissen"
  THEBRAIN_HOME="$WORK/daten" "$PY" -I -B -m thebrain index mein-wissen
  THEBRAIN_HOME="$WORK/daten" "$BIN" > "$WORK/app.txt" 2>&1 &
  APID=$!
  wait_core || { echo "Kern startet aus der App nicht." >&2; kill -9 "$APID" 2>/dev/null; exit 1; }
  i=0
  while ! grep -q "Oberfläche bereit" "$WORK/app.txt" && [ $i -lt 600 ]; do sleep 0.1; i=$((i + 1)); done
  sleep 5   # Bild fertig zeichnen und späte Fehler abwarten
  if [ -n "${BILDER:-}" ]; then   # zum Ansehen im CI
    mkdir -p "$BILDER"
    screencapture -x "$BILDER/app.png" || echo "Kein Bildschirmfoto möglich."
  fi
  if ! grep -q "Oberfläche bereit" "$WORK/app.txt" || grep "Fehler der Oberfläche" "$WORK/app.txt" | grep -qv ": 3D: "; then
    echo "Die Oberfläche startet nicht sauber:" >&2
    cat "$WORK/app.txt" >&2
    kill -9 "$APID" 2>/dev/null
    exit 1
  fi
  grep "The Brain: " "$WORK/app.txt"   # „3D: …“ heißt nur: Dieser Rechner hat keine Grafikkarte dafür, dann kommt die Liste

  [ -f "$WORK/daten/logs/core-stderr.log" ] || { echo "Die App schreibt ihr Protokoll nicht in ihren Datenordner." >&2; kill -9 "$APID"; exit 1; }

  echo "App beenden wie ⌘Q: Rückgabewert 0, Kern weg"
  # SIGTERM läuft in der App über denselben Weg wie ⌘Q (NSApp.terminate)
  kill -TERM "$APID"
  ( sleep 20; kill -9 "$APID" 2>/dev/null ) >/dev/null 2>&1 &
  WATCH=$!
  set +e
  wait "$APID"
  RC=$?
  set -e
  kill "$WATCH" 2>/dev/null || true
  if [ "$RC" != 0 ]; then echo "App endet mit $RC statt 0 (launchd würde ein Anmeldeobjekt neu starten)." >&2; exit 1; fi
  sleep 1
  if core_running; then echo "Kern läuft nach dem Beenden weiter." >&2; exit 1; fi
  echo "App mit 0 beendet, Kern weg."

  echo "Öffnen über „open“ direkt nach dem Beenden klappt"
  open "$APP"
  wait_core || { echo "App startet nach ⌘Q über „open“ nicht." >&2; exit 1; }
  APID=$(pgrep -f "$BIN" | head -n 1)
  kill -TERM "$APID"
  i=0
  while kill -0 "$APID" 2>/dev/null && [ $i -lt 150 ]; do sleep 0.1; i=$((i + 1)); done
  if kill -0 "$APID" 2>/dev/null; then echo "App lässt sich nicht beenden." >&2; kill -9 "$APID"; exit 1; fi
  echo "Öffnen über Finder/Dock bleibt möglich."
fi

echo "PDF-Text über die Hülle (--pdf-text)"
"$PY" -I -B - "$WORK/probe.pdf" <<'PYEOF'
import sys
# Kleinste PDF mit Textebene, zwei Seiten
def pdf(pages, size=24):
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None,
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        stream = f"BT /F1 {size} Tf 72 650 Td ({text}) Tj ET"
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    f"/Resources << /Font << /F1 3 0 R >> >> /Contents {len(objs)} 0 R >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offs).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n".encode()
    return out
open(sys.argv[1], "wb").write(pdf(["Rauchtest Seite Eins", "Zweite Seite Leuchtturm"]))
open(sys.argv[1].replace("probe.pdf", "vorlage.pdf"), "wb").write(pdf(["Leuchtturm Rauchtest"], 48))
PYEOF
"$APP/Contents/MacOS/TheBrain" --pdf-text "$WORK/probe.pdf" > "$WORK/pdf.json"
cat "$WORK/pdf.json"
grep -q "Leuchtturm" "$WORK/pdf.json" || { echo "PDF-Text fehlt." >&2; exit 1; }
printf 'kein pdf' > "$WORK/kaputt.pdf"
if "$APP/Contents/MacOS/TheBrain" --pdf-text "$WORK/kaputt.pdf" > "$WORK/pdf2.json"; then
  echo "Kaputte PDF ohne Fehler." >&2; exit 1
fi
grep -q '"error"' "$WORK/pdf2.json" || { echo "Keine Fehlermeldung für kaputte PDF." >&2; exit 1; }
echo "PDF-Text klappt."

echo "Texterkennung mit Apple Vision (--ocr, --image-text)"
# Text-PDF als Bild rendern und zurück in eine PDF ohne Textebene: ein künstlicher Scan
sips -s format png "$WORK/vorlage.pdf" --out "$WORK/scan.png" >/dev/null
sips -s format pdf "$WORK/scan.png" --out "$WORK/scan.pdf" >/dev/null
"$APP/Contents/MacOS/TheBrain" --pdf-text "$WORK/scan.pdf" > "$WORK/scan-ohne.json"
if grep -qi "leuchtturm" "$WORK/scan-ohne.json"; then echo "Scan hat unerwartet eine Textebene." >&2; exit 1; fi
"$APP/Contents/MacOS/TheBrain" --pdf-text "$WORK/scan.pdf" --ocr --ocr-max 5 > "$WORK/scan.json"
cat "$WORK/scan.json"
grep -qi "leuchtturm" "$WORK/scan.json" || { echo "Texterkennung im Scan fehlt." >&2; exit 1; }
grep -q '"ocr":\[1\]' "$WORK/scan.json" || { echo "Erkannte Seite nicht markiert." >&2; exit 1; }
"$APP/Contents/MacOS/TheBrain" --image-text "$WORK/scan.png" > "$WORK/bild.json"
cat "$WORK/bild.json"
grep -qi "leuchtturm" "$WORK/bild.json" || { echo "Texterkennung im Bild fehlt." >&2; exit 1; }
if "$APP/Contents/MacOS/TheBrain" --image-text "$WORK/kaputt.pdf" > "$WORK/bild2.json"; then
  echo "Kaputtes Bild ohne Fehler." >&2; exit 1
fi
echo "Texterkennung klappt."

echo "Papierkorb (--trash)"
printf 'Wegwerf-Datei' > "$WORK/wegwerf.md"
"$APP/Contents/MacOS/TheBrain" --trash "$WORK/wegwerf.md" > "$WORK/trash.json"
cat "$WORK/trash.json"
grep -q '"ok":true' "$WORK/trash.json" || { echo "Papierkorb hat die Datei nicht angenommen." >&2; exit 1; }
[ ! -e "$WORK/wegwerf.md" ] || { echo "Datei liegt noch am alten Ort." >&2; exit 1; }
TRASHED=$(sed -n 's/.*"trashed":"\([^"]*\)".*/\1/p' "$WORK/trash.json" | sed 's#\\/#/#g')
[ -n "$TRASHED" ] && [ -e "$TRASHED" ] || { echo "Datei nicht im Papierkorb gefunden." >&2; exit 1; }
mkdir "$WORK/ordner"
if "$APP/Contents/MacOS/TheBrain" --trash "$WORK/ordner" > "$WORK/trash2.json"; then
  echo "Ordner wurde angenommen." >&2; exit 1
fi
[ -d "$WORK/ordner" ] || { echo "Ordner ist weg." >&2; exit 1; }
rm -f "$TRASHED"
echo "Papierkorb klappt."

echo "Tests mit eingebautem Python"
cd "$REPO"
"$PY" -I -B -m unittest discover -s tests -t .
