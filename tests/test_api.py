"""Schnittstelle: Wege finden, Fehler übersetzen, Ansichten, Seiten, Suche und Dateien. Ohne HTTP, feste Uhr."""
import errno
import json
import unittest
from urllib.parse import parse_qs, quote, urlsplit

from tests.helpers import make_vault, pdf_helper
from tests.test_arbeit import WorkBase, answer
from tests.test_claude_code import FakeEnv
from thebrain import (api, backup, comments, config, einarbeiten, einlesen, frage, prozess, runs, trash,
                      vaultwrite, vorschlag)
from thebrain.laufwerk import DriveGone

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
MORE = {
    "Haus/AGENTS.md": "# Haus: Regeln für die KI\n\n**Worum es geht:** Unser Haus.\n",
    "Haus/wiki/dach.md": "---\ntitel: Das Dach\naktualisiert: 2029-12-24\ntags: [haus]\n"
                         "quellen: [raw/rechnung.pdf, raw/notiz.md, raw/weg.pdf, Gespräch mit Oma]\n---\n\n"
                         "# Das Dach\n\nDie Ziegel sind neu. Siehe [[ofen]].\n\n![[skizze.png]]\n",
    "Haus/wiki/skizze.png": PNG,
    "Haus/wiki/archiv/alt.md": "# Alte Ziegel\n",
    "Haus/raw/notiz.md": "# Zettel\n\nZiegel bestellt.\n",
    "Haus/raw/Ein Beleg.docx": b"PK",
    "Haus/raw/start.sh": "#!/bin/sh\n",
    "Garten/wiki/beet.md": "# Beet\n\nZiegel als Einfassung.\n",
}
NOTE = "/api/v/ablage/note?id="


def offline(url):
    """Kein Test fragt GitHub."""
    raise OSError("kein Netz")


class AllBrains:
    """Ein Gerät, das alles sehen darf. Die Auswahl prüft test_auswahl.py."""
    brains = forget = staticmethod(lambda _: None)


class ApiBase(WorkBase):
    def setUp(self):
        super().setUp()
        make_vault(self.root, MORE)
        self.opened, self.shown = [], []
        self.services = api.Services(clock=self.clock, opener=self.opened.append, revealer=self.shown.append,
                                     trash=self.helper, read_again=einlesen.reindex, devices=AllBrains(), update_fetch=offline)
        einlesen.reindex(self.home, "ablage")

    def call(self, method, path, body=None, raw=b"", device=""):
        url = urlsplit(path)
        return api.handle(self.home, self.services, method, url.path, parse_qs(url.query), body, raw, device)

    def get(self, path, **kw):
        return self.call("GET", path, **kw)

    def post(self, path, body=None, **kw):
        return self.call("POST", path, body or {}, **kw)

    def refused(self, status, method, path, body=None, **kw):
        with self.assertRaises(api.ApiError) as caught:
            self.call(method, path, body, **kw)
        self.assertEqual(caught.exception.status, status, caught.exception.message)
        return caught.exception.message

    def script(self, *steps):
        FakeEnv(self, FAKE_CLAUDE_MODE="script", FAKE_CLAUDE_SCRIPT=json.dumps(list(steps)))

    def unplug(self):
        """Das Laufwerk ist weg."""
        self.root.rename(self.root.with_name("weg"))


