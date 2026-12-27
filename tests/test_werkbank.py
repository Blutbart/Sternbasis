"""Die Werkbank: Was ChatGPT lesen und schreiben darf, entscheidet sich nur hier. Also muss alles andere abprallen."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unicodedata
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from tests.helpers import make_vault
from tests.test_codex_echt import png
from thebrain import codex, config, pdftext, werkbank

FILES = {
    "AGENTS.md": "# Oben\n", "Haus/AGENTS.md": "# Haus\n", "Haus/wiki/start.md": "# Start\n\nAlt.\n\nAlt und neu.\n",
    "Haus/wiki/technik/ofen.md": "# Ofen\n\nDer Ofen ist alt.\n", "Haus/wiki/liste.csv": "a;b\n", "Haus/wiki/.versteckt.md": "geheim\n",
    "Haus/raw/beleg.md": "Rechnung vom Ofenbauer\n", "Haus/raw/bild.png": png(), "Haus/raw/daten.bin": b"\0\1\2",
    "Haus/Privat/tagebuch.md": "Streng geheim\n", "Haus/wiki/Privat/x.md": "Streng geheim\n", "Haus/wiki/notiz.geheim.md": "Streng geheim\n",
    "Haus/.git/config": "geheim\n", "Garten/wiki/beet.md": "# Beet\n",
}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root, self.home = make_vault(self.base / "ablage", FILES), self.base / "daten"
        self.bench = self.open()

    def open(self, level="bearbeiten", brain="Haus", hidden=("Privat/", "*.geheim.md"), needs=(), calls=600, stop=None):
        return werkbank.Bench({"root": str(self.root), "brain": brain, "level": level, "hidden": list(hidden), "needs": list(needs),
                               "calls": calls, "home": str(self.home), "vault": "ablage"}, stop)

    def call(self, name, **args):
        """(Text der Antwort, ging es schief?)"""
        content, failed = self.bench.call(name, args)
        return "\n".join(c.get("text", f"[{c['type']}]") for c in content), failed

    def good(self, name, **args):
        text, failed = self.call(name, **args)
        self.assertFalse(failed, text)
        return text

    def bad(self, words, name, **args):
        before = self.files()
        text, failed = self.call(name, **args)
        self.assertTrue(failed, text)
        self.assertRegex(text, words)
        self.assertEqual(self.files(), before)

    def locked(self, name, **args):
        self.bad("^" + werkbank.LOCKED, name, **args)

    def files(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def text(self, rel):
        return (self.root / rel).read_text(encoding="utf-8")


class ReadTests(Base):
    def test_a_page(self):
        self.assertEqual(self.good("lesen", seite="wiki/start.md"), FILES["Haus/wiki/start.md"])
        for other in ("/wiki/start.md", "./wiki//start.md", "Haus/wiki/start.md", " wiki/start.md "):
            self.assertEqual(self.good("lesen", seite=other), FILES["Haus/wiki/start.md"], other)

    def test_nothing_from_outside(self):
        for path in ("../Garten/wiki/beet.md", "../AGENTS.md", "wiki/../../AGENTS.md", "~/.ssh/id_rsa", "/etc/passwd", str(self.root / "AGENTS.md"),
                     "wiki/start.md/../../../AGENTS.md", "..", "wiki\\..\\..\\AGENTS.md", "wiki/start.md\0", "Garten/wiki/beet.md"):
            text, failed = self.call("lesen", seite=path)
            self.assertTrue(failed, path)
            self.assertNotIn("# Oben", text)
            self.assertNotIn("Beet", text)

    def test_hidden_things_are_hidden(self):
        for path in ("Privat/tagebuch.md", "privat/TAGEBUCH.md", "wiki/Privat/x.md", "wiki/notiz.geheim.md", "wiki/Notiz.GEHEIM.md", ".git/config",
                     "wiki/.versteckt.md", "wiki/../.git/config"):
            text, failed = self.call("lesen", seite=path)
            self.assertTrue(failed, path)
            self.assertNotRegex(text, "(?i)streng|^geheim")
        self.locked("lesen", seite="Privat/tagebuch.md")
        self.locked("auflisten", ordner="Privat")
        self.locked("suchen", text="x", ordner="wiki/Privat")
        self.assertNotRegex(self.good("auflisten") + self.good("auflisten", muster="*") + self.good("auflisten", ordner="wiki"), "Privat|geheim|versteckt|git")
        self.assertEqual(self.good("suchen", text="geheim"), "Nichts gefunden.")

    def test_what_was_handed_in_is_open(self):
        """Die Ausnahme gilt für genau diese Datei, nicht für alles, was dieselbe Regel sperrt."""
        self.bench = self.open(hidden=("raw/", "Privat/"), needs=("Haus/raw/beleg.md",))
        self.assertIn("Ofenbauer", self.good("lesen", seite="raw/beleg.md"))
        for path in ("raw/bild.png", "raw/daten.bin", "Privat/tagebuch.md"):
            self.locked("lesen", seite=path)
        self.locked("auflisten", ordner="raw")
        self.assertNotIn("raw", self.good("auflisten"))
        self.locked("schreiben", seite="raw/beleg.md", inhalt="x")

    def test_a_folder_without_slash_is_closed_too(self):
        for rule in ("Privat", "Haus/Privat", "**/privat/**"):
            self.bench = self.open(hidden=(rule,))
            self.locked("lesen", seite="Privat/tagebuch.md")

    def test_a_broken_file_does_not_end_the_run(self):
        whole = io.BytesIO()
        with zipfile.ZipFile(whole, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("word/document.xml", "<w>" + "".join(f"<p>{n * 7919}</p>" for n in range(500)) + "</w>")
        data = bytearray(whole.getvalue())
        data[300:812] = bytes(512)
        (self.root / "Haus/raw/kaputt.docx").write_bytes(data)
        self.bad("ließ sich nicht lesen", "lesen", seite="raw/kaputt.docx")
        self.bad("Versuch es anders", "suchen", text="(" * 5000 + ")" * 5000, regex=True)
        self.good("lesen", seite="wiki/start.md")

    def test_links_are_not_followed(self):
        os.symlink(self.root / "Garten", self.root / "Haus/wiki/garten")
        os.symlink("/etc/passwd", self.root / "Haus/wiki/pw.md")
        os.symlink(self.root / "Haus/Privat/tagebuch.md", self.root / "Haus/wiki/buch.md")
        for path in ("wiki/garten/wiki/beet.md", "wiki/pw.md", "wiki/buch.md"):
            self.locked("lesen", seite=path)
        self.locked("schreiben", seite="wiki/garten/neu.md", inhalt="x")
        self.locked("schreiben", seite="wiki/pw.md", inhalt="x")
        self.assertNotRegex(self.good("auflisten", muster="*"), "garten|pw|buch")
        self.assertEqual(self.good("suchen", text="root:"), "Nichts gefunden.")
        os.mkfifo(self.root / "Haus/wiki/rohr.md")      # hängt sonst für immer
        self.locked("lesen", seite="wiki/rohr.md")
        self.locked("schreiben", seite="wiki/rohr.md", inhalt="x")

    def test_long_pages_come_in_pieces(self):
        lines = [f"Zeile {n} " + "x" * 100 for n in range(1, 1001)]
        (self.root / "Haus/wiki/lang.md").write_text("\n".join(lines), encoding="utf-8")
        got, start = [], 1
        while True:
            text = self.good("lesen", seite="wiki/lang.md", ab=start)
            self.assertLess(len(text), werkbank.OUT_MAX + 200)
            if "\n(Zeile " not in text:
                got += text.split("\n")
                break
            body, _, note = text.rpartition("\n(Zeile ")
            got += body.split("\n")
            start = int(note.split("ab=")[1].split(".")[0])
        self.assertEqual(got, lines)
        self.bad("hat 1000 Zeilen", "lesen", seite="wiki/lang.md", ab=1001)
        self.bad("hat 1000 Zeilen", "lesen", seite="wiki/lang.md", ab=0)

    def test_one_very_long_line(self):
        """Mitschnitte und Diktate sind oft eine einzige Zeile. Auch die muss sich ganz lesen lassen."""
        words = " ".join(f"Wort{n}" for n in range(8000)) + " Schlusssatz"
        for path, level in (("Haus/raw/mitschnitt.txt", "bearbeiten"), ("Haus/wiki/lang.md", "lesen")):
            self.bench = self.open(level)
            (self.root / path).write_text(f"Anfang\n{words}\nEnde\n", encoding="utf-8")
            got, start = "", 1
            while start:
                body, more, note = self.good("lesen", seite=path.removeprefix("Haus/"), ab=start).partition("\n(Zeile ")
                got += body
                start = int(note.split("ab=")[1].split(".")[0]) if more else 0
            self.assertEqual(got.replace("\n", ""), f"Anfang{words}Ende", path)
            for wanted in ("Wort4711 ", "Schlusssatz"):
                place, _, text = self.good("suchen", text=wanted, ordner=path.split("/")[1]).partition(": ")
                self.assertIn(wanted, text)
                self.assertLess(len(text), 350)
                self.assertIn(wanted, self.good("lesen", seite=place.rpartition(":")[0], ab=int(place.rpartition(":")[2])).split("\n")[0])
        (self.root / "Haus/raw/dicht.txt").write_text("y" * 50_000, encoding="utf-8")        # ohne jedes Leerzeichen
        self.assertEqual(len(self.good("lesen", seite="raw/dicht.txt").partition("\n(Zeile")[0].replace("\n", "")), 5 * werkbank.LINE_MAX)

    def test_other_kinds(self):
        self.assertEqual(self.bench.call("lesen", {"seite": "raw/bild.png"})[0][0]["mimeType"], "image/png")
        self.bad("keine Textdatei", "lesen", seite="raw/daten.bin")
        self.bad("gibt es nicht", "lesen", seite="wiki/fehlt.md")
        self.bad("ein Ordner", "lesen", seite="wiki")
        self.bad("kein Ordner", "auflisten", ordner="wiki/start.md")
        (self.root / "Haus/wiki/leer.md").write_text("", encoding="utf-8")
        self.assertIn("ist leer", self.good("lesen", seite="wiki/leer.md"))

    def test_pdfs_that_were_read_before(self):
        pdf = self.root / "Haus/raw/rechnung.pdf"
        pdf.write_bytes(b"%PDF-1")
        self.home.mkdir()
        config.add_vault(self.home, self.root, "Ablage")
        stats = {"Haus/raw/rechnung.pdf": pdf.stat()}
        pdftext.update(self.home, "ablage", self.root, stats, lambda path, *more: ["Dachziegel, 300 Stück", "Summe 900"])
        self.assertEqual(self.good("lesen", seite="raw/rechnung.pdf"), "(Seite 1)\nDachziegel, 300 Stück\n\n(Seite 2)\nSumme 900")
        self.assertEqual(self.good("suchen", text="DACHZIEGEL"), "raw/rechnung.pdf (Seite 1): Dachziegel, 300 Stück")
        self.bench = self.open(hidden=("/Haus/raw/",))
        self.assertEqual(self.good("suchen", text="Dachziegel"), "Nichts gefunden.")
        self.locked("lesen", seite="raw/rechnung.pdf")

    def test_listing(self):
        self.assertEqual(self.good("auflisten").split("\n"), ["raw/ (3 Dateien)", "wiki/ (3 Dateien)", "AGENTS.md"])
        self.assertEqual(self.good("auflisten", ordner="wiki").split("\n"), ["wiki/technik/ (1 Datei)", "wiki/liste.csv", "wiki/start.md"])
        self.assertEqual(self.good("auflisten", muster="**/*OFEN*"), "wiki/technik/ofen.md")
        self.assertEqual(self.good("auflisten", muster="gibtsnicht*"), "Nichts gefunden.")

    def test_searching(self):
        self.assertEqual(self.good("suchen", text="ofen").split("\n"),
                         ["raw/beleg.md:1: Rechnung vom Ofenbauer", "wiki/technik/ofen.md:1: # Ofen", "wiki/technik/ofen.md:3: Der Ofen ist alt."])
        self.assertEqual(self.good("suchen", text=r"ist (alt|neu)\.$", ordner="wiki", regex=True), "wiki/technik/ofen.md:3: Der Ofen ist alt.")
        self.bad("regulären Ausdruck", "suchen", text="(", regex=True)
        self.bad("Wonach", "suchen", text=" ")

    def test_a_clumsy_pattern_does_not_run_forever(self):
        (self.root / "Haus/wiki/a.md").write_text("a" * 40 + "!\n", encoding="utf-8")
        before, werkbank.SEARCH_SECONDS = werkbank.SEARCH_SECONDS, 0.2
        self.addCleanup(setattr, werkbank, "SEARCH_SECONDS", before)
        self.bad("dauert zu lange", "suchen", text="(a+)+$", regex=True)
        self.good("lesen", seite="wiki/start.md")

    def test_umlauts_from_the_mac(self):
        name = unicodedata.normalize("NFD", "Küche.md")
        (self.root / "Haus/wiki" / name).write_text("# Küche\n", encoding="utf-8")
        self.assertEqual(self.good("lesen", seite="wiki/Küche.md"), "# Küche\n")
        self.good("aendern", seite="wiki/Küche.md", alt="# Küche", neu="# Neue Küche")
        self.assertEqual([p.name for p in (self.root / "Haus/wiki").glob("K*")], [name])
        self.bench = self.open(hidden=("Entwürfe/",))
        make_vault(self.root, {"Haus/wiki/" + unicodedata.normalize("NFD", "Entwürfe") + "/x.md": "Streng geheim\n"})
        self.locked("lesen", seite="wiki/Entwürfe/x.md")
        self.locked("schreiben", seite="wiki/Entwürfe/neu.md", inhalt="x")
        make_vault(self.root, {unicodedata.normalize("NFD", "Küche/wiki/öfen.md"): "# Öfen\n"})
        self.bench = self.open(brain="Küche", hidden=("/küche/raw/",))
        self.good("lesen", seite="wiki/öfen.md")
        self.good("schreiben", seite="wiki/öfen.md", inhalt="# Neu\n")
        self.assertEqual([p.name for p in self.root.glob("K*")], [unicodedata.normalize("NFD", "Küche")])

    def test_a_folder_without_access_is_skipped(self):
        def denied(real):
            def call(path, *args, **kw):
                if str(path).endswith("beleg.md"):
                    raise PermissionError(13, "Permission denied", str(path))
                return real(path, *args, **kw)
            return call
        with mock.patch.object(os, "lstat", denied(os.lstat)), mock.patch.object(os, "stat", denied(os.stat)):
            self.assertIn("Start", self.good("suchen", text="Start"))
            self.assertNotIn("beleg", self.good("auflisten", muster="*"))


class WriteTests(Base):
    def test_change_a_place(self):
        self.bad("Lies .* zuerst", "aendern", seite="wiki/start.md", alt="Alt.", neu="Neu.")
        self.good("lesen", seite="wiki/start.md")
        self.assertEqual(self.good("aendern", seite="wiki/start.md", alt="Alt.", neu="Neu."), "Geändert: wiki/start.md")
        self.assertEqual(self.text("Haus/wiki/start.md"), "# Start\n\nNeu.\n\nAlt und neu.\n")
        self.bad("nicht genau so", "aendern", seite="wiki/start.md", alt="alt.", neu="x")
        self.bad("nicht genau so", "aendern", seite="wiki/start.md", alt="", neu="x")
        self.bad("gleich", "aendern", seite="wiki/start.md", alt="Neu.", neu="Neu.")
        self.bad("2-mal", "aendern", seite="wiki/start.md", alt="\n\n", neu="\n")
        self.assertIn("2 Stellen", self.good("aendern", seite="wiki/start.md", alt="\n\n", neu="\n", alle=True))

    def test_new_and_whole_pages(self):
        self.assertEqual(self.good("schreiben", seite="wiki/technik/neu/boiler.md", inhalt="# Boiler\n"), "Angelegt: wiki/technik/neu/boiler.md")
        self.assertEqual(self.good("schreiben", seite="wiki/technik/neu/boiler.md", inhalt="# Boiler 2\n"), "Ersetzt: wiki/technik/neu/boiler.md")
        self.bad("Lies .* zuerst", "schreiben", seite="wiki/start.md", inhalt="x")
        self.good("lesen", seite="wiki/start.md")
        self.good("schreiben", seite="wiki/start.md", inhalt="# Start\n")
        self.bad("leere Seite", "schreiben", seite="wiki/start.md", inhalt=" \n")

    def test_only_pages_in_the_wiki(self):
        for path in ("raw/neu.md", "raw/beleg.md", "AGENTS.md", "CLAUDE.md", "CLAUDE.local.md", "neu.md", "wiki.md", "wiki", "wiki/", "wikis/x.md",
                     "wiki/liste.csv", "wiki/skript.sh", "wiki/ohne", "wiki/.md", "wiki/.obsidian/x.md", "wiki/../raw/x.md", "../Garten/wiki/beet.md",
                     "wiki/technik/../../../Garten/wiki/neu.md", "Haus/raw/x.md", "RAW/x.md", "wiki/Privat/neu.md", "wiki/privat/neu.md",
                     "wiki/neu.geheim.md", "wiki/NEU.Geheim.md"):
            self.call("lesen", seite=path)
            self.locked("schreiben", seite=path, inhalt="falsch")
            self.locked("aendern", seite=path, alt="a", neu="falsch")

    def test_a_page_read_by_half_cannot_be_replaced(self):
        long = "\n".join(f"Zeile {n} " + "x" * 100 for n in range(1000))
        (self.root / "Haus/wiki/lang.md").write_text(long, encoding="utf-8")
        self.good("lesen", seite="wiki/lang.md")
        self.bad("kennst du erst", "schreiben", seite="wiki/lang.md", inhalt="kurz")
        self.good("lesen", seite="wiki/lang.md", ab=900)
        self.bad("kennst du erst", "schreiben", seite="wiki/lang.md", inhalt="kurz")
        self.good("aendern", seite="wiki/lang.md", alt="Zeile 5 ", neu="Zeile fünf ")
        self.bad("kennst du erst", "schreiben", seite="wiki/lang.md", inhalt="kurz")

    def test_a_long_paragraph_does_not_get_lost(self):
        """Ein Absatz ist in Markdown eine Zeile. Wer sie nur gekürzt gesehen hat, würde beim Ersetzen den Rest wegwerfen."""
        paragraph = "Satz mit Inhalt. " * 600
        (self.root / "Haus/wiki/absatz.md").write_text(f"# A\n\n{paragraph}\n\nEnde\n", encoding="utf-8")
        self.assertIn(paragraph, self.good("lesen", seite="wiki/absatz.md"))
        self.good("schreiben", seite="wiki/absatz.md", inhalt=f"# B\n\n{paragraph}\n")
        (self.root / "Haus/wiki/riesig.md").write_text("# A\n" + "z" * (werkbank.OUT_MAX + 1) + "\nEnde\n", encoding="utf-8")
        self.good("lesen", seite="wiki/riesig.md")
        self.assertIn("ist zu lang", self.good("lesen", seite="wiki/riesig.md", ab=2))
        self.good("lesen", seite="wiki/riesig.md", ab=3)
        self.bad("kennst du erst 1 von 4 Zeilen", "schreiben", seite="wiki/riesig.md", inhalt="kurz")
        self.good("aendern", seite="wiki/riesig.md", alt="Ende", neu="Schluss")

    def test_folders_have_one_spelling(self):
        """Auf dem Mac ist „Quellen“ derselbe Ordner wie „quellen“, auf der NAS entstünde ein zweiter."""
        make_vault(self.root, {"Haus/wiki/Quellen/a.md": "# A\n"})
        self.assertEqual(self.good("schreiben", seite="Wiki/quellen/neu.md", inhalt="x"), "Angelegt: wiki/Quellen/neu.md")
        self.bad("Lies .* zuerst", "schreiben", seite="wiki/quellen/A.md", inhalt="x")
        self.assertEqual(sorted(p.name for p in (self.root / "Haus").glob("[Ww]iki")), ["wiki"])
        self.assertEqual(sorted(p.name for p in (self.root / "Haus/wiki").glob("[Qq]*")), ["Quellen"])

    def test_no_rules_in_the_wiki(self):
        """Eine CLAUDE.md in wiki/ läse Claude Code beim nächsten Mal als Anweisung. Eine Seite über Claude darf es geben."""
        make_vault(self.root, {"Haus/wiki/werkzeuge/claude.md": "# Claude\n", "Haus/wiki/alt/CLAUDE.md": "# Alt\n"})
        for path in ("wiki/CLAUDE.md", "wiki/technik/AGENTS.md", "wiki/technik/Agents.md", "wiki/claude.local.md", "wiki/alt/CLAUDE.md"):
            self.call("lesen", seite=path)
            self.locked("schreiben", seite=path, inhalt="x")
        self.good("lesen", seite="wiki/werkzeuge/claude.md")
        self.good("aendern", seite="wiki/werkzeuge/claude.md", alt="# Claude", neu="# Claude Code")

    def test_someone_else_was_there(self):
        self.good("lesen", seite="wiki/start.md")
        (self.root / "Haus/wiki/start.md").write_text("# Von Hand, Alt.\n", encoding="utf-8")
        self.bad("jemand anders", "aendern", seite="wiki/start.md", alt="Alt.", neu="Neu.")
        self.bad("jemand anders", "schreiben", seite="wiki/start.md", inhalt="x")
        self.good("lesen", seite="wiki/start.md")
        self.good("aendern", seite="wiki/start.md", alt="Alt.", neu="Neu.")

    def test_line_ends_and_bom_stay(self):
        file = self.root / "Haus/wiki/win.md"
        file.write_bytes(b"\xef\xbb\xbf# A\r\n\r\nAlt.\r\n")
        self.assertEqual(self.good("lesen", seite="wiki/win.md"), "# A\n\nAlt.\n")
        self.good("aendern", seite="wiki/win.md", alt="# A\n\nAlt.", neu="# A\n\nNeu.")
        self.assertEqual(file.read_bytes(), b"\xef\xbb\xbf# A\r\n\r\nNeu.\r\n")
        file.write_bytes(b"\xff\xfe kein UTF-8")
        self.good("lesen", seite="wiki/win.md")
        self.bad("nicht sicher ändern", "aendern", seite="wiki/win.md", alt="kein", neu="ein")
        self.bad("nicht sicher ändern", "schreiben", seite="wiki/win.md", inhalt="# Neu\n")

    def test_reading_only(self):
        self.bench = self.open("lesen")
        self.assertEqual([t["name"] for t in self.bench.tools], ["lesen", "auflisten", "suchen"])
        self.good("lesen", seite="wiki/start.md")
        self.bad("gibt es hier nicht", "schreiben", seite="wiki/neu.md", inhalt="x")
        self.bad("gibt es hier nicht", "aendern", seite="wiki/start.md", alt="Alt.", neu="x")

    def test_after_the_end_nothing_is_written(self):
        place = self.base / "auftrag"
        place.mkdir()
        self.bench = self.open(stop=place / werkbank.STOP)
        self.good("schreiben", seite="wiki/eins.md", inhalt="x")
        (place / werkbank.STOP).touch()
        self.locked("schreiben", seite="wiki/zwei.md", inhalt="x")
        (place / werkbank.STOP).unlink()
        place.rmdir()
        self.locked("schreiben", seite="wiki/drei.md", inhalt="x")

    def test_the_whole_folder_as_a_brain(self):
        make_vault(self.root, {"wiki/start.md": "# S\n"})
        self.bench = self.open(brain="")
        self.good("schreiben", seite="wiki/neu.md", inhalt="x")
        self.locked("schreiben", seite="Haus/wiki/neu.md", inhalt="x")
        self.locked("lesen", seite="Haus/Privat/tagebuch.md")
        self.assertIn("Beet", self.good("lesen", seite="Garten/wiki/beet.md"))

    def test_a_brain_with_the_name_of_its_folder(self):
        """Haus/Haus gibt es wirklich: Dann ist der Pfad so gemeint, wie er dasteht."""
        make_vault(self.root, {"Haus/Haus/x.md": "innen\n", "Haus/x.md": "außen\n"})
        self.assertEqual(self.good("lesen", seite="Haus/x.md"), "innen\n")


class LimitTests(Base):
    def test_steps(self):
        self.bench = self.open(calls=2)
        self.good("lesen", seite="wiki/start.md")
        self.good("auflisten")
        self.bad("Obergrenze.*Trag ein", "auflisten")
        self.good("schreiben", seite="wiki/a.md", inhalt="x")
        self.bad("Obergrenze", "schreiben", seite="wiki/b.md", inhalt="x")

    def test_size(self):
        self.bad("zu groß", "schreiben", seite="wiki/a.md", inhalt="ä" * werkbank.PAGE_MAX)
        self.bad("ungültiges Zeichen", "schreiben", seite="wiki/a.md", inhalt="a\0b")

    def test_strange_input(self):
        for args, words in (({}, "fehlt"), ({"seite": 3}, "Typ"), ({"seite": ["a"]}, "Typ"), ({"seite": "a", "weg": 1}, "Erlaubt"),
                            ({"seite": "wiki/start.md", "ab": True}, "Typ"), ({"seite": "wiki/start.md", "ab": "2"}, "Typ")):
            self.bad(words, "lesen", **args)
        self.assertTrue(self.bench.call("lesen", "text")[1])
        for name in ("__init__", "_put", "where", None, 7, "lesen "):
            self.assertTrue(self.bench.call(name, {})[1], name)


class TalkTests(Base):
    def talk(self, *lines):
        out = io.BytesIO()
        werkbank.serve(self.bench, [x if isinstance(x, bytes) else json.dumps(x).encode() for x in lines], out)
        return [json.loads(line) for line in out.getvalue().splitlines()]

    def test_the_protocol(self):
        ask = lambda n, method, **params: {"jsonrpc": "2.0", "id": n, "method": method, "params": params}
        got = self.talk(b"kein json", b"[]", {"jsonrpc": "2.0", "method": "notifications/initialized"}, ask(1, "initialize", protocolVersion="2025-06-18"),
                        ask(2, "ping"), ask("drei", "tools/list"), ask(4, "tools/call", name="lesen", arguments={"seite": "wiki/start.md"}),
                        ask(5, "tools/call", name="lesen", arguments={"seite": "../x"}), ask(6, "resources/list"), ask(7, "tools/call", arguments="x"))
        self.assertEqual([g["id"] for g in got], [1, 2, "drei", 4, 5, 6, 7])
        self.assertEqual((got[0]["result"]["protocolVersion"], got[0]["result"]["capabilities"]), ("2025-06-18", {"tools": {}}))
        self.assertEqual([t["name"] for t in got[2]["result"]["tools"]], ["lesen", "auflisten", "suchen", "aendern", "schreiben"])
        self.assertEqual((got[3]["result"]["isError"], got[4]["result"]["isError"], got[5]["error"]["code"], got[6]["result"]["isError"]),
                         (False, True, -32601, True))

    def test_as_its_own_program(self):
        """So, wie Codex sie startet: mit fast leerer Umgebung. Auf SIGTERM hört sie nicht mitten im Schreiben auf."""
        place = codex._workplace(self.home)
        job = {"root": str(self.root), "brain": "Haus", "level": "bearbeiten", "hidden": [], "needs": [], "calls": 9, "home": str(self.home),
               "vault": "ablage", "umgebung": {"THEBRAIN_ORT": "nas"}}
        file = codex._write_json(place / "auftrag.json", job)
        proc = subprocess.Popen([sys.executable, "-I", "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); from thebrain.werkbank import main; main(sys.argv[2])",
                                 str(Path(werkbank.__file__).resolve().parent.parent), file], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env={})
        ask = lambda n, **args: json.dumps({"id": n, "method": "tools/call", "params": {"name": "schreiben", "arguments": args}}).encode() + b"\n"
        proc.stdin.write(ask(1, seite="wiki/eins.md", inhalt="x"))
        proc.stdin.flush()
        self.assertFalse(json.loads(proc.stdout.readline())["result"]["isError"])
        self.assertFalse(codex._quiet(place))
        proc.terminate()
        proc.stdin.write(ask(2, seite="wiki/zwei.md", inhalt="x"))
        proc.stdin.flush()
        self.assertFalse(json.loads(proc.stdout.readline())["result"]["isError"])
        proc.stdin.close()
        self.assertEqual(proc.wait(20), 0)
        proc.stdout.close()
        self.assertTrue(codex._quiet(place))
        self.assertTrue((self.root / "Haus/wiki/zwei.md").is_file())
        codex._clear(place)


if __name__ == "__main__":
    unittest.main()
