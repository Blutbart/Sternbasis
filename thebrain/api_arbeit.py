"""Schnittstelle, zweiter Teil: alles, was im Brain etwas ändert oder die KI arbeiten lässt.

Regeln, Neues Brain, Eingang, Läufe, Pflege, Fragen und Korrekturen. Geschrieben wird immer erst nach einer Vorschau
oder einem ausdrücklichen Auftrag, und vorher legt der Kern eine Sicherung an.
"""
import json
import re
import threading
from pathlib import Path

from . import (arbeit, backup, brains, care, comments, einarbeiten, einlesen, eingang, frage, ki, neu, pflege, prozess, revise,
               rules, runs, settings, state, vaultwrite, vorschlag)
from .api import ApiError, Call, db_of, page_file, read_page, read_text, route
from .auszug import plain_start
from .render import render_markdown
from .store import list_notes, outlinks

WAIT_MAX = 25          # Sekunden, die eine Anfrage auf Neues wartet
PROPOSE_TIMEOUT = 180
NOBODY = "Hier kann gerade keine andere KI einspringen."


def again(c: Call):
    """Nach einem Lauf sofort neu einlesen, bevor er als fertig gilt."""
    return lambda vid: einlesen.reindex(c.home, vid)


# --- Regeln ---------------------------------------------------------------------------------------------------------
def _brains(c: Call, vid: str) -> list:
    return [{"rel": b["id"], "name": b["name"], "purpose": b["purpose"]}
            for b in brains.load(c.home, vid)["list"] if b["kind"] == "brain"]


@route("GET", "/api/v/{vid}/rules")
def rules_view(c: Call) -> dict:
    v = c.vault()
    return rules.check(c.root(v), c.brain(v), _brains(c, v.id))


@route("POST", "/api/v/{vid}/rules/preview")
def rules_preview(c: Call) -> dict:
    """Body: {"brain", "fix": [Punkte aus rules_view]} oder {"brain", "change": eine Änderung von Hand}."""
    v = c.vault()
    root, brain = c.root(v), c.brain(v)
    if "change" in c.body:
        changes = rules.edit(root, brain, c.body["change"])
    else:
        areas = [a["name"] for a in brains.load(c.home, v.id)["views"][brain]["areas"]]
        needed = {x["id"] for x in rules.check(root, brain, _brains(c, v.id))["checks"] if x["fix"]}
        changes = rules.fixes(root, brain, needed & set(c.texts("fix")), _brains(c, v.id), v.name,
                              c.clock().date().isoformat(), areas)
    if not changes:
        raise ValueError("Es gibt nichts zu ändern.")
    pid = vorschlag.remember(v.id, changes, "vor: Regeln ändern", c.clock())
    return {"id": pid, "files": vorschlag.show(root, changes)}


@route("POST", "/api/v/{vid}/rules/write")
def rules_write(c: Call) -> dict:
    v = c.vault()
    res = vorschlag.accept(c.home, v.id, c.root(v), c.text("id"), c.clock)
    c.services.read_again(c.home, v.id)
    return {"backup": res["backup"], "files": res["files"]}


@route("POST", "/api/v/{vid}/undo")
def undo_write(c: Call) -> dict:
    """Nimmt eine kleine Änderung zurück. Body: {"backup", "files": {Pfad: Fingerabdruck nach dem Schreiben},
    "corrections"?: {Pfad: [Kennungen, die wieder offen werden]}}."""
    v = c.vault()
    root, files, kids = c.root(v), c.body.get("files"), c.body.get("corrections") or {}
    if not isinstance(files, dict) or not files or not isinstance(kids, dict):
        raise ApiError(400, "Ungültige Anfrage.")
    back, stayed = [], []
    for rel, fp in files.items():
        try:
            backup.undo(c.home, v.id, c.text("backup"), root, rel, fp, c.clock)
        except (vaultwrite.WriteConflict, LookupError) as e:
            stayed.append({"seite": rel, "grund": str(e.args[0])})
        else:
            back.append(rel)
            if isinstance(kids.get(rel), list):
                comments.reopen(root, v.comment_dir, rel, [k for k in kids[rel] if isinstance(k, str)])
    c.services.read_again(c.home, v.id)
    return {"zurueck": back, "geblieben": stayed}


