"""Schnittstelle: Regeln, Neues Brain, Eingang, Läufe, Pflege, Fragen und Korrekturen. Ersatzprogramm, feste Uhr."""
import json
import threading
import unittest
from urllib.parse import quote

from tests.helpers import make_vault
from tests.test_api import ApiBase
from tests.test_arbeit import answer
from tests.test_claude_code import FakeEnv
from tests.test_codex import make_fake
from thebrain import api, api_arbeit, codex, comments, einlesen, pflege, runs, settings, state, vaultwrite  # noqa: F401 – meldet die Wege an

V = "/api/v/ablage"
START = "# Start\n\n## Fragen an dich\n\n- Gilt der Vertrag noch? (ja / nein)\n"
LOG = "# Log\n\n## [2030-01-01] pflege | Aufgeräumt\n\nDas Dach ist jetzt eine Seite.\n"


class WorkApi(ApiBase):
    def done(self, run):
        runs.wait(run["id"], 10)
        return self.get(f"/api/runs/{run['id']}")

    def orders(self):
        return [json.loads(ln)["stdin"] for ln in self.log.read_text(encoding="utf-8").splitlines()]

    def fp(self, rel):
        return vaultwrite.fingerprint(self.root / rel)


class RuleTests(WorkApi):
    def test_preview_then_write_then_undo(self):
        checks = {c["id"]: c for c in self.get(V + "/rules?b=Haus")["checks"]}
        self.assertFalse(checks["wegweiser"]["ok"] or checks["themen"]["ok"])
        before = self.text("Haus/AGENTS.md")
        shown = self.post(V + "/rules/preview", {"brain": "Haus", "fix": ["themen", "wegweiser"]})
        self.assertEqual([(f["path"], f["new"]) for f in shown["files"]], [("Haus/AGENTS.md", False), ("CLAUDE.md", True)])
        self.assertEqual(self.text("Haus/AGENTS.md"), before, "erst zeigen, dann schreiben")
        res = self.post(V + "/rules/write", {"id": shown["id"]})
        checks = {c["id"]: c["ok"] for c in self.get(V + "/rules?b=Haus")["checks"]}
        self.assertTrue(checks["wegweiser"] and checks["themen"])
        back = self.post(V + "/undo", {"backup": res["backup"], "files": {"Haus/AGENTS.md": self.fp("Haus/AGENTS.md")}})
        self.assertEqual(back["zurueck"], ["Haus/AGENTS.md"])
        self.assertEqual(self.text("Haus/AGENTS.md"), before)

    def test_own_rule(self):
        shown = self.post(V + "/rules/preview", {"brain": "Haus", "change": {"add": "Preise immer mit Datum."}})
        self.post(V + "/rules/write", {"id": shown["id"]})
        self.assertIn("Preise immer mit Datum.", self.text("Haus/AGENTS.md"))

    def test_nothing_to_change(self):
        self.assertIn("nichts zu ändern", self.refused(400, "POST", V + "/rules/preview", {"brain": "Haus", "fix": ["claude"]}))
        self.refused(400, "POST", V + "/rules/preview", {"brain": "Haus"})
        self.refused(410, "POST", V + "/rules/write", {"id": "weg"})

    def test_whole_folder_has_no_rules(self):
        self.refused(404, "GET", V + "/rules?b=" + quote("*"))

    def test_undo_leaves_what_was_changed_since(self):
        shown = self.post(V + "/rules/preview", {"brain": "Haus", "change": {"add": "Preise immer mit Datum."}})
        res = self.post(V + "/rules/write", {"id": shown["id"]})
        self.write("Haus/AGENTS.md", "# Von Hand\n")
        back = self.post(V + "/undo", {"backup": res["backup"], "files": {"Haus/AGENTS.md": res["files"][0]["fp"]}})
        self.assertEqual((back["zurueck"], back["geblieben"][0]["seite"]), ([], "Haus/AGENTS.md"))
        self.assertEqual(self.text("Haus/AGENTS.md"), "# Von Hand\n")