class RouteTests(ApiBase):
    def test_unknown_paths(self):
        for method, path in (("GET", "/api/gibtsnicht"), ("DELETE", "/api/app"), ("GET", "/api/v/ablage/note/x"), ("GET", "/api")):
            self.assertEqual(self.refused(404, method, path), "Nicht gefunden.", path)

    def test_devices_only_read_and_ask(self):
        self.assertEqual(self.refused(403, "PUT", "/api/state", {}, device="g1"), "Das geht nur am Mac.")
        open_to_devices = {(r.method, r.path) for r in api.ROUTES if r.device and r.method != "GET"}
        self.assertLessEqual(open_to_devices, {("POST", "/api/v/{vid}/questions"), ("POST", "/api/questions/{id}/stop"),
                                                ("POST", "/api/questions/{id}/takeover")})

    def test_body_must_be_an_object(self):
        self.assertEqual(self.refused(400, "PUT", "/api/state", [1]), "Ungültige Anfrage.")

    def test_errors_become_messages(self):
        for error, status, text in (
            (api.ApiError(418, "Tee"), 418, "Tee"),
            (vorschlag.ProposalGone("Abgelaufen."), 410, "Abgelaufen."),
            (vorschlag.ProposalError("Passt nicht."), 422, "Passt nicht."),
            (vaultwrite.WriteConflict("Inzwischen geändert."), 409, "Inzwischen geändert."),
            (FileExistsError("Gibt es schon."), 409, "Gibt es schon."),
            (runs.RunBusy("Claude arbeitet."), 409, "Claude arbeitet."),
            (trash.TrashError("Kein Papierkorb."), 409, "Kein Papierkorb."),
            (prozess.AiError("Nicht angemeldet."), 502, "Nicht angemeldet."),
            (comments.CommentError("Zu lang."), 400, "Zu lang."),
            (ValueError("Bitte einen Namen."), 400, "Bitte einen Namen."),
            (KeyError("Diesen Ordner gibt es nicht."), 404, "Diesen Ordner gibt es nicht."),
            (FileNotFoundError("Ordner nicht gefunden."), 404, "Ordner nicht gefunden."),
            (OSError(errno.ENOSPC, "No space left on device"), 500, "Dateifehler: Es ist kein Platz mehr frei."),
            (PermissionError(errno.EACCES, "Permission denied", "/x"), 500, "Dateifehler: Der Zugriff ist nicht erlaubt."),
            (TimeoutError(errno.ETIMEDOUT, "timed out"), 503, "Das Laufwerk antwortet nicht. Ist es verbunden?"),
            (DriveGone(), 503, "Das Laufwerk antwortet nicht. Ist es verbunden?"),
            (OSError(errno.EXDEV, "Cross-device link"), 500, "Dateifehler: Cross-device link"),
        ):
            got = api.explain(error)
            self.assertEqual((got.status, got.message), (status, text), repr(error))

    def test_programming_errors_stay_internal(self):
        for error in (KeyError("vault"), TypeError("x"), UnicodeDecodeError("utf-8", b"", 0, 1, "x"), json.JSONDecodeError("x", "", 0)):
            self.assertIsNone(api.explain(error), repr(error))


class AppTests(ApiBase):
    def test_everything_the_start_needs(self):
        app = self.get("/api/app")
        self.assertEqual(app["device"], "")
        self.assertEqual(app["state"]["view"], "station")
        self.assertEqual(app["settings"]["model_ask"], "sonnet")
        self.assertEqual(app["error"], "")
        v = app["vaults"][0]
        self.assertEqual((v["id"], v["name"], v["path"]), ("ablage", "Ablage", str(self.root)))
        self.assertTrue(v["reachable"] and v["indexed"] and v["gen"])
        self.assertEqual([(b["id"], b["name"]) for b in v["brains"]], [("Haus", "Haus"), ("*", "Ganzer Ordner")])
        self.assertEqual(v["settings"]["comment_dir"], "Kommentare")
        self.assertEqual(v["report"]["notes"], 10)

    def test_devices_get_no_paths_and_no_settings(self):
        app = self.get("/api/app", device="g1")
        self.assertEqual(app["device"], "g1")
        self.assertNotIn(str(self.root.parent), json.dumps(app))
        self.assertFalse({"settings", "claude", "model_ask"} & set(app))
        self.assertFalse({"path", "settings", "report"} & set(app["vaults"][0]))

    def test_broken_registry_is_shown_not_hidden(self):
        (self.home / "vaults.json").write_text("{", encoding="utf-8")
        app = self.get("/api/app")
        self.assertEqual(app["vaults"], [])
        self.assertIn("vaults.json", app["error"])

    def test_brain_stays_visible_without_the_drive(self):
        self.unplug()
        v = self.get("/api/app")["vaults"][0]
        self.assertFalse(v["reachable"])
        self.assertEqual(len(v["brains"]), 2)
        self.assertEqual(self.get("/api/v/ablage/brain?b=Haus")["name"], "Haus")

    def test_state_is_saved(self):
        self.assertEqual(self.call("PUT", "/api/state", {"view": "liste"})["view"], "liste")
        self.assertEqual(self.get("/api/app")["state"]["view"], "liste")


