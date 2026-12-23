"""Kommandozeile: python3 -m thebrain ..."""
import argparse
import sys
from datetime import datetime
from pathlib import Path

from .auszug import extract, plain
from .config import add_vault, app_home, get_vault, load_registry, remove_vault, update_vault, vault_data_dir
from .indexer import run_index
from .store import search


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="thebrain", description="Sternbasis – Ordner einbinden, einlesen, durchsuchen")
    sub = p.add_subparsers(dest="cmd", required=True)
    vault = sub.add_parser("vault", help="Eingebundene Ordner verwalten")
    vsub = vault.add_subparsers(dest="vcmd", required=True)
    add = vsub.add_parser("add", help="Ordner einbinden")
    add.add_argument("pfad")
    add.add_argument("--name")
    add.add_argument("--catalog", action="store_true", help="INDEX.md im Ordner schreiben und aktuell halten")
    vsub.add_parser("list", help="Eingebundene Ordner anzeigen")
    rm = vsub.add_parser("remove", help="Ordner austragen (er bleibt unverändert)")
    rm.add_argument("id")
    ex = vsub.add_parser("exclude", help="Ausschlussregeln anzeigen oder ändern")
    ex.add_argument("id")
    ex.add_argument("--add", action="append", default=[], metavar="REGEL")
    ex.add_argument("--remove", action="append", default=[], metavar="REGEL")
    idx = sub.add_parser("index", help="Ordner einlesen")
    idx.add_argument("id")
    se = sub.add_parser("search", help="Im Ordner suchen")
    se.add_argument("id")
    se.add_argument("suchtext", nargs="+")
    hl = sub.add_parser("hilfe", help="Hilfe als eigenständige HTML-Seite schreiben (zum Weitergeben)")
    hl.add_argument("ziel", help="Zieldatei oder Ordner")
    sub.add_parser("nas", help="Auf der NAS: den Kern im Container starten")
    kp = sub.add_parser("koppeln", help="Auf der NAS: Zeile zum Koppeln der Mac-App ausgeben")
    kp.add_argument("--alle-trennen", action="store_true", help="jeden gekoppelten Mac abmelden")
    um = sub.add_parser("umzug", help="Am Mac: Kopie der App-Daten für die NAS anlegen")
    um.add_argument("ziel", help="neuer Ordner für die Kopie")
    um.add_argument("--ordner", action="append", metavar="VON=NACH",
                    help="wo ein Ordner im Container liegt (ohne Angabe: /Volumes=/brains)")
    um.add_argument("--ohne-sicherungen", action="store_true", help="alte Sicherungsstände bleiben am Mac")
    sv = sub.add_parser("serve", help="Oberfläche über einen lokalen Webserver bereitstellen")
    sv.add_argument("--port", type=int, default=0)
    sv.add_argument("--open", action="store_true", help="im Standardbrowser öffnen")
    return p


def main(argv=None) -> int:
    args = _build_parser().parse_args(argv)
    home = app_home()
    try:
        if args.cmd == "vault" and args.vcmd == "add":
            v = add_vault(home, Path(args.pfad), args.name, catalog=args.catalog)
            print(f"Ordner eingebunden: {v.name} (Kennung: {v.id})")
            print(f"Ausschlüsse ändern: python3 -m thebrain vault exclude {v.id} --add REGEL")
            return 0
        if args.cmd == "vault" and args.vcmd == "list":
            vaults = load_registry(home)
            if not vaults:
                print("Noch kein Ordner eingebunden.")
            for v in vaults:
                print(f"{v.id}\t{v.name}\t{v.path}")
            return 0
        if args.cmd == "vault" and args.vcmd == "remove":
            remove_vault(home, args.id)
            print("Ordner ausgetragen. Er selbst und eine vorhandene INDEX.md bleiben unverändert.")
            return 0
        if args.cmd == "vault" and args.vcmd == "exclude":
            v = get_vault(home, args.id)
            if args.add or args.remove:
                rules = [r for r in v.exclude if r not in args.remove] + list(args.add)
                v = update_vault(home, args.id, {"exclude": rules})
            for r in v.exclude:
                print(r)
            return 0
        if args.cmd == "index":
            r = run_index(home, args.id)
            print(f"{r.notes} Seiten, {r.edges} Verweise, {r.broken} kaputte Verweise, "
                  f"{r.ambiguous} mehrdeutige Verweise, {r.skipped} übersprungen.")
            for w in r.warnings:
                print(f"Warnung: {w}")
            print(f"Katalog: {r.catalog}")
            print(f"Dauer: {r.seconds:.1f} s")
            if r.catalog.startswith("Konflikt"):
                return 2
            return 1 if r.catalog.startswith("Fehler") else 0
        if args.cmd == "hilfe":
            from .hilfe import write_standalone
            print(f"Hilfe geschrieben: {write_standalone(Path(args.ziel))}")
            return 0
        if args.cmd == "nas":
            from .nas import serve
            return serve(home)
        if args.cmd == "koppeln":
            from .nas import pairing
            pairing(home, datetime.now(), args.alle_trennen)
            return 0
        if args.cmd == "umzug":
            from . import umzug
            done = umzug.move(home, args.ziel, args.ordner or umzug.FOLDERS, backups=not args.ohne_sicherungen)
            print(f"Kopie für die NAS angelegt: {args.ziel} ({done['dateien']} Dateien). Die App-Daten hier sind unverändert.")
            for name, path in done["ordner"]:
                print(f"Im Container: {name} unter {path}")
            print(f"Nicht mitgenommen: {', '.join(done['hier']) or 'nichts'}")
            return 0
        if args.cmd == "serve":
            from .server import serve
            return serve(home, port=args.port, open_browser=args.open)
        if args.cmd == "search":
            get_vault(home, args.id)
            hits = search(vault_data_dir(home, args.id) / "index.sqlite", " ".join(args.suchtext))
            if not hits:
                print("Keine Treffer.")
            for h in hits:
                print(h["id"], h["title"], extract(plain(h["body"], headings=True), h["marks"], ("[", "]"), str), sep="\t")
            return 0
    except KeyError as e:
        print(f"Fehler: {e.args[0]}", file=sys.stderr)
        return 1
    except (ValueError, OSError) as e:
        print(f"Fehler: {e}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