class NewBrainTests(WorkApi):
    def test_inside_a_folder_with_weekly_run(self):
        shown = self.post("/api/brains/preview", {"vault": "ablage", "folder": "", "name": "Werkstatt", "purpose": "Holz.",
                                                  "areas": ["Maschinen"]})
        self.assertTrue(all("Werkstatt" in f["path"] or f["path"] == "CLAUDE.md" for f in shown["files"]))
        self.assertFalse((self.root / "Werkstatt").exists())
        res = self.post("/api/brains", {"id": shown["id"]})
        self.assertEqual((res["vault"], res["brain"]), ("ablage", "Werkstatt"))
        self.assertIn("Werkstatt", [b["id"] for b in self.get("/api/app")["vaults"][0]["brains"]])
        self.assertTrue(pflege.plan(self.home, "ablage", "Werkstatt", self.clock())["an"])

    def test_new_folder_without_weekly_run(self):
        shown = self.post("/api/brains/preview", {"path": str(self.root.parent), "name": "Reisen"})
        res = self.post("/api/brains", {"id": shown["id"], "weekly": False})
        self.assertEqual((res["vault"], res["brain"]), ("reisen", ""))
        self.assertTrue((self.root.parent / "Reisen/wiki/start.md").is_file())
        self.assertFalse(pflege.plan(self.home, "reisen", "", self.clock())["an"])
        self.assertEqual(self.get("/api/app")["vaults"][1]["brains"][0]["name"], "Reisen")

    def test_areas_are_sketched_while_typing(self):
        shown = self.post("/api/brains/sketch", {"areas": ["Haus", " Haus ", "Quellen", "Reisen"]})
        self.assertEqual([a["name"] for a in shown["areas"]], ["Haus", "Reisen"])
        self.assertEqual(len(shown["region"]), len(self.get(V + "/brain?b=Haus")["region"]))
        self.refused(400, "POST", "/api/brains/sketch", {"areas": "Haus"})

    def test_nothing_missing(self):
        shown = self.post("/api/brains/preview", {"path": str(self.root.parent), "name": "Reisen"})
        self.post("/api/brains", {"id": shown["id"]})
        again = self.post("/api/brains/preview", {"vault": "reisen", "folder": "", "name": "Reisen"})
        self.assertIn("files", again)
        self.refused(410, "POST", "/api/brains", {"id": shown["id"]})


class InboxTests(WorkApi):
    def test_file_lands_unchanged_in_raw(self):
        res = self.call("PUT", V + "/inbox?b=Haus&name=" + quote("Zählerstand.pdf"), raw=b"%PDF-neu")
        self.assertEqual(res, {"path": "Haus/raw/Zählerstand.pdf", "known": False})
        self.assertEqual((self.root / "Haus/raw/Zählerstand.pdf").read_bytes(), b"%PDF-neu")
        self.assertTrue(self.call("PUT", V + "/inbox?b=Haus&name=anders.pdf", raw=b"%PDF-neu")["known"])
        self.assertIn("leer", self.refused(400, "PUT", V + "/inbox?b=Haus&name=leer.pdf", raw=b""))

    def test_note_and_work(self):
        path = self.post(V + "/inbox/note", {"brain": "Haus", "title": "Idee", "text": "Ein Vordach."})["path"]
        self.assertIn("Ein Vordach.", self.text(path))
        self.script(answer())
        res = self.post(V + "/inbox/work", {"brain": "Haus", "paths": [path]})
        self.assertFalse(res["wartet"])
        self.assertEqual(self.done(res["run"])["kind"], "eingang")
        self.assertIn("- `raw/2030-01-06 Idee.md`", self.orders()[0])

    def test_busy_waits_visibly(self):
        self.start({"hang": True})
        self.assertTrue(self.post(V + "/inbox/work", {"brain": "Haus", "paths": ["Haus/raw/rechnung.pdf"]})["wartet"])
        self.assertEqual(self.get("/api/pulse")["waiting"][0]["count"], 1)

    def test_no_inbox_without_the_drive(self):
        self.unplug()
        self.refused(503, "PUT", V + "/inbox?b=Haus&name=a.pdf", raw=b"x")