class PulseTests(ApiBase):
    def test_new_reading_changes_gen(self):
        one = self.get("/api/pulse")["vaults"]["ablage"]
        self.assertEqual({k: one[k] for k in ("reachable", "running")}, {"reachable": True, "running": False})
        einlesen.reindex(self.home, "ablage")
        self.assertNotEqual(self.get("/api/pulse")["vaults"]["ablage"]["gen"], one["gen"])

    def test_running_work_with_touched_pages(self):
        run = self.start({"say": "Ich lese."}, {"read": "wiki/dach.md"}, {"write": ["wiki/technik/ofen.md", "# Ofen\n\nNeu.\n"]},
                         {"hang": True})
        while len(runs.status(self.home, run["id"])["changed"]) < 1:
            seen = runs.status(self.home, run["id"])["version"]
            runs.status(self.home, run["id"], seen=seen, wait_s=10)
        einarbeiten.remember(self.home, "ablage", "Haus", ["Haus/raw/rechnung.pdf"])
        pulse = self.get("/api/pulse", device="g1")
        self.assertEqual(pulse["runs"], [{
            "id": run["id"], "vault": "ablage", "brain": "Haus", "kind": "pflege", "title": "Wochenlauf", "ki": "claude",
            "started": run["started"], "checking": False, "step": "Ändert wiki/technik/ofen.md",
            "read": ["Haus/wiki/dach"], "changed": ["Haus/wiki/technik/ofen"]}])
        self.assertEqual(pulse["waiting"], [{"vault": "ablage", "brain": "Haus", "count": 1, "grund": ""}])
        self.assertEqual(pulse["ki"], "claude", "stellt jemand am Mac um, merkt es das iPhone")
        self.assertNotIn("da", pulse, "ob das Programm der KI bereitliegt, geht kein Gerät etwas an")
        self.assertIs(self.get("/api/pulse")["da"], self.get("/api/app")["ki"]["da"])


class BrainTests(ApiBase):
    def test_view_of_one_brain(self):
        view = self.get("/api/v/ablage/brain?b=Haus")
        self.assertEqual((view["purpose"], view["gen"] != ""), ("Unser Haus.", True))
        self.assertIn("Haus/wiki/dach", [p[0] for p in view["pages"]])
        self.assertEqual(self.get("/api/v/ablage/brain?b=" + quote("*"))["kind"], "folder")

    def test_unknown_brain_or_folder(self):
        self.assertEqual(self.refused(404, "GET", "/api/v/ablage/brain?b=Keller"), "Dieses Brain gibt es nicht (mehr).")
        self.refused(404, "GET", "/api/v/keller/brain?b=Haus")


