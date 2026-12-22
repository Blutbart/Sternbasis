import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from tests.helpers import Drive, make_vault
from tests.test_store import fts5_available
from thebrain import pdftext
from thebrain.laufwerk import DriveGone

# Ersatz für die Hülle: liest „Seiten“ aus einer Textdatei (Seiten durch \f getrennt)
FAKE = r'''
import json, sys
p = sys.argv[2]
data = open(p, "rb").read()
if data.startswith(b"KAPUTT"):
    print(json.dumps({"error": "PDF nicht lesbar"})); sys.exit(1)
print(json.dumps({"pages": data.decode("utf-8").split("\f")}))
'''


@unittest.skipUnless(fts5_available(), "SQLite ohne FTS5")
class PdfTextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.root = make_vault(base / "T", {"a.pdf": "Erste Seite Haus\fZweite Seite Garten", "b/c.pdf": "Nur Dach"})
        helper = base / "helfer.py"
        helper.write_text(FAKE)
        self.calls = []

        def runner(path):
            self.calls.append(Path(path).name)
            return pdftext.run_helper([sys.executable, str(helper)], path)
        self.runner = runner

    def update(self, paths=("a.pdf", "b/c.pdf"), **kw):
        return pdftext.update(self.home, "t", self.root, list(paths), self.runner, **kw)

    def test_pdftext_only_changed(self):
        r = self.update()
        self.assertEqual(sorted(self.calls), ["a.pdf", "c.pdf"])
        self.assertEqual(r["read"], 2)
        hits = pdftext.search(self.home, "t", "garten")
        self.assertEqual([(h["path"], h["page"]) for h in hits], [("a.pdf", 2)])
        self.calls.clear()
        self.update()
        self.assertEqual(self.calls, [])  # unverändert: nicht neu auslesen
        p = self.root / "a.pdf"
        p.write_text("Neu Keller")
        os.utime(p, (1_000_000, 1_000_000))
        self.update()
        self.assertEqual(self.calls, ["a.pdf"])
        self.assertEqual(pdftext.search(self.home, "t", "garten"), [])
        self.assertEqual(len(pdftext.search(self.home, "t", "keller")), 1)

    def test_pdftext_removes_deleted(self):
        self.update()
        self.update(paths=["a.pdf"])
        self.assertEqual(pdftext.search(self.home, "t", "dach"), [])

    def test_pdftext_helper_error_skips(self):
        (self.root / "kaputt.pdf").write_bytes(b"KAPUTT")
        r = self.update(paths=["kaputt.pdf", "a.pdf"])
        self.assertEqual(r["errors"], 1)
        self.assertEqual(len(pdftext.search(self.home, "t", "haus")), 1)
        self.calls.clear()
        self.update(paths=["kaputt.pdf", "a.pdf"])
        self.assertEqual(self.calls, [])  # Fehler gemerkt, nicht bei jedem Lauf wieder

        def boom(path):
            raise OSError("weg")
        pdftext.update(self.home, "t2", self.root, ["a.pdf"], boom)  # kein Abbruch

    def test_a_dropped_drive_is_not_held_against_the_pdf(self):
        drive = Drive(self, self.root)

        def runner(path):
            if path.endswith("c.pdf"):
                drive.drop()
                raise pdftext.PdfError("PDF nicht lesbar")
            return ["Haus"]
        with self.assertRaises(DriveGone):
            pdftext.update(self.home, "t", self.root, ["a.pdf", "b/c.pdf"], runner)
        drive.back()
        self.update()
        self.assertEqual(self.calls, ["c.pdf"])
        self.assertEqual(len(pdftext.search(self.home, "t", "dach")), 1)

    def test_a_short_dropout_costs_nothing(self):
        answers = [["Garage"], pdftext.PdfError("PDF nicht lesbar")]

        def runner(path):
            answer = answers.pop()
            if isinstance(answer, Exception):
                raise answer
            return answer
        r = pdftext.update(self.home, "t", self.root, ["a.pdf"], runner)
        self.assertEqual((r["read"], r["errors"]), (1, 0))
        self.assertEqual(len(pdftext.search(self.home, "t", "garage")), 1)

    def test_pdftext_no_helper_noop(self):
        self.assertEqual(pdftext.default_runner({}), None)
        r = pdftext.update(self.home, "t", self.root, ["a.pdf"], None)
        self.assertEqual(r["read"], 0)
        self.assertFalse((self.home / "pdftext").exists())
        self.assertEqual(pdftext.search(self.home, "t", "haus"), [])

    def test_pdftext_size_limit(self):
        r = self.update(max_bytes=5)
        self.assertEqual(self.calls, [])
        self.assertEqual(r["skipped"], 2)
        many = "\f".join(f"Seite{i}" for i in range(20))
        (self.root / "a.pdf").write_text(many)
        pdftext.update(self.home, "u", self.root, ["a.pdf"], self.runner, max_pages=5)
        self.assertEqual(len(pdftext.search(self.home, "u", "Seite4")), 1)
        self.assertEqual(pdftext.search(self.home, "u", "Seite5"), [])

    def test_search_gives_the_text_of_the_page(self):
        self.update()
        self.assertIn("Haus", pdftext.search(self.home, "t", "haus")[0]["text"])

    def test_run_helper_parses_and_rejects(self):
        with self.assertRaises(pdftext.PdfError):
            pdftext.run_helper([sys.executable, "-c", "print('kein json')"], "x.pdf")
        with self.assertRaises(pdftext.PdfError):
            pdftext.run_helper([sys.executable, "-c", "import sys; print('{\"pages\": 5}')"], "x.pdf")