# --- Neues Brain ------------------------------------------------------------------------------------------------------
@route("POST", "/api/brains/preview")
def brain_preview(c: Call) -> dict:
    vid = c.body.get("vault")
    known = _brains(c, vid) if isinstance(vid, str) and vid else []
    return neu.preview(c.home, c.body, known, c.clock().date(), c.clock)


@route("POST", "/api/brains/sketch")
def brain_sketch(c: Call) -> dict:
    """So teilen sich die Bereiche auf, während man sie eintippt. Es wird nichts gemerkt."""
    return brains.sketch(neu.check_areas(c.body.get("areas")))


@route("POST", "/api/brains")
def brain_create(c: Call) -> dict:
    """Body: {"id" der Vorschau, "weekly"?: Wochenlauf einschalten (Standard: ja)}."""
    res = neu.create(c.home, c.text("id"), c.clock)
    if c.body.get("weekly", True):
        pflege.save_plan(c.home, res["vault"], res["rel"], {"an": True}, c.clock())
    c.services.read_again(c.home, res["vault"])
    return {"vault": res["vault"], "brain": res["rel"], "folder": res["folder"], "files": res["files"]}


# --- Neues hineingeben --------------------------------------------------------------------------------------------------
@route("PUT", "/api/v/{vid}/inbox", raw=eingang.SIZE_MAX)
def inbox_file(c: Call) -> dict:
    """Legt eine Datei unverändert in raw/ ab. Der Rumpf ist die Datei, ihr Name steht in „name“."""
    v = c.vault()
    res = eingang.put_file(c.root(v), c.brain(v), c.q("name"), c.raw)
    c.services.read_again(c.home, v.id)
    return res


@route("POST", "/api/v/{vid}/inbox/note")
def inbox_note(c: Call) -> dict:
    v = c.vault()
    res = eingang.put_note(c.root(v), c.brain(v), c.text("title", True), c.text("text"), c.clock().date())
    c.services.read_again(c.home, v.id)
    return res


@route("POST", "/api/v/{vid}/inbox/work")
def inbox_work(c: Call) -> dict:
    """Body: {"brain", "paths"?}. Ohne Pfade kommt alles dran, was noch keine Seite nennt."""
    v = c.vault()
    c.root(v)
    return einarbeiten.request(c.home, c.clock, v, c.brain(v), c.texts("paths", True), reindex=again(c))


# --- Läufe ----------------------------------------------------------------------------------------------------------------
def _status(c: Call, run_id: str) -> dict:
    """Stand eines Laufs. hilfe: Kennung der KI, die ihn übernehmen könnte, siehe runs.helper. Mit „wait“ kommt die Antwort erst, wenn sich seit Version „seen“ etwas getan hat."""
    run = runs.status(c.home, run_id, c.number("since"), c.number("seen") if c.q("seen") else None, min(c.number("wait"), WAIT_MAX))
    events = run.pop("events")
    run["steps"] = [{"n": e["n"], "kind": e["kind"], "text": e["text"] if e["kind"] in ("text", "note") else runs.step([e])}
                    for e in events if e["kind"] in ("text", "note", "tool")]
    return {**run, "hilfe": runs.helper(c.home, run)}


@route("GET", "/api/runs/{id}")
def run_view(c: Call) -> dict:
    return _status(c, c.args["id"])


@route("POST", "/api/runs/{id}/stop")
def run_stop(c: Call) -> dict:
    runs.get(c.home, c.args["id"])
    return {"ok": runs.cancel(c.args["id"])}


def _helper(c: Call, run: dict) -> str:
    helper = runs.helper(c.home, run)
    if not helper:
        raise ApiError(409, NOBODY)
    return helper


