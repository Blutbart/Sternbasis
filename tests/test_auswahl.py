"""Welche Brains ein iPhone sieht: Jeder Weg, der Geräten offensteht, wird mit einem gesperrten Brain versucht."""
import json
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.helpers import make_vault
from tests.test_api import PNG, ApiBase
from thebrain import api, api_app, api_arbeit, brains, config, einarbeiten, einlesen, frage, pdftext, runs, state  # noqa: F401 (melden Wege an)

# In gesperrten Seiten steht überall GEHEIM. Die eigenen Seiten nennen nur Namen ohne dieses Wort.
FILES = {
    "Haus/wiki/plan.md": "---\ntitel: Der Plan\nquellen: [\"[[beet]]\", Garten/wiki/beet.md, Garten/raw/samen.pdf, raw/rechnung.pdf]\n---\n"
                         "# Der Plan\n\nSiehe [[beet]], [[Garten/wiki/beet]], [[dach]] und [Beet](../../Garten/wiki/beet.md).\n\n![[blume.png]]\n",
    "Haus/wiki/grundriss.png": PNG,
    "Garten/AGENTS.md": "# GEHEIMER Garten\n",
    "Garten/wiki/beet.md": "---\ntitel: GEHEIMES Beet\n---\n# GEHEIMES Beet\n\nZiegel, GEHEIM. Siehe [[dach]].\n\n![[blume.png]]\n![[grundriss.png]]\n",
    "Garten/wiki/dach.md": "# GEHEIMES Dach\n\nZiegel.\n",
    "Garten/wiki/blume.png": PNG, "Garten/raw/samen.pdf": b"%PDF", "Garten/raw/GEHEIM.md": "# GEHEIM\n\nZiegel.\n",
    "GEHEIM lose.md": "# GEHEIM lose\n\nZiegel.\n",
}
V = "/api/v/ablage"
ASK = ("POST", "/api/v/{vid}/questions")