# Ersatz mit Texterkennung: Seiten „SCAN:Wort“ haben keine Textebene; --ocr erkennt „Wort“, --image-text liest
# den Text eines „Bildes“ (Inhalt „BILD:Text“ plus Füllbytes).
FAKE_OCR = r'''
import json, sys
argv = sys.argv[1:]
if "--image-text" in argv:
    data = open(argv[argv.index("--image-text") + 1], "rb").read()
    if data.startswith(b"KAPUTT"):
        print(json.dumps({"error": "Bild nicht lesbar"})); sys.exit(1)
    print(json.dumps({"text": data.split(b"|")[0].decode("utf-8").replace("BILD:", "")})); sys.exit(0)
p = argv[argv.index("--pdf-text") + 1]
data = open(p, "rb").read()
if data.startswith(b"KAPUTT"):
    print(json.dumps({"error": "PDF nicht lesbar"})); sys.exit(1)
pages = data.decode("utf-8").split("\f")
if "--ocr" in argv:
    if data.startswith(b"OCRFEHLER"):
        print(json.dumps({"error": "Vision fehlgeschlagen"})); sys.exit(1)
    limit = int(argv[argv.index("--ocr-max") + 1])
    marks = [i + 1 for i, t in enumerate(pages) if t.startswith("SCAN:")][:limit]
    out = [t[5:] if (i + 1) in marks else ("" if t.startswith("SCAN:") else t) for i, t in enumerate(pages)]
    print(json.dumps({"pages": out, "ocr": marks}))
else:
    print(json.dumps({"pages": ["" if t.startswith("SCAN:") else t for t in pages]}))
'''


def image_bytes(text, size=31 * 1024):
    data = ("BILD:" + text + "|").encode("utf-8")
    return data + b"x" * (size - len(data))