class NoteTests(ApiBase):
    def test_page_with_everything_the_reader_shows(self):
        n = self.get(NOTE + "Haus/wiki/dach")
        self.assertEqual((n["id"], n["title"], n["path"], n["kind"]), ("Haus/wiki/dach", "Das Dach", "Haus/wiki/dach.md", "page"))
        self.assertIn('data-note="Haus/wiki/technik/ofen"', n["html"])
        self.assertIn("/api/v/ablage/file/Haus/wiki/skizze.png", n["html"])
        self.assertEqual(n["tags"], ["haus"])
        self.assertIn(["aktualisiert", "2029-12-24"], n["properties"])
        self.assertEqual(n["sources"], [
            {"text": "raw/rechnung.pdf", "kind": "file", "path": "Haus/raw/rechnung.pdf"},
            {"text": "raw/notiz.md", "kind": "note", "id": "Haus/raw/notiz"},
            {"text": "raw/weg.pdf", "kind": "missing"},
            {"text": "Gespräch mit Oma", "kind": "text"}])
        self.assertEqual([x["id"] for x in n["links"]], ["Haus/wiki/technik/ofen"])
        self.assertEqual((n["wikilink"], n["minutes"], n["cached"]), ("[[dach]]", 1, False))
        self.assertEqual(n["fp"], vaultwrite.fingerprint(self.root / "Haus/wiki/dach.md"))
        self.assertEqual(n["corrections"]["open"], 0)
        back = self.get(NOTE + "Haus/wiki/technik/ofen")["backlinks"]
        self.assertEqual(back, [{"id": "Haus/wiki/dach", "title": "Das Dach"}])

    def test_sources_written_as_links(self):
        self.write("Haus/wiki/dach.md", "---\nquellen: [[notiz]], [[notiz|Zettel vom Dachdecker]], [[rechnung.pdf]], [[weg]]\n---\n# Das Dach\n")
        self.assertEqual(self.get(NOTE + "Haus/wiki/dach")["sources"], [
            {"text": "Zettel", "kind": "note", "id": "Haus/raw/notiz"},
            {"text": "Zettel vom Dachdecker", "kind": "note", "id": "Haus/raw/notiz"},
            {"text": "rechnung.pdf", "kind": "file", "path": "Haus/raw/rechnung.pdf"},
            {"text": "weg", "kind": "missing"}])

    def test_kind_of_other_pages(self):
        kinds = {i: self.get(NOTE + i)["kind"] for i in ("Haus/wiki/start", "Haus/wiki/archiv/alt", "Haus/raw/notiz", "Garten/wiki/beet")}
        self.assertEqual(list(kinds.values()), ["core", "archive", "original", "other"])

    def test_current_file_not_the_last_reading(self):
        self.write("Haus/wiki/dach.md", "# Neuer Titel\n")
        self.assertEqual(self.get(NOTE + "Haus/wiki/dach")["title"], "Neuer Titel")

    def test_readable_without_the_drive(self):
        self.unplug()
        n = self.get(NOTE + "Haus/wiki/dach")
        self.assertTrue(n["cached"])
        self.assertEqual((n["title"], n["fp"], n["tags"]), ("Das Dach", "", ["haus"]))
        self.assertIn("Die Ziegel sind neu.", n["html"])
        self.assertIn(["aktualisiert", "2029-12-24"], n["properties"])
        self.assertEqual({s["kind"] for s in n["sources"]}, {"text", "file", "note", "missing"})
        self.assertEqual(self.get("/api/v/ablage/preview?id=Haus/wiki/dach")["title"], "Das Dach")

    def test_gone_page(self):
        (self.root / "Haus/wiki/dach.md").unlink()
        self.assertIn("gibt es nicht mehr", self.refused(404, "GET", NOTE + "Haus/wiki/dach"))
        self.refused(404, "GET", NOTE + "../geheim")
        self.refused(404, "GET", "/api/v/ablage/note")

    def test_symlink_out_of_the_folder_is_not_read(self):
        outside = self.root.parent / "geheim.md"
        outside.write_text("Geheim", encoding="utf-8")
        (self.root / "Haus/wiki/dach.md").unlink()
        (self.root / "Haus/wiki/dach.md").symlink_to(outside)
        self.refused(404, "GET", NOTE + "Haus/wiki/dach")

    def test_corrections_of_a_page(self):
        path = "Haus/wiki/dach.md"
        comments.add(self.root, "Kommentare", path, self.text(path), "Ziegel", None, None, "Es sind Schiefer.", self.clock(), "")
        n = self.get(NOTE + "Haus/wiki/dach")
        self.assertEqual([c["text"] for c in n["corrections"]["comments"]], ["Es sind Schiefer."])

    def test_short_text_for_a_link(self):
        p = self.get("/api/v/ablage/preview?id=Haus/wiki/dach")
        self.assertEqual(p, {"id": "Haus/wiki/dach", "title": "Das Dach", "text": "Die Ziegel sind neu. Siehe ofen."})