@route("POST", "/api/runs/{id}/takeover")
def run_takeover(c: Call) -> dict:
    """„Mit ChatGPT weitermachen“: Das Kontingent der einen KI war leer, und der Mensch lässt die andere dieselbe Arbeit tun. Sie fängt
    von vorn an und findet dabei vor, was schon geändert ist."""
    run = runs.status(c.home, c.args["id"])
    helper, brain, meta = _helper(c, run), run["brain"], run["meta"]
    c.args["vid"] = run["vault"]
    v = c.vault()
    c.root(v)
    if run["kind"] == "pflege":
        new = start_care(c.home, c.clock, v, brain, helper)
    elif run["kind"] == "eingang":
        new = einarbeiten.request(c.home, c.clock, v, brain, meta["dateien"], reindex=again(c), helper=helper)["run"]
    elif run["kind"] == "antwort":
        new = einarbeiten.reply(c.home, c.clock, v, brain, meta["frage"], meta["antwort"], reindex=again(c), helper=helper)
    else:
        new = frage.adopt(c.home, c.clock, v, meta["frage"], reindex=again(c), helper=helper)
    runs.set_meta(c.home, run["id"], weiter=new["id"])
    return new


@route("POST", "/api/runs/{id}/undo")
def run_undo(c: Call) -> dict:
    c.args["vid"] = runs.status(c.home, c.args["id"])["vault"]
    v = c.vault()
    c.root(v)
    return arbeit.undo(c.home, c.clock, v, c.args["id"], c.services.trash, reindex=again(c))


# --- Pflege ---------------------------------------------------------------------------------------------------------------
def _page_text(c: Call, v, brain: str, name: str) -> str:
    try:
        return read_page(c, v, f"{brain}/wiki/{name}" if brain else f"wiki/{name}")[0].body
    except ApiError:
        return ""


def _open_corrections(c: Call, v, brain: str, root: Path, status: str = "offen") -> dict:
    """Korrekturen in diesem Brain, nach Seite. id ist leer, wenn es die Seite nicht mehr gibt."""
    rels = [b["rel"] for b in _brains(c, v.id)]
    titles = {n["id"]: n["title"] for n in list_notes(db_of(c.home, v.id))}
    found = comments.list_all(root, v.comment_dir, status, lambda rel: read_text(root, rel))
    groups = []
    for g in found["groups"]:
        if brain == brains.FOLDER or brains.owner(rels, g["note"]) == brain:
            nid = g["note"].removesuffix(".md")
            here = nid in titles and not g["missing"]
            groups.append({**g, "id": nid if here else "", "title": titles.get(nid, nid.rpartition("/")[2])})
    return {"groups": groups, "open": sum(c["status"] == "offen" for g in groups for c in g["comments"])}


