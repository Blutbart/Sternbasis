"""Hilfsprogramm der NAS: Text aus PDFs und Bildern, Papierkorb. Ohne poppler und tesseract stehen Ersatzprogramme bereit."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import make_vault
from tests.test_oberflaeche import WindowBase
from tests.test_ort import on_nas
from thebrain import hilfsprogramm, ort, pdftext, trash, vaultwrite

HELPER = str(Path(hilfsprogramm.__file__))
# Ein „PDF“ ist hier eine Textdatei: Seiten durch \f getrennt, „Bild: …“ sieht nur die Texterkennung.
FAKE = r'''import os, sys
tool, args = os.path.basename(sys.argv[1]), sys.argv[2:]
with open(os.path.join(os.path.dirname(sys.argv[0]), "rufe.txt"), "a") as f:
    f.write(" ".join([tool, *args]) + "\n")
if "CLAUDE_CODE_OAUTH_TOKEN" in os.environ:
    sys.exit("Der Schlüssel gehört hier nicht her")
source = {"pdfinfo": -1, "pdftotext": -2, "pdftoppm": -2, "tesseract": 0}[tool]
data = open(args[source], encoding="utf-8").read()
if data.startswith("GEHEIM"):
    sys.exit("Incorrect password")
if data.startswith("KAPUTT"):
    sys.exit("Syntax Error")
pages = data.split("\f")
if tool == "pdfinfo":
    print("Pages:          %d" % (3000 if data.startswith("DICK") else len(pages)))
    for n, p in enumerate(pages, 1):
        print("Page %4d size:  %s pts (A4)" % (n, "14400 x 7200" if "Plakat" in p else "595.2 x 841.8"))
elif tool == "pdftotext":
    if "NICHT KOPIEREN" in data:
        sys.exit(3)
    print("\f".join("" if p.startswith("Bild: ") else p for p in pages), end="\f")
elif tool == "pdftoppm":
    open(args[-1] + ".pgm", "w", encoding="utf-8").write(pages[int(args[args.index("-f") + 1]) - 1])
else:
    print(data.removeprefix("Bild: "), end="\f")
'''


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def env(self, **more):
        patch = mock.patch.dict("os.environ", more)
        patch.start()
        self.addCleanup(patch.stop)

    def file(self, name, data):
        p = self.base / name
        p.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        return str(p)


class ReadingTests(Base):
    def setUp(self):
        super().setUp()
        tools = self.base / "programme"
        tools.mkdir()
        fake = self.base / "ersatz.py"
        fake.write_text(FAKE, encoding="utf-8")
        for name in ("pdfinfo", "pdftotext", "pdftoppm", "tesseract"):      # über sh: In der Mac-App hat der Weg zu Python Leerzeichen
            (tools / name).write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$0" "$@"\n', encoding="utf-8")
            (tools / name).chmod(0o755)
        self.calls = self.base / "rufe.txt"
        self.env(PATH=f"{tools}{os.pathsep}{os.environ['PATH']}", CLAUDE_CODE_OAUTH_TOKEN="erfunden")

    def read(self, data, mode="pdf"):
        return pdftext.run_helper([HELPER], self.file("a.pdf", data), mode)

    def test_text_of_every_page(self):
        self.assertEqual(self.read("Größe\f\fDrei"), ["Größe", "", "Drei"])
        self.assertNotIn("tesseract", self.calls.read_text())

    def test_only_empty_pages_are_recognized(self):
        got = self.read("Eine Seite mit genug eigenem Text\fBild: Rechnung vom Dach\fBild: ", "ocr")
        self.assertEqual(got, {"pages": ["Eine Seite mit genug eigenem Text", "Rechnung vom Dach", ""], "ocr": [2, 3]})
        self.assertEqual(self.calls.read_text().count("tesseract"), 2)
        self.assertIn("-l deu+eng", self.calls.read_text())

    def test_not_more_pages_than_allowed(self):
        path = self.file("viele.pdf", "\f".join(["Bild: x"] * 9))
        got = hilfsprogramm.pdf_text(path, ocr=True, ocr_max=4)
        self.assertEqual((got["ocr"], got["pages"][3:5]), ([1, 2, 3, 4], ["x", ""]))

    def test_a_poster_does_not_fill_the_memory(self):
        self.read("Bild: normal\fBild: Plakat", "ocr")
        resolutions = [line.split("-r ")[1].split()[0] for line in self.calls.read_text().splitlines() if "pdftoppm" in line]
        self.assertEqual(sorted(resolutions), ["20", "300"])

    def test_readable_but_not_to_be_copied(self):
        text = "NICHT KOPIEREN, aber lesbar für alle"
        self.assertEqual(self.read(text), [""])
        self.assertEqual(self.read(text, "ocr")["pages"], [text])

    def test_errors_say_what_is_wrong(self):
        for data, words in (("GEHEIM", "verschlüsselt"), ("KAPUTT", "nicht lesbar"), ("DICK", "zu viele Seiten")):
            with self.assertRaisesRegex(pdftext.PdfError, words):
                self.read(data)
        with self.assertRaisesRegex(pdftext.PdfError, "Texterkennung fehlgeschlagen"):
            self.read("KAPUTT", "image")

    def test_program_missing_or_too_slow(self):
        path = self.file("a.pdf", "x")
        with mock.patch.dict("os.environ", {"PATH": "/gibt/es/nicht"}), self.assertRaisesRegex(hilfsprogramm.Problem, "pdfinfo fehlt"):
            hilfsprogramm.pdf_text(path)
        with mock.patch.object(hilfsprogramm.subprocess, "run", side_effect=subprocess.TimeoutExpired("x", 1)):
            with self.assertRaisesRegex(hilfsprogramm.Problem, "Zeitlimit"):
                hilfsprogramm.image_text(path)

    def test_image(self):
        self.assertEqual(self.read("Bild: Kassenbon", "image"), "Kassenbon")

    def test_scans_get_more_time_on_the_nas(self):
        for env, seconds in (("", pdftext.OCR_TIMEOUT), ("nas", pdftext.OCR_TIMEOUT_NAS)):
            with mock.patch.dict("os.environ", {"THEBRAIN_ORT": env}), \
                    mock.patch.object(pdftext.subprocess, "run", side_effect=OSError(2, "weg")) as run:
                with self.assertRaises(pdftext.PdfError):
                    pdftext.run_helper(["/x"], "/a.pdf", "ocr")
            self.assertEqual(run.call_args.kwargs["timeout"], seconds)


@unittest.skipUnless(all(map(shutil.which, ("pdfinfo", "pdftotext"))), "ohne poppler")
class RealReadingTests(Base):
    def test_a_real_pdf(self):
        text = b"BT /F1 12 Tf 72 700 Td (Heizung gewartet) Tj ET"
        parts = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                 b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
                 b"<</Length %d>>stream\n%s\nendstream" % (len(text), text), b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
        data = b"%PDF-1.4\n" + b"".join(b"%d 0 obj%s endobj\n" % (n, p) for n, p in enumerate(parts, 1)) + b"trailer<</Root 1 0 R>>"
        self.assertEqual(pdftext.run_helper([HELPER], self.file("echt.pdf", data)), ["Heizung gewartet"])


class TrashTests(Base):
    def setUp(self):
        super().setUp()
        self.bin = self.base / "korb"
        self.bin.mkdir()
        self.env(THEBRAIN_PAPIERKORB=str(self.bin))
        self.run_it = trash.helper_runner({"THEBRAIN_TRASH_HELPER": HELPER})

    def test_same_names_stay_apart(self):
        for n, folder in enumerate(("Haus", "Garten"), 1):
            root = make_vault(self.base / folder, {"index.md": f"# {folder}\n"})
            os.utime(root / "index.md", ns=(n * 10**18, n * 10**18 + 123_000_000))
            self.assertEqual(self.run_it(str(root / "index.md")), (True, ""))
            self.assertFalse((root / "index.md").exists())
        self.assertEqual((self.bin / "index.md").read_text(), "# Haus\n")
        self.assertEqual((self.bin / "index 2.md").read_text(), "# Garten\n")
        self.assertEqual((self.bin / "index 2.md").stat().st_mtime_ns, 2 * 10**18 + 123_000_000)
        notes = (self.bin / hilfsprogramm.FROM).read_text(encoding="utf-8").splitlines()
        self.assertRegex(notes[1], r"^\d\d\.\d\d\.\d{4} \d\d:\d\d  index 2\.md  aus  /.*/Garten/index\.md$")

    def test_refuses_folders_links_and_missing_files(self):
        target = self.file("ziel.md", "bleibt")
        os.symlink(target, self.base / "link.md")
        for path in (self.base / "link.md", self.base, self.base / "fehlt.md"):
            ok, why = self.run_it(str(path))
            self.assertFalse(ok)
            self.assertTrue(why)
        self.assertEqual((list(self.bin.iterdir()), Path(target).read_text()), ([], "bleibt"))

    def test_without_a_trash_folder_nothing_is_deleted(self):
        path = self.file("a.md", "bleibt")
        for folder in ("", "relativ", str(self.base / "fehlt")):
            self.env(THEBRAIN_PAPIERKORB=folder)
            self.assertEqual(self.run_it(path), (False, "Auf der NAS ist kein Papierkorb eingerichtet."))
        self.assertTrue(os.path.exists(path))

    def test_file_stays_when_the_copy_is_not_right(self):
        path = self.file("a.md", "bleibt")
        for name, change in (("_checksum", {"side_effect": ["a", "b"]}), ("shutil.copyfileobj", {"side_effect": OSError(28, "voll")})):
            with mock.patch(f"thebrain.hilfsprogramm.{name}", **change), self.assertRaises((hilfsprogramm.Problem, OSError)):
                hilfsprogramm.to_trash(path, str(self.bin))
            self.assertEqual((Path(path).read_text(), list(self.bin.iterdir())), ("bleibt", []))

    def test_file_stays_when_someone_writes_meanwhile(self):
        path, copy = self.file("a.md", "alt"), shutil.copyfileobj

        def slow(source, out, size):
            copy(source, out, size)
            Path(path).write_text("neu und länger")
        with mock.patch("thebrain.hilfsprogramm.shutil.copyfileobj", slow), self.assertRaisesRegex(hilfsprogramm.Problem, "geändert"):
            hilfsprogramm.to_trash(path, str(self.bin))
        self.assertEqual((Path(path).read_text(), list(self.bin.iterdir())), ("neu und länger", []))

    def test_through_the_core(self):
        root = make_vault(self.base / "T", {"weg.md": "# Weg\n"})
        vaultwrite.move_to_trash(root, "weg.md", vaultwrite.fingerprint(root / "weg.md"), self.run_it)
        self.assertEqual(((root / "weg.md").exists(), (self.bin / "weg.md").read_text()), (False, "# Weg\n"))

    def test_size_for_the_settings(self):
        self.file("a.md", "12345")
        self.run_it(str(self.base / "a.md"))
        self.assertEqual(ort.trash(), {"ort": str(self.bin), "dateien": 1, "groesse": 5})
        self.env(THEBRAIN_PAPIERKORB_NAS="/volume2/Papierkorb")
        self.assertEqual(ort.trash()["ort"], "/volume2/Papierkorb")
        self.env(THEBRAIN_PAPIERKORB="")
        self.assertIsNone(ort.trash())
        self.assertEqual(ort.TRASH_NOTES, hilfsprogramm.FROM)

    def test_messages_fit_the_place(self):
        self.assertIn("Mac-App", vaultwrite.no_trash())
        on_nas(self)
        self.assertEqual(vaultwrite.no_trash(), "Auf der NAS ist kein Papierkorb eingerichtet.")


class CommandTests(Base):
    def test_speaks_json_even_when_called_wrongly(self):
        for args in ([], ["--pdf-text"], ["--quatsch", "x"], ["--trash"]):
            r = subprocess.run([HELPER, *args], capture_output=True, text=True, timeout=30)
            self.assertEqual((r.returncode, json.loads(r.stdout)["error"]), (1, "Datei fehlt"), args)

    def test_runs_without_the_rest_of_the_app(self):
        copy = shutil.copy(HELPER, self.base / "allein.py")
        self.assertEqual(json.loads(subprocess.run([copy], capture_output=True, timeout=30).stdout), {"error": "Datei fehlt"})


class TrashInSettingsTests(WindowBase):
    def test_settings_show_where_the_trash_is(self):
        code = "await goTo('#/einstellungen/sicherungen'); return text('#tafel');"
        self.assertNotIn("Papierkorb", self.window(code))
        bin = self.home / "korb"
        bin.mkdir()
        (bin / "a.md").write_text("12345")
        on_nas(self, THEBRAIN_PAPIERKORB=str(bin), THEBRAIN_PAPIERKORB_NAS="/volume2/Papierkorb")
        self.assertIn("1 Datei, 5 Byte. Er liegt auf der NAS im Ordner /volume2/Papierkorb. Er leert sich nie", self.window(code))


if __name__ == "__main__":
    unittest.main()