class SearchTests(ApiBase):
    def found(self, q, brain):
        return [(h["kind"], h.get("id") or h.get("path")) for h in self.get(f"/api/v/ablage/search?q={q}&b={quote(brain)}")]

    def test_only_this_brain_pages_before_originals(self):
        self.assertEqual(self.found("Ziegel", "Haus"), [
            ("page", "Haus/wiki/dach"), ("archive", "Haus/wiki/archiv/alt"), ("original", "Haus/raw/notiz")])
        self.assertIn(("other", "Garten/wiki/beet"), self.found("Ziegel", "*"))

    def test_marks_are_the_only_html(self):
        self.write("Haus/wiki/dach.md", "# Das Dach\n\nEin Ziegel wiegt < 3 kg & **mehr** als [[ofen|der Ofen]].\n")
        einlesen.reindex(self.home, "ablage")
        self.assertEqual(self.get("/api/v/ablage/search?q=Ziegel&b=Haus")[0]["snippet"],
                         "Ein <mark>Ziegel</mark> wiegt &lt; 3 kg &amp; mehr als der Ofen.")

    def test_other_forms_say_what_is_marked(self):
        """Die Seite soll gleich die Stelle zeigen. Dafür braucht die Oberfläche das Wort, das wirklich dort steht."""
        self.write("Haus/wiki/dach.md", "# Das Dach\n\nDie Dachziegelfarbe & der Kostenvoranschlag.\n")
        einlesen.reindex(self.home, "ablage")
        hit = self.get("/api/v/ablage/search?q=Welche%20Kostenvoranschlaege&b=Haus")[0]
        self.assertEqual((hit["id"], hit["wort"]), ("Haus/wiki/dach", "Kostenvoranschlag"))
        self.assertIn("<mark>Kostenvoranschlag</mark>", hit["snippet"])
        self.assertNotIn("wort", self.get("/api/v/ablage/search?q=Dachziegel&b=Haus")[0])
        self.assertNotIn("stage", hit)

    def test_near_hits_only_if_nothing_fits(self):
        self.write("Haus/wiki/dach.md", "# Das Dach\n\nGaube und Kamin.\n")
        einlesen.reindex(self.home, "ablage")
        self.assertEqual([(h["id"], h["nah"]) for h in self.get("/api/v/ablage/search?q=Gaube%20Fallrohr&b=Haus")], [("Haus/wiki/dach", True)])
        self.assertNotIn("nah", self.get("/api/v/ablage/search?q=Gaube&b=Haus")[0])
        self.write("Haus/raw/Gaube Fallrohr.docx", "x")
        einlesen.reindex(self.home, "ablage")
        self.assertEqual(self.found("Gaube%20Fallrohr", "Haus"), [("file", "Haus/raw/Gaube Fallrohr.docx")])

    def test_originals_by_their_file_name(self):
        self.assertEqual(self.found("beleg", "Haus"), [("file", "Haus/raw/Ein Beleg.docx")])
        self.assertEqual(self.found("BELEG%20ein", "Haus"), [("file", "Haus/raw/Ein Beleg.docx")])
        self.assertEqual(self.found("beleg", "*"), [("file", "Haus/raw/Ein Beleg.docx")])
        self.assertEqual(self.found("Belege", "Haus"), [("file", "Haus/raw/Ein Beleg.docx")])
        self.assertEqual(self.found("beleg%20zwei", "Haus"), [])

    def test_text_in_pdfs_and_scans(self):
        einlesen.PDF_RUNNER = pdf_helper("Ein Kostenvoranschlag für Ziegel")
        self.addCleanup(setattr, einlesen, "PDF_RUNNER", None)
        einlesen.reindex(self.home, "ablage")
        einlesen.wait_for_pdfs(10)
        hit = self.get("/api/v/ablage/search?q=Kostenvoranschlag&b=Haus")[0]
        self.assertEqual((hit["kind"], hit["path"], hit["page"], hit["title"]), ("pdf", "Haus/raw/rechnung.pdf", 1, "rechnung.pdf"))
        self.assertEqual(hit["snippet"], "Ein <mark>Kostenvoranschlag</mark> für Ziegel")
        self.assertEqual(self.found("Voranschlag", "Haus"), [("pdf", "Haus/raw/rechnung.pdf")])
        einlesen.PDF_RUNNER = pdf_helper("Rechnung für Ziegel")
        self.write("Haus/raw/rechnung.pdf", "%PDF-1.5 neu")
        einlesen.reindex(self.home, "ablage")
        einlesen.wait_for_pdfs(10)
        self.assertEqual(self.found("rechnung", "Haus"), [("pdf", "Haus/raw/rechnung.pdf")])   # nicht doppelt
        config.update_vault(self.home, "ablage", {"pdf_search": False})
        self.assertEqual(self.get("/api/v/ablage/search?q=Kostenvoranschlag&b=Haus"), [])