class RunTests(WorkApi):
    def test_steps_as_sentences(self):
        run = self.done(self.start({"say": "Ich schaue."}, {"read": "wiki/dach.md"}, {"search": "Ziegel"},
                                   {"write": ["wiki/dach.md", "# Dach\n\nNeu.\n"]}, answer(zusammenfassung="Fertig.")))
        self.assertEqual([s["text"] for s in run["steps"]], [
            "Ich schaue.", "Liest wiki/dach.md", "Sucht „Ziegel“", "Ändert wiki/dach.md", "Fasst das Ergebnis zusammen"])
        self.assertEqual(run["meta"]["ergebnis"]["zusammenfassung"], "Fertig.")
        later = self.get(f"/api/runs/{run['id']}?since={run['next']}")
        self.assertEqual((later["steps"], later["next"]), ([], run["next"]))
        self.assertEqual([r["id"] for r in runs.list_runs(self.home)], [run["id"]])

    def test_waiting_for_the_next_step(self):
        run = self.start({"hang": True})
        seen = self.get(f"/api/runs/{run['id']}")["version"]
        got = []
        t = threading.Thread(target=lambda: got.append(self.get(f"/api/runs/{run['id']}?seen={seen}&wait=20")))
        t.start()
        self.assertEqual(self.post(f"/api/runs/{run['id']}/stop"), {"ok": True})
        t.join(15)
        self.assertGreater(got[0]["version"], seen)
        self.assertEqual(self.done(run)["status"], "cancelled")

    def test_undo(self):
        old = self.text("Haus/wiki/dach.md")
        run = self.done(self.start({"write": ["wiki/dach.md", "# Dach\n\nNeu.\n"]}, {"write": ["wiki/neu.md", "# Neu\n"]}, answer()))
        self.assertEqual(self.post(f"/api/runs/{run['id']}/undo"), {"zurueck": ["Haus/wiki/dach.md", "Haus/wiki/neu.md"], "geblieben": []})
        self.assertEqual(self.text("Haus/wiki/dach.md"), old)
        self.assertFalse((self.root / "Haus/wiki/neu.md").exists())
        self.assertIn("schon zurückgenommen", self.refused(400, "POST", f"/api/runs/{run['id']}/undo"))

    def test_unknown_run(self):
        self.refused(404, "GET", "/api/runs/../../x")
        self.refused(404, "GET", "/api/runs/20300106-090000-aaaaaa")


class CareTests(WorkApi):
    def setUp(self):
        super().setUp()
        make_vault(self.root, {"Haus/wiki/start.md": START, "Haus/wiki/log.md": LOG})
        einlesen.reindex(self.home, "ablage")

    def test_page_of_the_weekly_run(self):
        care = self.get(V + "/care?b=Haus")
        self.assertEqual((care["plan"]["an"], care["run"], care["reachable"]), (False, None, True))
        self.assertEqual(care["questions"], [{"frage": "Gilt der Vertrag noch?", "antworten": ["ja", "nein"]}])
        self.assertEqual([(e["tag"], e["titel"]) for e in care["log"]], [("2030-01-01", "Aufgeräumt")])
        self.assertIn("sources", care["findings"])
        self.assertEqual(care["corrections"], 0)

    def test_after_an_update_from_an_older_version(self):
        """Ein gemerkter Lauf von 0.10.1 darf die Seite „Pflege“ nicht lahmlegen."""
        d = self.home / "laeufe"
        d.mkdir(parents=True, exist_ok=True)
        (d / "20291231-080000-abcdef.json").write_text(json.dumps({
            "id": "20291231-080000-abcdef", "status": "done", "vault": "ablage", "folder_rel": "Haus", "title": "Brain pflegen"}), encoding="utf-8")
        self.assertIsNone(self.get(V + "/care?b=Haus")["run"])

    def test_without_the_drive(self):
        self.unplug()
        care = self.get(V + "/care?b=Haus")
        self.assertEqual((care["reachable"], len(care["questions"]), len(care["log"]), care["findings"]), (False, 1, 1, {}))

    def test_plan_start_and_answer(self):
        plan = self.call("PUT", V + "/care/plan", {"brain": "Haus", "an": True, "tag": 5, "zeit": "07:00"})
        self.assertEqual((plan["an"], plan["naechster"]), (True, "2030-01-12T07:00:00"))
        self.refused(400, "PUT", V + "/care/plan", {"brain": "Haus", "tag": 9})
        self.script(answer())
        run = self.done(self.post(V + "/care/start", {"brain": "Haus"}))
        self.assertEqual((run["kind"], run["status"]), ("pflege", "done"))
        self.assertEqual(self.get(V + "/care?b=Haus")["run"]["id"], run["id"])
        run = self.done(self.post(V + "/care/answer", {"brain": "Haus", "frage": "Gilt der Vertrag noch?", "antwort": "ja"}))
        self.assertEqual(run["kind"], "antwort")
        self.assertIn("Gilt der Vertrag noch?", self.orders()[1])

    def test_fresh_reading_before_the_run(self):
        make_vault(self.root, {"Haus/raw/ganz-neu.pdf": b"%PDF"})
        self.script(answer())
        self.done(self.post(V + "/care/start", {"brain": "Haus"}))
        self.assertIn("raw/ganz-neu.pdf", self.orders()[0])

    def test_hidden_findings_stay_hidden(self):
        item = self.get(V + "/care?b=Haus")["findings"]["sources"]["items"][0]
        state.save(self.home, {"care_hidden": {"ablage": [item["hide"]]}})
        self.assertEqual(self.get(V + "/care?b=Haus")["findings"]["sources"]["count"], 0)

    def test_busy_is_said_at_once(self):
        self.start({"hang": True})
        self.assertIn("Claude arbeitet gerade", self.refused(409, "POST", V + "/care/start", {"brain": "Haus"}))