@unittest.skipUnless(fts5_available(), "SQLite ohne FTS5")
class OcrTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.root = make_vault(base / "T", {
            "text.pdf": "Normale Seite mit genug Text Haus",
            "scan.pdf": "Deckblatt mit genug Text vorhanden\fSCAN:Steuerbescheid",
            "bilder/foto.png": image_bytes("Quittung Baumarkt"),
            "bilder/icon.png": image_bytes("Symbol", size=2000),
        })
        helper = base / "helfer.py"
        helper.write_text(FAKE_OCR)
        self.calls = []

        def runner(path, mode="pdf"):
            self.calls.append((Path(path).name, mode))
            return pdftext.run_helper([sys.executable, str(helper)], path, mode)
        self.runner = runner

    def update(self, ocr=True, pdfs=("text.pdf", "scan.pdf"), images=("bilder/foto.png", "bilder/icon.png")):
        return pdftext.update(self.home, "t", self.root, list(pdfs), self.runner, ocr=ocr, image_paths=list(images))

    def test_ocr_only_for_empty_pages(self):
        r = self.update(images=())
        self.assertEqual(self.calls, [("scan.pdf", "pdf"), ("text.pdf", "pdf"), ("scan.pdf", "ocr")])  # erst normal
        self.assertEqual(r["ocr"], 1)
        hit = pdftext.search(self.home, "t", "Steuerbescheid")
        self.assertEqual([(h["path"], h["page"], h["ocr"]) for h in hit], [("scan.pdf", 2, True)])
        self.assertFalse(pdftext.search(self.home, "t", "Deckblatt")[0]["ocr"])
        self.calls.clear()
        self.update(images=())
        self.assertEqual(self.calls, [])  # nichts doppelt

    def test_ocr_version_triggers_reread(self):
        self.update(ocr=False, images=())   # wie in Stufe 5: Scan ohne Text gespeichert
        self.assertEqual(pdftext.search(self.home, "t", "Steuerbescheid"), [])
        self.calls.clear()
        self.update(images=())
        self.assertEqual(self.calls, [("scan.pdf", "ocr")])  # einmal neu gelesen, text.pdf nicht
        old = pdftext.OCR_VERSION
        pdftext.OCR_VERSION = old + 1
        self.addCleanup(setattr, pdftext, "OCR_VERSION", old)
        self.calls.clear()
        self.update(images=())
        self.assertEqual(self.calls, [("scan.pdf", "ocr")])  # neue Version: Scan einmal neu, text.pdf nicht
        self.calls.clear()
        self.update(images=())
        self.assertEqual(self.calls, [])
        # Zwischenspeicher aus Stufe 5 ohne neue Spalten wird weiterverwendet
        import sqlite3
        con = sqlite3.connect(pdftext.db_path(self.home, "t2"))
        con.execute("CREATE TABLE pdfs(path TEXT PRIMARY KEY, size INTEGER, mtime REAL, pages INTEGER, error TEXT)")
        st = (self.root / "scan.pdf").stat()
        con.execute("INSERT INTO pdfs VALUES ('scan.pdf', ?, ?, 2, NULL)", (st.st_size, st.st_mtime))
        con.commit()
        con.close()
        self.calls.clear()
        pdftext.update(self.home, "t2", self.root, ["scan.pdf"], self.runner, ocr=True)
        self.assertEqual(self.calls, [("scan.pdf", "ocr")])

    def test_ocr_limits(self):
        many = "\f".join(f"SCAN:Wort{i}" for i in range(60))
        (self.root / "viele.pdf").write_text(many)
        pdftext.update(self.home, "t", self.root, ["viele.pdf"], self.runner, ocr=True)
        self.assertEqual(len(pdftext.search(self.home, "t", "Wort49")), 1)
        self.assertEqual(pdftext.search(self.home, "t", "Wort50"), [])  # höchstens 50 Seiten
        self.assertEqual(pdftext.helper_args("x.pdf", "ocr")[-3:], ["--ocr", "--ocr-max", "50"])
        self.assertEqual(pdftext.OCR_TIMEOUT, 120)
        # Fehler der Texterkennung wird gemerkt, nicht bei jedem Lauf wiederholt
        (self.root / "kaputt.pdf").write_text("OCRFEHLER\fSCAN:x")
        r = pdftext.update(self.home, "t", self.root, ["kaputt.pdf"], self.runner, ocr=True)
        self.assertEqual(r["errors"], 1)
        self.calls.clear()
        pdftext.update(self.home, "t", self.root, ["kaputt.pdf"], self.runner, ocr=True)
        self.assertEqual(self.calls, [])

    def test_image_text_indexed(self):
        r = self.update(pdfs=())
        self.assertEqual(r["images"], 1)
        hit = pdftext.search(self.home, "t", "Baumarkt")
        self.assertEqual([(h["path"], h["kind"], h["ocr"]) for h in hit], [("bilder/foto.png", "image", True)])
        self.calls.clear()
        self.update(pdfs=())
        self.assertEqual(self.calls, [])

    def test_image_small_skipped(self):
        self.update(pdfs=())
        self.assertNotIn(("icon.png", "image"), self.calls)
        self.assertEqual(pdftext.search(self.home, "t", "Symbol"), [])

    def test_ocr_switch_off(self):
        r = self.update(ocr=False)
        self.assertEqual([m for _, m in self.calls], ["pdf", "pdf"])
        self.assertEqual((r["ocr"], r["images"]), (0, 0))
        self.assertEqual(pdftext.search(self.home, "t", "Baumarkt"), [])
