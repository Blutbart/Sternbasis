#!/usr/bin/env python3
"""Macht aus den Aufnahmen der Stimme die Tondateien der App: Stille an den Enden weg, gleiche Lautstärke, ein Hauch Raum, MP3.

Aufruf: python3 werkzeuge/stimme/fertigen.py ORDNER_MIT_WAV   (je Satz <id>.wav, die Kennungen liefert saetze.mjs)
Braucht node und ffmpeg. Schreibt thebrain/web/stimme/<id>.mp3 und stimme.json (Wortlaut → Datei, Sekunden).
Es genügen die neuen Sätze: Was schon fertig ist, bleibt. Weg kommt nur, was so nicht mehr in der App steht.
"""
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent.parent / "thebrain" / "web" / "stimme"
LEVEL = -21.0     # mittlere Lautstärke in dB, gemessen ohne die Stille an den Enden
QUIET = "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.04"
TRIM = f"{QUIET},areverse,{QUIET.replace('0.04', '0.10')},areverse"
ROOM = "apad=pad_dur=0.25,aecho=1:0.9:23|41|67|97:0.10|0.08|0.06|0.04"   # klein und metallisch, wie in einem Würfel
SLOT = 1.8        # höchstens so viel länger als sein Text darf ein Satz dauern, sonst wird das Bild zu langsam (SLOWEST in stimme.js)


def ffmpeg(*args) -> str:
    done = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", *map(str, args)], capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(done.stderr[-800:])
    return done.stderr


def finish(source: Path, target: Path) -> float:
    mean = float(re.search(r"mean_volume: (-?[\d.]+) dB", ffmpeg("-i", source, "-af", f"{TRIM},volumedetect", "-f", "null", "-"))[1])
    ffmpeg("-y", "-i", source, "-af", f"{TRIM},volume={LEVEL - mean:.2f}dB,{ROOM},alimiter=limit=0.89:level=false",
           "-map_metadata", "-1", "-ac", 1, "-ar", 24000, "-c:a", "libmp3lame", "-b:a", "56k", target)
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(target)], capture_output=True, text=True, check=True)
    return round(float(probe.stdout), 2)


def main() -> None:
    folder = Path(sys.argv[1])
    lines = json.loads(subprocess.run(["node", str(HERE / "saetze.mjs")], capture_output=True, text=True, check=True).stdout)
    OUT.mkdir(exist_ok=True)
    there = [line for line in lines if (folder / f"{line['id']}.wav").is_file()]
    with ThreadPoolExecutor(4) as pool:
        lengths = list(pool.map(lambda line: finish(folder / f"{line['id']}.wav", OUT / f"{line['id']}.mp3"), there))
    old = json.loads((OUT / "stimme.json").read_text(encoding="utf-8")) if (OUT / "stimme.json").is_file() else {}
    fresh = {line["text"]: [line["id"], length] for line, length in zip(there, lengths)}
    book = {line["text"]: fresh.get(line["text"]) or old.get(line["text"]) for line in lines}
    book = {text: entry for text, entry in book.items() if entry}
    (OUT / "stimme.json").write_text(json.dumps(book, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    known = {f"{name}.mp3" for name, _ in book.values()}
    for file in OUT.glob("*.mp3"):
        if file.name not in known:
            file.unlink()   # der Satz steht so nicht mehr in der App
    print(f"{len(there)} neu, {len(book)} von {len(lines)} Sätzen, {sum(length for _, length in book.values()) / 60:.1f} Minuten, {sum(p.stat().st_size for p in OUT.iterdir()) / 1e6:.1f} MB")
    for line, length in zip(there, lengths):
        if length > SLOT * line["platz"]:
            print(f"Zu lang: {length} s für {line['platz']} s: {line['text']}")


if __name__ == "__main__":
    main()