class QuestionTests(WorkApi):
    def ask(self, question="Welche Ziegel?", *steps, device="", **body):
        self.script(*(steps or ({"read": "wiki/dach.md"}, {"say": "Neue, siehe [[dach]]."})))
        run = self.post(V + "/questions", {"brain": "Haus", "question": question, **body}, device=device)
        return run["id"]

    def wait(self, qid):
        runs.wait(qid, 10)
        return self.get("/api/questions/" + qid)

    def test_answer_with_its_pages(self):
        q = self.wait(self.ask(device="g1"))
        self.assertEqual((q["status"], q["frage"], q["brain"]), ("done", "Welche Ziegel?", "Haus"))
        self.assertIn('data-note="Haus/wiki/dach">Das Dach</a>', q["html"], "Verweise zeigen den Titel, nicht den Dateinamen")
        self.assertEqual((q["read"], q["cited"]), (["Haus/wiki/dach"], ["Haus/wiki/dach"]))
        rows = self.get(V + "/questions?b=Haus", device="g1")
        self.assertEqual([(r["id"], r["frage"], r["start"]) for r in rows], [(q["id"], "Welche Ziegel?", "Neue, siehe Das Dach.")])
        runs._runs.clear()
        for f in (self.home / "runs").glob(q["id"] + "*"):
            f.unlink()
        self.assertEqual(self.get("/api/questions/" + q["id"])["html"], q["html"], "auch wenn das Protokoll weg ist")

    def test_answer_while_it_is_written(self):
        long = "Wie viele Ziegel liegen auf dem Dach und wer hat sie bezahlt? " * 5
        qid = self.ask(long, {"read": "wiki/dach.md"}, {"say_part": "Es sind **neue"}, {"hang": True})
        q = self.get("/api/questions/" + qid)
        while not q["html"]:
            q = self.get(f"/api/questions/{qid}?seen={q['version']}&wait=20")
        self.assertEqual((q["status"], q["frage"], q["read"]), ("running", long.strip(), ["Haus/wiki/dach"]))
        self.assertIn("Es sind", q["html"])
        self.post(f"/api/questions/{qid}/stop", device="g1")
        self.assertEqual(self.wait(qid)["status"], "cancelled")

    def test_problem_is_shown_with_the_question(self):
        q = self.wait(self.ask("Was?", {"fail": ["success", "Not logged in · Please run /login"]}))
        self.assertEqual((q["status"], q["frage"], q["reason"]), ("error", "Was?", "login"))
        self.assertIn("nicht angemeldet", q["error"])

    def test_follow_up_adopt_and_remove(self):
        first = self.wait(self.ask())
        second = self.wait(self.ask("Und die Rinne?", previous=first["id"]))
        self.assertEqual(second["nach"], first["id"])
        self.script(answer())
        run = self.done(self.post(f"/api/questions/{first['id']}/adopt"))
        self.assertEqual(run["kind"], "uebernehmen")
        self.assertEqual(self.get("/api/questions/" + first["id"])["uebernommen"], run["id"])
        self.call("DELETE", "/api/questions/" + second["id"])
        self.assertEqual([r["id"] for r in self.get(V + "/questions?b=Haus")], [first["id"]])

    def test_only_questions_can_be_seen_and_stopped_here(self):
        run = self.start({"hang": True})
        self.refused(404, "GET", "/api/questions/" + run["id"], device="g1")
        self.refused(404, "POST", f"/api/questions/{run['id']}/stop", device="g1")
        self.assertEqual(self.get(f"/api/runs/{run['id']}")["status"], "running")