@route("GET", "/api/v/{vid}/care")
def care_view(c: Call) -> dict:
    """Alles für die Seite „Pflege“. Ohne den Ordner fehlen nur Auffälligkeiten und Korrekturen."""
    v = c.vault()
    brain, here = c.brain(v), einlesen.reachable(v.path)
    run = pflege.last_run(c.home, v.id, brain)
    asked = pflege.questions(_page_text(c, v, brain, "start"))
    out = {"plan": pflege.plan(c.home, v.id, brain, c.clock()), "run": run and {**run, "hilfe": runs.helper(c.home, run)}, "reachable": here,
           "offers": pflege.offers(c.home, v.id, brain, {q["frage"] for q in asked}), "questions": asked,
           "log": pflege.log_entries(_page_text(c, v, brain, "log")), "findings": {}, "corrections": 0}
    if here:
        try:
            graph = json.loads((Path(c.home) / "vaults" / v.id / "graph.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            graph = {}
        hidden = state.load(c.home)["care_hidden"].get(v.id, [])
        out["findings"] = care.findings(db_of(c.home, v.id), graph, brains.load(c.home, v.id)["views"][brain], v.path,
                                        c.clock().date(), hidden)
        out["corrections"] = _open_corrections(c, v, brain, Path(v.path))["open"]
    return out


@route("PUT", "/api/v/{vid}/care/plan")
def care_plan(c: Call) -> dict:
    v = c.vault()
    changes = {k: x for k, x in c.body.items() if k != "brain"}
    return pflege.save_plan(c.home, v.id, c.brain(v), changes, c.clock())


@route("POST", "/api/v/{vid}/care/start")
def care_start(c: Call) -> dict:
    v = c.vault()
    c.root(v)
    brain = c.brain(v)
    return start_care(c.home, c.clock, v, brain)


def start_care(home, clock, v, brain: str, helper: str = "") -> dict:
    """Liest vorher neu ein, damit der Auftrag den heutigen Stand nennt. helper: siehe arbeit.start."""
    if runs.busy("arbeit"):
        raise runs.RunBusy(f"{runs.worker(home)} arbeitet gerade an etwas anderem. Bitte warten oder den Lauf abbrechen.")
    einlesen.reindex(home, v.id)
    return pflege.start(home, clock, v, brain, reindex=lambda vid: einlesen.reindex(home, vid), helper=helper)


@route("POST", "/api/v/{vid}/care/answer")
def care_answer(c: Call) -> dict:
    """Antwort auf eine Frage der Startseite. Body: {"brain", "frage", "antwort"}."""
    v = c.vault()
    c.root(v)
    return einarbeiten.reply(c.home, c.clock, v, c.brain(v), c.text("frage"), c.text("antwort"), reindex=again(c))


# --- Fragen ----------------------------------------------------------------------------------------------------------------
@route("GET", "/api/v/{vid}/questions", device=True)
def questions_view(c: Call) -> list:
    v = c.vault()
    brain = c.brain(v, whole=True)
    ctx = frage.context(c.home, v.id, brain, c.links(v.id))
    return [{"id": e["id"], "frage": e["frage"], "zeit": e["zeit"], "nach": e["nach"], "uebernommen": e["uebernommen"],
             "start": plain_start(frage.with_titles(e["antwort"], ctx), 160)} for e in frage.load(c.home, v.id, brain)]


@route("POST", "/api/v/{vid}/questions", device=True)
def question_ask(c: Call) -> dict:
    """Body: {"brain", "question", "previous"?: Kennung der Frage davor, "stay"?: siehe frage.ask}."""
    v = c.vault()
    c.root(v)
    run = frage.ask(c.home, c.clock, v, c.brain(v, whole=True), c.text("question"), previous=c.text("previous", True),
                    alone=c.fenced, stay=c.body.get("stay") is True, popen=c.services.popen)
    return {"id": run["id"]}


@route("POST", "/api/questions/{id}/takeover", device=True)
def question_takeover(c: Call) -> dict:
    """„ChatGPT fragen“: dieselbe Frage noch einmal, diesmal an die andere KI."""
    if _question_run(c) is None:
        raise ApiError(404, NO_QUESTION)
    run = runs.status(c.home, c.args["id"])
    c.args["vid"] = run["vault"]
    v = c.vault()
    c.root(v)
    new = frage.ask(c.home, c.clock, v, run["brain"], run["meta"]["frage"], previous=run["meta"]["nach"], alone=c.fenced,
                    helper=_helper(c, run), popen=c.services.popen)
    runs.set_meta(c.home, run["id"], weiter=new["id"])
    return {"id": new["id"]}


NO_QUESTION = "Diese Frage gibt es nicht (mehr)."


def _question_run(c: Call):
    """Der Lauf zu einer Frage oder None. Andere Läufe gibt es hier nicht, auch nicht für Geräte."""
    try:
        run = runs.get(c.home, c.args["id"])
    except LookupError:
        return None
    spec = run.spec if isinstance(run, runs.Run) else run
    return run if spec["kind"] == "frage" and c.sees(spec["vault"], spec["brain"]) else None


@route("GET", "/api/questions/{id}", device=True)
def question_view(c: Call) -> dict:
    """Eine Frage mit Antwort, auch während sie entsteht."""
    status = _status(c, c.args["id"]) if _question_run(c) else None
    try:
        entry = frage.get(c.home, c.args["id"])
        if not c.sees(entry["vault"], entry["brain"]):
            raise LookupError(NO_QUESTION)
    except LookupError:
        if status is None:
            raise
        prefix = f"{status['brain']}/" if status["brain"] not in ("", brains.FOLDER) else ""
        entry = {"id": status["id"], "vault": status["vault"], "brain": status["brain"], "uebernommen": "",
                 "frage": status["meta"].get("frage", status["title"]), "nach": status["meta"].get("nach", ""),
                 "zeit": status["started"], "ki": status.get("ki", ""), "statt": status["meta"].get("statt", ""), "antwort": status["result"] or status["partial"],
                 "gelesen": [prefix + p for p in status["read"]]}
    status = status or {"status": "done", "error": "", "reason": "", "version": 0, "steps": [], "hilfe": ""}
    links = c.links(entry["vault"])
    ctx = frage.context(c.home, entry["vault"], entry["brain"], links)
    ids = lambda paths: [p.removesuffix(".md") for p in paths if p.lower().endswith(".md")]
    return {**{k: entry[k] for k in ("id", "vault", "brain", "frage", "zeit", "nach", "uebernommen")}, "ki": entry.get("ki", ""), "statt": entry.get("statt", ""),
            **{k: status[k] for k in ("status", "error", "reason", "version", "hilfe")},
            "step": next((s["text"] for s in reversed(status["steps"]) if s["kind"] == "tool"), ""),
            "html": render_markdown(entry["antwort"], ctx).html if entry["antwort"] else "", "read": ids(entry["gelesen"]),
            "cited": ids(frage.cited(c.home, entry["vault"], entry["brain"], entry["antwort"], links))}


@route("POST", "/api/questions/{id}/stop", device=True)
def question_stop(c: Call) -> dict:
    if _question_run(c) is None:
        raise ApiError(404, NO_QUESTION)
    return {"ok": runs.cancel(c.args["id"])}


@route("DELETE", "/api/questions/{id}")
def question_remove(c: Call) -> dict:
    frage.remove(c.home, c.args["id"])
    return {"ok": True}


@route("POST", "/api/questions/{id}/adopt")
def question_adopt(c: Call) -> dict:
    """„Ins Brain übernehmen“."""
    c.args["vid"] = frage.get(c.home, c.args["id"])["vault"]
    v = c.vault()
    c.root(v)
    return frage.adopt(c.home, c.clock, v, c.args["id"], reindex=again(c))


# --- Korrekturen -------------------------------------------------------------------------------------------------------------
_KID = re.compile(r"^k-[0-9a-f]{4}$")
_jobs: dict = {}      # Kennung der Oberfläche → laufender Prozess, damit „Abbrechen“ ihn findet
_jobs_lock = threading.Lock()


def _page_of(c: Call, v) -> tuple:
    """(Ordner, Pfad der Seite, ihr Text)."""
    root = c.root(v)
    rel, _ = page_file(c, v, c.text("id"))
    text = read_text(root, rel)
    if text is None:
        raise ApiError(400, "Die Seite ist zu groß für Korrekturen.")
    return root, rel, text


@route("GET", "/api/v/{vid}/corrections")
def corrections_view(c: Call) -> dict:
    v = c.vault()
    return _open_corrections(c, v, c.brain(v, whole=True), c.root(v), "alle" if c.q("status") == "alle" else "offen")


@route("POST", "/api/v/{vid}/corrections")
def correction_add(c: Call) -> dict:
    """Body: {"id": Seite, "text", "quote"?, "line"?, "line_end"?, "fp": Stand der Korrekturen beim Anzeigen}."""
    v = c.vault()
    root, rel, text = _page_of(c, v)
    comments.add(root, v.comment_dir, rel, text, c.text("quote", True), c.body.get("line"), c.body.get("line_end"),
                 c.text("text"), c.clock(), c.text("fp"))
    return comments.list_for(root, v.comment_dir, rel, text)


@route("PATCH", "/api/v/{vid}/corrections/{kid}")
def correction_change(c: Call) -> dict:
    """Body: {"id": Seite, "fp", "text"? oder "status"?}. Gelöscht wird nie, nur verworfen."""
    v = c.vault()
    if not _KID.match(c.args["kid"]):
        raise ApiError(400, "Ungültige Anfrage.")
    (root, rel, text), fp = _page_of(c, v), c.text("fp")
    if "text" in c.body:
        fp = comments.update_text(root, v.comment_dir, rel, c.args["kid"], c.text("text"), fp)
    if "status" in c.body:
        comments.set_status(root, v.comment_dir, rel, c.args["kid"], c.text("status"), c.clock(), fp)
    return comments.list_for(root, v.comment_dir, rel, text)


@route("POST", "/api/v/{vid}/corrections/dismiss")
def corrections_dismiss(c: Call) -> dict:
    """Verwirft die offenen Korrekturen einer Seite, die es nicht mehr gibt. Body: {"path"}."""
    v = c.vault()
    root, rel = c.root(v), c.text("path")
    if read_text(root, rel) is not None:
        raise ApiError(409, "Diese Seite gibt es noch. Die Korrekturen lassen sich dort bearbeiten.")
    return {"ids": comments.dismiss_open(root, v.comment_dir, rel, c.clock())}


@route("POST", "/api/v/{vid}/corrections/propose")
def correction_propose(c: Call) -> dict:
    """„Jetzt zeigen“: Die KI schlägt die Änderung vor. Body: {"id": Seite, "kids", "extra"?, "job"?, "helper"?}. Ist ihr
    Kontingent leer, nennt die Antwort unter „hilfe“ die KI, die einspringen kann. Dann kommt dieselbe Anfrage noch einmal, mit ihr
    als „helper“."""
    v = c.vault()
    root, rel, _ = _page_of(c, v)
    ai, helper, job = ki.chosen(c.home), c.text("helper", True), c.text("job", True)
    other = ki.stand_in(c.home, ai.ID)
    if helper and helper != other:
        raise ApiError(409, NOBODY)
    ai = ki.ALL[helper] if helper else ai
    model = ki.model(settings.load(c.home), ai.ID, "care")
    path = ai.locate(c.home)

    def started(proc):
        with _jobs_lock:
            _jobs[job] = proc

    def ask(text, schema, system, cwd):
        try:
            return ai.ask_json(c.home, path, cwd, system, text, schema, PROPOSE_TIMEOUT, model, c.services.popen, started)
        finally:
            with _jobs_lock:
                _jobs.pop(job, None)

    titles = [x["title"] for x in outlinks(db_of(c.home, v.id), c.text("id"))][:50]
    try:
        return revise.propose(c.home, v.id, root, rel, v.comment_dir, c.texts("kids"), c.text("extra", True), titles, ask, c.clock)
    except prozess.AiError as e:
        raise ApiError(502, str(e), hilfe="" if helper or e.reason != "limit" else other) from e


@route("POST", "/api/jobs/{job}/stop")
def job_stop(c: Call) -> dict:
    with _jobs_lock:
        proc = _jobs.get(c.args["job"])
    if proc is not None:
        prozess.stop_group(proc, grace=2)
    return {"stopped": proc is not None}


@route("POST", "/api/v/{vid}/corrections/accept")
def correction_accept(c: Call) -> dict:
    v = c.vault()
    res = revise.accept(c.home, v.id, c.root(v), c.text("id"), c.clock)
    c.services.read_again(c.home, v.id)
    return res