class ChoiceTests(ApiBase):
    def setUp(self):
        super().setUp()
        make_vault(self.root, FILES)
        make_vault(self.root.parent / "Zweiter", {"wiki/index.md": "# GEHEIM\n", "AGENTS.md": "# GEHEIM\n", "wiki/x.md": "# GEHEIM x\n"})
        config.add_vault(self.home, self.root.parent / "Zweiter", "GEHEIMER Ordner")
        self.second = next(v.id for v in config.load_registry(self.home) if v.id != "ablage")
        config.update_vault(self.home, "ablage", {"ocr": True, "pdf_search": True})
        for vid in ("ablage", self.second):
            einlesen.reindex(self.home, vid)
        self.chosen = [["ablage", "Haus"]]
        self.services.devices = SimpleNamespace(brains=lambda device: self.chosen, forget=lambda vid: None)
        state.save(self.home, {"active_vault": "ablage", "active_brain": "Garten", "favorites": {
            "ablage": ["Garten/wiki/GEHEIM", "Haus/wiki/dach"], self.second: ["wiki/GEHEIM"]}})

    def ask(self, brain, answer):
        self.script({"say": answer})
        run = self.post(V + "/questions", {"brain": brain, "question": f"{answer}?"})
        runs.wait(run["id"], 10)
        return run["id"]

    def test_a_question_goes_out_fenced(self):
        with mock.patch.object(frage, "ask", return_value={"id": "x"}) as ask:
            for device, chosen in (("g1", [["ablage", "Haus"]]), ("g1", None), ("", None)):
                self.chosen = chosen
                self.post(V + "/questions", {"brain": "Haus", "question": "Was?"}, device=device)
        self.assertEqual([call.kwargs["alone"] for call in ask.call_args_list], [True, False, False])

    def test_hidden_folder_looks_like_none(self):
        said = []
        for vid in (self.second, "gibt-es-nicht"):
            with self.assertRaises(api.ApiError) as cm:
                self.get(f"/api/v/{vid}/brain?b=*", device="g1")
            said.append((cm.exception.status, cm.exception.message.replace(vid, "")))
        self.assertEqual(said[0], said[1])

    def phone(self, path):
        got = self.get(path, device="g1")
        self.assertNotIn("GEHEIM", json.dumps(got, ensure_ascii=False), path)
        return got

    def test_every_way_for_devices_is_tried_here(self):
        """Kommt ein Weg dazu, gehört er in diesen Test und in LOCKED oder OPEN."""
        self.assertEqual({(r.method, r.path) for r in api.ROUTES if r.device}, {way for way, *_ in self.locked("x")} | {
            ("GET", "/api/app"), ("GET", "/api/pulse")})

    def locked(self, question):
        """(Weg, Adressen dazu, die ins gesperrte Brain führen)."""
        get, other = "GET", f"/api/v/{self.second}"
        return [
            ((get, "/api/v/{vid}/brain"), V + "/brain?b=Garten", V + "/brain?b=*", other + "/brain?b="),
            ((get, "/api/v/{vid}/file/{path...}"), V + "/file/Garten/wiki/blume.png", V + "/file/Garten/raw/samen.pdf", V + "/file/Garten/raw/GEHEIM.md"),
            ((get, "/api/v/{vid}/note"), V + "/note?id=Garten/wiki/beet", V + "/note?id=GEHEIM lose", V + "/note?id=Garten/raw/GEHEIM", other + "/note?id=wiki/x"),
            ((get, "/api/v/{vid}/preview"), V + "/preview?id=Garten/wiki/beet", V + "/preview?id=GEHEIM lose", other + "/preview?id=wiki/x"),
            ((get, "/api/v/{vid}/search"), V + "/search?b=Garten&q=ziegel", V + "/search?b=*&q=ziegel", other + "/search?b=&q=x"),
            ((get, "/api/v/{vid}/questions"), V + "/questions?b=Garten", V + "/questions?b=*", other + "/questions?b="),
            (ASK, V + "/questions", other + "/questions"),
            ((get, "/api/questions/{id}"), f"/api/questions/{question}"),
            (("POST", "/api/questions/{id}/stop"), f"/api/questions/{question}/stop"),
            (("POST", "/api/questions/{id}/takeover"), f"/api/questions/{question}/takeover"),
        ]

    def test_locked_brain(self):
        question = self.ask("Garten", "GEHEIM")
        for connected in (True, False):
            for (method, path), *ways in self.locked(question):
                for way in ways:
                    body = {"brain": "Garten", "question": "Was?"} if (method, path) == ASK else None
                    with self.subTest(way=way, connected=connected):
                        with self.assertRaises(api.ApiError) as caught:
                            self.call(method, way, body, device="g1")
                        self.assertIn(caught.exception.status, (404,) if connected else (404, 503))
                        self.assertNotIn("GEHEIM", caught.exception.message)
                        if connected and method == "GET":
                            self.call(method, way)      # am Mac geht es, die Adresse stimmt also
            if connected:
                self.unplug()

    def test_own_brain_gives_nothing_away(self):
        mine = self.ask("Haus", "Steht in [[beet]] und [[dach]].")
        self.ask("Garten", "GEHEIM")
        app = self.phone("/api/app")
        self.assertEqual([[b["id"] for b in v["brains"]] for v in app["vaults"]], [["Haus"]])
        self.assertEqual((app["state"]["active_brain"], app["state"]["favorites"]), ("", {"ablage": ["Haus/wiki/dach"]}))
        self.assertEqual(self.phone(V + "/brain?b=Haus")["id"], "Haus")
        note = self.phone(V + "/note?id=Haus/wiki/plan")
        self.assertEqual([n["id"] for n in note["links"]], ["Haus/wiki/dach"])
        self.assertEqual([s["kind"] for s in note["sources"]], ["missing", "missing", "missing", "file"])
        self.assertNotIn("Garten/wiki/blume.png", note["html"])
        self.assertEqual(self.phone(V + "/note?id=Haus/wiki/dach")["backlinks"], [{"id": "Haus/wiki/plan", "title": "Der Plan"}])
        self.phone(V + "/preview?id=Haus/wiki/plan")
        self.assertTrue(self.phone(V + "/search?b=Haus&q=ziegel"))
        self.assertEqual(len(self.phone(V + "/questions?b=Haus")), 1)
        got = self.phone(f"/api/questions/{mine}")
        self.assertEqual((got["cited"], self.get(f"/api/questions/{mine}")["cited"]), (["Haus/wiki/dach"], ["Garten/wiki/beet", "Haus/wiki/dach"]))

    def test_text_in_a_picture_names_no_foreign_page(self):
        hit = {"kind": "image", "path": "Haus/wiki/grundriss.png", "page": 1, "text": "Keller", "marks": [], "stage": 0}
        with mock.patch.object(pdftext, "search", lambda *a, **kw: [dict(hit)]):
            self.assertEqual([h["id"] for h in self.get(V + "/search?b=Haus&q=keller")], ["Garten/wiki/beet"])
            self.assertEqual([h["id"] for h in self.phone(V + "/search?b=Haus&q=keller")], [""])

    def test_pulse_tells_only_of_own_work(self):
        run = lambda brain: SimpleNamespace(spec={"vault": "ablage", "brain": brain})
        waiting = [{"vault": "ablage", "brain": b, "dateien": ["x"], "grund": b} for b in ("Garten", "Haus")]
        with mock.patch.object(runs, "active", lambda: [run("Garten"), run("Haus"), run("*")]), \
                mock.patch.object(api, "_running", lambda r: r.spec["brain"]), mock.patch.object(einarbeiten, "waiting", lambda home: waiting):
            pulse = self.phone("/api/pulse")
            self.assertEqual((list(pulse["vaults"]), pulse["runs"], [w["brain"] for w in pulse["waiting"]]), (["ablage"], ["Haus"], ["Haus"]))
            self.assertEqual(len(self.get("/api/pulse")["runs"]), 3)

    def test_whole_folder_and_nothing(self):
        self.chosen = [["ablage", "*"]]
        self.assertEqual(len(self.get("/api/app", device="g1")["vaults"][0]["brains"]), 3)
        self.assertEqual(self.get(V + "/note?id=GEHEIM lose", device="g1")["title"], "GEHEIM lose")
        self.chosen = []
        self.assertEqual(self.phone("/api/app")["vaults"], [])
        self.refused(404, "GET", V + "/note?id=Haus/wiki/dach", device="g1")
        self.chosen = None     # gekoppelt mit 1.0
        self.assertEqual(len(self.get("/api/app", device="g1")["vaults"]), 2)

    def test_brain_inside_a_brain(self):
        for chosen, path, seen in ((["Haus"], "Haus/Keller/wiki/x.md", True), (["Haus/Keller"], "Haus/wiki/x.md", False), (["Haus"], "Haus2/x.md", False),
                                   ([""], "x.md", True), (["*"], "*", True), (["Haus"], "*", False), (["Haus"], "", False), ([], "", False)):
            self.assertEqual(brains.within(chosen, path), seen, (chosen, path))


if __name__ == "__main__":
    unittest.main()