class CorrectionTests(WorkApi):
    PAGE = "Haus/wiki/dach"

    def add(self, text="Es sind Schiefer.", quote="Ziegel"):
        n = self.get(f"{V}/note?id={self.PAGE}")
        return self.post(V + "/corrections", {"id": self.PAGE, "text": text, "quote": quote, "fp": n["corrections"]["fp"]})

    def propose(self, kids, **kw):
        out = {"aenderungen": [{"von_zeile": 10, "bis_zeile": 10, "text": "Der Schiefer ist neu. Siehe [[ofen]]."}], "erledigt": kids,
               "nicht_umgesetzt": [], "hinweis": ""}
        FakeEnv(self, FAKE_CLAUDE_MODE="json", FAKE_CLAUDE_OUTPUT=json.dumps(out))
        return self.post(V + "/corrections/propose", {"id": self.PAGE, "kids": kids, **kw})

    def test_report_change_and_list(self):
        got = self.add()
        kid = got["comments"][0]["id"]
        got = self.call("PATCH", f"{V}/corrections/{kid}", {"id": self.PAGE, "fp": got["fp"], "text": "Es ist Schiefer."})
        self.assertEqual(got["comments"][0]["text"], "Es ist Schiefer.")
        rows = self.get(V + "/corrections?b=Haus")
        self.assertEqual([(g["id"], g["title"], g["missing"]) for g in rows["groups"]], [(self.PAGE, "Das Dach", False)])
        self.call("PATCH", f"{V}/corrections/{kid}", {"id": self.PAGE, "fp": got["fp"], "status": "verworfen"})
        self.assertEqual(self.get(V + "/corrections?b=Haus")["groups"], [])
        self.refused(400, "PATCH", f"{V}/corrections/nix", {"id": self.PAGE, "fp": ""})

    def test_other_brains_have_their_own_list(self):
        self.add()
        make_vault(self.root, {"Garten/AGENTS.md": "# Garten\n"})
        einlesen.reindex(self.home, "ablage")
        self.assertEqual(self.get(V + "/corrections?b=Garten")["groups"], [])
        self.assertEqual(self.get(V + "/care?b=Garten")["corrections"], 0)
        self.assertEqual(self.get(V + "/care?b=Haus")["corrections"], 1)

    def test_show_now_accept_and_undo(self):
        kid = self.add()["comments"][0]["id"]
        old = self.text(self.PAGE + ".md")
        shown = self.propose([kid], extra="Nur diesen Satz.")
        self.assertTrue(shown["diff"])
        self.assertEqual(self.text(self.PAGE + ".md"), old)
        self.assertIn("Nur diesen Satz.", self.orders()[-1])
        res = self.post(V + "/corrections/accept", {"id": shown["id"]})
        self.assertIn("Der Schiefer ist neu.", self.text(self.PAGE + ".md"))
        self.assertEqual(res["done"], [kid])
        self.post(V + "/undo", {"backup": res["backup"], "files": {res["path"]: res["fp"]}, "corrections": {res["path"]: res["done"]}})
        self.assertEqual(self.text(self.PAGE + ".md"), old)
        self.assertEqual(self.get(V + "/corrections?b=Haus")["open"], 1)

    def test_page_is_gone(self):
        self.add()
        (self.root / (self.PAGE + ".md")).unlink()
        einlesen.reindex(self.home, "ablage")
        group = self.get(V + "/corrections?b=Haus")["groups"][0]
        self.assertEqual((group["missing"], group["id"]), (True, ""))
        self.assertEqual(len(self.post(V + "/corrections/dismiss", {"path": group["note"]})["ids"]), 1)
        self.assertEqual(self.get(V + "/corrections?b=Haus")["open"], 0)

    def test_dismiss_only_when_the_page_is_gone(self):
        self.add()
        self.refused(409, "POST", V + "/corrections/dismiss", {"path": self.PAGE + ".md"})

    def test_stop_a_proposal(self):
        kid = self.add()["comments"][0]["id"]
        FakeEnv(self, FAKE_CLAUDE_MODE="hang")
        failed = []

        def ask():
            failed.append(self.refused(502, "POST", V + "/corrections/propose", {"id": self.PAGE, "kids": [kid], "job": "auftrag-1"}))
        t = threading.Thread(target=ask)
        t.start()
        while not self.post("/api/jobs/auftrag-1/stop")["stopped"]:
            t.join(0.02)
        t.join(15)
        self.assertEqual(failed, ["Claude Code wurde abgebrochen."])