class FileTests(ApiBase):
    def test_file_with_its_type(self):
        f = self.get("/api/v/ablage/file/Haus/wiki/skizze.png", device="g1")
        self.assertEqual((f.path.read_bytes(), f.ctype), (PNG, "image/png"))
        self.assertTrue(self.get("/api/v/ablage/file/" + quote("Haus/raw/Ein Beleg.docx")).path.is_file())

    def test_only_files_of_the_folder(self):
        (self.root.parent / "geheim.png").write_bytes(b"geheim")
        for rel in ("../geheim.png", "Haus/../../geheim.png", "Haus/wiki/dach.md", "/etc/passwd", "gibtsnicht.png"):
            self.refused(404, "GET", "/api/v/ablage/file/" + quote(rel))

    def test_open_only_documents_everything_else_in_finder(self):
        self.assertEqual(self.post("/api/v/ablage/open", {"path": "Haus/raw/rechnung.pdf"}), {"opened": True})
        self.assertEqual(self.post("/api/v/ablage/open", {"id": "Haus/wiki/dach"}), {"opened": True})
        self.assertEqual(self.post("/api/v/ablage/open", {"path": "Haus/raw/start.sh"}), {"opened": False})
        self.assertEqual(self.opened, [str(self.root / "Haus/raw/rechnung.pdf"), str(self.root / "Haus/wiki/dach.md")])
        self.assertEqual(self.shown, [str(self.root / "Haus/raw/start.sh")])

    def test_reveal(self):
        self.post("/api/v/ablage/reveal", {"id": "Haus/wiki/dach"})
        self.post("/api/v/ablage/reveal", {"path": "Haus/raw/rechnung.pdf"})
        self.post("/api/v/ablage/reveal", {"brain": "Haus"})
        self.post("/api/v/ablage/reveal", {"brain": "*"})
        self.assertEqual(self.shown, [str(self.root / p) for p in ("Haus/wiki/dach.md", "Haus/raw/rechnung.pdf", "Haus", "")])
        self.refused(404, "POST", "/api/v/ablage/reveal", {"path": "../x"})

    def test_drive_is_gone(self):
        self.unplug()
        self.assertIn("nicht erreichbar", self.refused(503, "GET", "/api/v/ablage/file/Haus/wiki/skizze.png"))
        self.refused(503, "POST", "/api/v/ablage/reveal", {"id": "Haus/wiki/dach"})


if __name__ == "__main__":
    unittest.main()