LIMIT = "You've hit your 5-hour limit · resets 3:01am (UTC)"      # so sagt es das echte Claude Code


class TakeOverTests(WorkApi):
    """Das Kontingent von Claude ist leer. Mit beiden Abos lässt der Mensch ChatGPT weitermachen."""
    def setUp(self):
        super().setUp()
        FakeEnv(self, THEBRAIN_CODEX=make_fake(self.home.parent), FAKE_CODEX_LOG=str(self.log))
        (codex.own_home(self.home) / "auth.json").write_text("{}", encoding="utf-8")
        settings.save(self.home, {"ki_ask": "claude"})
        self.script({"fail": ["success", LIMIT]})
        self.chatgpt(answer())

    def chatgpt(self, *steps):
        FakeEnv(self, FAKE_CODEX_SCRIPT=json.dumps(list(steps)))

    def test_a_weekly_run(self):
        first = self.done(self.post(V + "/care/start", {"brain": "Haus"}))
        self.assertEqual((first["reason"], first["hilfe"]), ("limit", "chatgpt"))
        self.assertEqual(self.get(V + "/care?b=Haus")["run"]["hilfe"], "chatgpt", "so wartet das Angebot auch auf der Seite Pflege")
        self.clock.forward(minutes=1)
        second = self.done(self.post(f"/api/runs/{first['id']}/takeover"))
        self.assertEqual((second["kind"], second["status"], second["ki"], second["hilfe"]), ("pflege", "done", "chatgpt", ""))
        self.assertEqual(self.get(V + "/care?b=Haus")["run"]["id"], second["id"])
        self.refused(409, "POST", f"/api/runs/{second['id']}/takeover")

    def test_done_is_done(self):
        """Wer auf eine alte Seite zurückblättert, startet dieselbe Arbeit nicht noch einmal. Ist auch die andere gescheitert, etwa an
        der Anmeldung, bleibt das Angebot."""
        first = self.done(self.post(V + "/care/start", {"brain": "Haus"}))
        offered = lambda: self.get(f"/api/runs/{first['id']}")["hilfe"]
        self.chatgpt({"fail": "Not logged in"})
        self.assertEqual(self.done(self.post(f"/api/runs/{first['id']}/takeover"))["reason"], "login")
        self.assertEqual(offered(), "chatgpt")
        self.chatgpt(answer())
        self.assertEqual(self.done(self.post(f"/api/runs/{first['id']}/takeover"))["status"], "done")
        self.assertEqual(offered(), "")
        self.refused(409, "POST", f"/api/runs/{first['id']}/takeover")

        qid = self.post(V + "/questions", {"brain": "Haus", "question": "Welche Ziegel?"})["id"]
        runs.wait(qid, 10)
        self.chatgpt({"say": "Neue."})
        runs.wait(self.post(f"/api/questions/{qid}/takeover")["id"], 10)
        self.assertEqual(self.get("/api/questions/" + qid)["hilfe"], "")
        self.refused(409, "POST", f"/api/questions/{qid}/takeover")

    def test_an_older_answer_no_longer_counts(self):
        said = lambda question, text: self.done(self.post(V + "/care/answer", {"brain": "Haus", "frage": question, "antwort": text}))
        old, other = said("Gilt der Vertrag?", "Bis Mai."), said("Wer streicht?", "Ich.")
        self.script(answer())
        self.clock.forward(minutes=1)
        self.assertEqual(said("Gilt der Vertrag?", "Bis Juni.")["status"], "done")
        self.refused(409, "POST", f"/api/runs/{old['id']}/takeover")
        self.assertEqual(self.get(f"/api/runs/{other['id']}")["hilfe"], "chatgpt", "eine andere Frage")

    def test_runs_from_before_do_not_say_what_to_do(self):
        """Läufe aus 1.4.0 nennen ihre Dateien und Antworten nicht. Dann ginge das Falsche an den anderen Anbieter."""
        for wanted in (lambda: self.post(V + "/inbox/work", {"brain": "Haus", "paths": ["Haus/raw/notiz.md"]})["run"],
                       lambda: self.post(V + "/care/answer", {"brain": "Haus", "frage": "Gilt der Vertrag?", "antwort": "Bis Mai."})):
            run = self.done(wanted())
            self.assertEqual(run["hilfe"], "chatgpt")
            runs.set_meta(self.home, run["id"], dateien=None, antwort=None)
            self.assertEqual(self.get(f"/api/runs/{run['id']}")["hilfe"], "")
            self.refused(409, "POST", f"/api/runs/{run['id']}/takeover")

    def test_what_was_left_undone_waits_under_care(self):
        """Neues und Antworten bleiben am Limit liegen. Das Angebot steht auf der Seite Pflege, bis es jemand getan hat."""
        start = self.root / "Haus/wiki/start.md"
        start.write_text(START + "- Wer streicht?\n", encoding="utf-8")
        einlesen.reindex(self.home, "ablage")
        offers = lambda: [(r["kind"], r["meta"].get("antwort", ""), r["hilfe"]) for r in self.get(V + "/care?b=Haus")["offers"]]
        self.assertEqual(offers(), [])
        said = lambda question, text: self.done(self.post(V + "/care/answer", {"brain": "Haus", "frage": question, "antwort": text}))
        self.done(self.post(V + "/inbox/work", {"brain": "Haus", "paths": ["Haus/raw/notiz.md"]})["run"])
        for question, text in (("Gilt der Vertrag noch?", "Bis Mai."), ("Wer streicht?", "Ich."), ("Gilt der Vertrag noch?", "Bis Juni."), ("Schon weg?", "Ja.")):
            self.clock.forward(minutes=1)
            last = said(question, text)
        self.assertEqual(offers(), [("antwort", "Bis Juni.", "chatgpt"), ("antwort", "Ich.", "chatgpt"), ("eingang", "", "chatgpt")],
                         "je Frage nur die neueste, und keine, die auf der Startseite nicht mehr steht")
        self.clock.forward(minutes=1)
        self.done(self.post(f"/api/runs/{self.get(V + '/care?b=Haus')['offers'][0]['id']}/takeover"))
        self.assertEqual([kind for kind, *_ in offers()], ["antwort", "eingang"])
        self.script(answer())
        self.clock.forward(minutes=1)
        self.done(self.post(V + "/inbox/work", {"brain": "Haus", "paths": ["Haus/raw/notiz.md", "Haus/raw/neu.txt"]})["run"])
        self.assertEqual([kind for kind, *_ in offers()], ["antwort"], "Claude hat es inzwischen selbst eingearbeitet")

    def test_the_next_question_is_a_new_decision(self):
        """ChatGPT war nur eingesprungen. Die Nachfrage geht wieder an Claude, außer der Mensch will noch einmal ChatGPT."""
        first = self.post(V + "/questions", {"brain": "Haus", "question": "Welche Ziegel?"}, device="g1")["id"]
        runs.wait(first, 10)
        self.chatgpt({"say": "Neue."})
        second = self.post(f"/api/questions/{first}/takeover", device="g1")["id"]
        runs.wait(second, 10)
        self.assertEqual((self.get("/api/questions/" + second, device="g1")["statt"], self.get("/api/questions/" + second)["ki"]), ("claude", "chatgpt"))

        def follow(**more):
            qid = self.post(V + "/questions", {"brain": "Haus", "question": "Und wann?", "previous": second, **more}, device="g1")["id"]
            runs.wait(qid, 10)
            return self.get("/api/questions/" + qid, device="g1")
        q = follow()
        self.assertEqual((q["ki"], q["statt"], q["reason"], q["hilfe"]), ("claude", "", "limit", "chatgpt"))
        q = follow(stay=True)
        self.assertEqual((q["ki"], q["statt"], q["status"]), ("chatgpt", "claude", "done"))
        settings.save(self.home, {"ki_ask": "chatgpt"})
        self.assertEqual([follow(stay=stay)["statt"] for stay in (True, False)], ["", ""], "jetzt ist ChatGPT ohnehin für Fragen da")
        settings.save(self.home, {"ki_ask": ""})
        self.assertEqual(follow(stay=True)["ki"], "claude", "ChatGPT ist nicht mehr eingerichtet")

    def test_new_things_and_an_answer(self):
        path = "Haus/raw/notiz.md"
        for wanted, told in ((lambda: self.post(V + "/inbox/work", {"brain": "Haus", "paths": [path]})["run"], "raw/notiz.md"),
                             (lambda: self.post(V + "/care/answer", {"brain": "Haus", "frage": "Gilt der Vertrag?", "antwort": "Bis Mai."}), "Bis Mai.")):
            first = self.done(wanted())
            second = self.done(self.post(f"/api/runs/{first['id']}/takeover"))
            self.assertEqual((second["kind"], second["status"], second["ki"]), (first["kind"], "done", "chatgpt"))
            self.assertIn(told, self.orders()[-1])

    def test_a_question_and_its_answer(self):
        qid = self.post(V + "/questions", {"brain": "Haus", "question": "Welche Ziegel?"}, device="g1")["id"]
        runs.wait(qid, 10)
        q = self.get("/api/questions/" + qid, device="g1")
        self.assertEqual((q["reason"], q["hilfe"], q["ki"]), ("limit", "chatgpt", "claude"))
        self.chatgpt({"say": "Neue, siehe [[dach]]."})
        second = self.post(f"/api/questions/{qid}/takeover", device="g1")["id"]
        runs.wait(second, 10)
        q = self.get("/api/questions/" + second, device="g1")
        self.assertEqual((q["status"], q["frage"], q["ki"], q["hilfe"]), ("done", "Welche Ziegel?", "chatgpt", ""))
        self.chatgpt(answer())
        first = self.done(self.post(f"/api/questions/{second}/adopt"))
        self.assertEqual((first["ki"], first["hilfe"]), ("claude", "chatgpt"), "übernehmen ist wieder Arbeit im Brain")
        run = self.done(self.post(f"/api/runs/{first['id']}/takeover"))
        self.assertEqual((run["kind"], run["ki"], run["status"]), ("uebernehmen", "chatgpt", "done"))
        self.assertEqual(self.get("/api/questions/" + second)["uebernommen"], run["id"])

    def test_devices_only_take_over_questions(self):
        first = self.done(self.post(V + "/care/start", {"brain": "Haus"}))
        self.refused(403, "POST", f"/api/runs/{first['id']}/takeover", device="g1")
        self.refused(404, "POST", f"/api/questions/{first['id']}/takeover", device="g1")

    def test_with_one_subscription_nobody_steps_in(self):
        settings.save(self.home, {"ki_ask": ""})
        first = self.done(self.post(V + "/care/start", {"brain": "Haus"}))
        self.assertEqual((first["reason"], first["hilfe"]), ("limit", ""))
        self.refused(409, "POST", f"/api/runs/{first['id']}/takeover")

    def test_a_proposal(self):
        page = "Haus/wiki/dach"
        n = self.get(f"{V}/note?id={page}")
        kid = self.post(V + "/corrections", {"id": page, "text": "Es sind Schiefer.", "quote": "Ziegel", "fp": n["corrections"]["fp"]})["comments"][0]["id"]
        FakeEnv(self, FAKE_CLAUDE_MODE="error", FAKE_CLAUDE_ERROR=LIMIT)
        body = {"id": page, "kids": [kid]}

        def problem(**more):
            with self.assertRaises(api.ApiError) as caught:
                self.post(V + "/corrections/propose", {**body, **more})
            return caught.exception.status, caught.exception.more.get("hilfe")
        self.assertEqual(problem(), (502, "chatgpt"))
        self.assertEqual(problem(helper="claude"), (409, None), "Claude springt nicht für sich selbst ein")
        self.chatgpt({"fail": "You've hit your usage limit."})
        self.assertEqual(problem(helper="chatgpt"), (502, ""), "beide sind leer")
        self.chatgpt({"answer": {"aenderungen": [], "erledigt": [], "nicht_umgesetzt": [], "hinweis": "Passt schon."}})
        self.assertEqual(self.post(V + "/corrections/propose", {**body, "helper": "chatgpt"})["hinweis"], "Passt schon.")
        settings.save(self.home, {"ki_ask": ""})
        self.assertEqual(problem(), (502, ""))


if __name__ == "__main__":
    unittest.main()
