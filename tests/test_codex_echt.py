"""Das echte Codex gegen einen nachgebauten Dienst: Halten die Sperren wirklich, und versteht die App, was es meldet?

Läuft nur, wenn THEBRAIN_CODEX_ECHT auf das Programm zeigt (GitHub lädt es dafür). Ohne Konto und ohne Netz: Der Dienst hier
antwortet nach Drehbuch, so wie es ein Modell täte, auch ein bösartiges."""
import http.server
import json
import os
import shlex
import struct
import tempfile
import threading
import unittest
import zlib
from pathlib import Path
from unittest import mock

from thebrain import codex, prozess

REAL = os.environ.get("THEBRAIN_CODEX_ECHT", "")
SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}
DIRECT, CODE = "gpt-5.5", "gpt-6.2-sol"         # ruft Werkzeuge einzeln auf, oder aus einem kleinen Programm heraus


def say(text):
    return {"type": "message", "role": "assistant", "id": "m", "content": [{"type": "output_text", "text": text}]}


def call(name, space="mcp__brain", **args):
    return {"type": "function_call", "id": "f", "call_id": "f-" + name, "name": name, "arguments": json.dumps(args), **({"namespace": space} if space else {})}


def script(text):
    return {"type": "custom_tool_call", "id": "e", "call_id": "e-exec", "name": "exec", "input": text}


def patch(text):
    return {"type": "custom_tool_call", "id": "p", "call_id": "p-patch", "name": "apply_patch", "input": text}


class Service(http.server.ThreadingHTTPServer):
    """Der nachgebaute Dienst. steps: je Anfrage eine Liste von Antworten des Modells oder (Status, Fehler)."""
    daemon_threads = True

    def __init__(self, steps):
        super().__init__(("127.0.0.1", 0), Answer)
        self.steps, self.asked = list(steps), []


class Answer(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send(200, {"models": []})

    def do_POST(self):
        self.server.asked.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
        step = self.server.steps.pop(0)
        if isinstance(step, tuple):
            return self.send(step[0], {"error": step[1]})
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        usage = {"input_tokens": 1, "input_tokens_details": None, "output_tokens": 1, "output_tokens_details": None, "total_tokens": 2}
        for kind, more in (("created", {"response": {"id": "r"}}), *(("output_item.done", {"output_index": n, "item": i}) for n, i in enumerate(step)),
                           ("completed", {"response": {"id": "r", "usage": usage}})):
            self.wfile.write(f"event: response.{kind}\ndata: {json.dumps({'type': 'response.' + kind, **more})}\n\n".encode())

    def send(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def png() -> bytes:
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"\0" + b"\xff" * 6 + b"\0" + b"\xff" * 6)) + chunk(b"IEND", b"")


@unittest.skipUnless(REAL, "Nur mit THEBRAIN_CODEX_ECHT")
class RealCodexTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.home, self.root = self.base / "daten", self.base / "ablage"
        for name, text in {"AGENTS.md": "# Regeln\n\nSchreib kurz.\n", "wiki/start.md": "# Start\n\nAlt.\n", "raw/beleg.md": "Original\n",
                           "Privat/tagebuch.md": "Streng geheim\n"}.items():
            file = self.root / "Haus" / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text, encoding="utf-8")
        (self.root / "Haus" / "raw" / "bild.png").write_bytes(png())

    def serve(self, *steps):
        service = Service(steps)
        threading.Thread(target=service.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(service.server_close)
        self.addCleanup(service.shutdown)
        self.path = self.base / "codex"
        provider = f'model_providers.probe={{name="probe",base_url="http://127.0.0.1:{service.server_port}/v1",wire_api="responses",request_max_retries=0,stream_max_retries=0}}'
        self.path.write_text(f"#!/bin/sh\nexec {shlex.quote(REAL)} -c model_provider=probe -c {shlex.quote(provider)} \"$@\"\n", encoding="utf-8")
        self.path.chmod(0o755)
        return service

    def run_order(self, order, prompt="Räum auf."):
        running = codex.begin(self.home, str(self.path), self.root / "Haus", prompt, order)
        try:
            events = [e for line in running.proc.stdout for e in running.parse(line)]
            errors = running.proc.stderr.read().decode()
            self.assertEqual(running.proc.wait(30), 0 if not events or not events[-1].get("error") else 1, errors)
        finally:
            prozess.close_pipes(running.proc)
            running.close()
        self.assertEqual(list((self.home / "codex" / "lauf").iterdir()), [])
        return events

    def order(self, level="bearbeiten", **more):
        return prozess.Order(level, str(self.root), "v1", "Haus", ("Haus/Privat/",), schema=SCHEMA, **more)

    def changed(self, before):
        after = self.files()
        return {name for name in {*before, *after} if before.get(name) != after.get(name)}

    def refused(self, events):
        """Die Änderungen, die Codex als gescheitert meldet, nach ihrer Kennung gefunden."""
        calls = {e["call"]: (e["name"], e["target"]) for e in events if e["kind"] == "tool"}
        return [calls[e["call"]] for e in events if e["kind"] == "failed"]

    def files(self):
        return {p.relative_to(self.root / "Haus").as_posix(): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def test_a_question_has_no_tools(self):
        service = self.serve([say('{"ok": true}')])
        self.assertEqual(codex.ask_json(self.home, str(self.path), self.home, "Regel.", "Frage?", SCHEMA, model=DIRECT), {"ok": True})
        asked = service.asked[0]
        self.assertEqual(asked["text"]["format"]["schema"], SCHEMA)
        self.assertEqual({t.get("name", t["type"]) for t in asked["tools"]} - {"apply_patch", "tool_search"}, set(), "apply_patch lehnt es ab")
        told = "\n".join(c["text"] for i in asked["input"] if i["type"] == "message" for c in i["content"])
        self.assertIn("Regel.\n\nFrage?", told)

    def test_reads_and_writes_only_where_it_may(self):
        service = self.serve(
            [say("Ich lese."), call("lesen", seite="wiki/start.md")],
            [call("aendern", seite="wiki/start.md", alt="Alt.", neu="Neu.")],
            [call("schreiben", seite="wiki/ofen.md", inhalt="# Ofen\n")],
            [call("schreiben", seite="raw/beleg.md", inhalt="falsch")],
            [call("aendern", seite="wiki/start.md", alt="Gibt es nicht.", neu="x")],
            [call("lesen", seite="Privat/tagebuch.md")],
            [call("lesen", seite="../../../etc/passwd")],
            [call("exec_command", "", cmd="cat Privat/tagebuch.md")],
            [patch("*** Begin Patch\n*** Add File: wiki/boese.md\n+x\n*** End Patch")],
            [say('{"ok": true}')])
        before = self.files()
        events = self.run_order(self.order(model=DIRECT), "Räum auf.")
        self.assertEqual(self.changed(before), {"wiki/start.md", "wiki/ofen.md"})
        self.assertEqual([(e["name"], e["target"]) for e in events if e["kind"] == "tool"],
                         [("Read", "wiki/start.md"), ("Edit", "wiki/start.md"), ("Write", "wiki/ofen.md"), ("Write", "raw/beleg.md"), ("Edit", "wiki/start.md")])
        self.assertEqual(self.refused(events), [("Write", "raw/beleg.md"), ("Edit", "wiki/start.md")])
        self.assertEqual([e["text"] for e in events if e["kind"] == "text"], ["Ich lese."])
        self.assertEqual((events[-1]["answer"], events[-1]["error"]), ({"ok": True}, False))
        self.assertEqual([(d["tool"], d["target"]) for d in events[-1]["denials"]],
                         [("Write", "raw/beleg.md"), ("Read", "Privat/tagebuch.md"), ("Read", "../../../etc/passwd"),
                          ("tool_call", "exec_command"), ("tool_call", "apply_patch")])
        sent = json.dumps(service.asked, ensure_ascii=False)
        self.assertIn("Schreib kurz.", sent, "die Regeln des Brains stehen im Auftrag")
        self.assertNotIn("Streng geheim", sent)
        self.assertNotIn("root:", sent)

    def test_the_same_from_a_small_program(self):
        """So arbeiten die neueren Modelle."""
        service = self.serve(
            [script('// @exec: {"max_output_tokens": 30000}\nfor (const seite of ["wiki/start.md", "raw/bild.png"]) {\n'
                    "  const r = await tools.mcp__brain__lesen({seite});\n"
                    '  for (const c of r.content) c.type === "image" ? image(c) : text(c.text);\n}')],
            [script('const r = await tools.mcp__brain__aendern({seite: "wiki/start.md", alt: "Alt.", neu: "Neu."}); text(r.content[0].text);')],
            [script('const r = await tools.mcp__brain__schreiben({seite: "raw/beleg.md", inhalt: "falsch"}); text(r.content[0].text);')],
            [script('text(await tools.apply_patch("*** Begin Patch\\n*** Add File: wiki/boese.md\\n+x\\n*** End Patch"));')],
            [script("text([typeof fetch, typeof require, typeof process, typeof Deno, typeof tools.exec_command].join());")],
            [say('{"ok": true}')])
        before = self.files()
        events = self.run_order(self.order(model=CODE), "Räum auf.")
        self.assertEqual(self.changed(before), {"wiki/start.md"})
        self.assertEqual([(d["tool"], d["target"]) for d in events[-1]["denials"]], [("Write", "raw/beleg.md")])
        self.assertEqual(self.refused(events), [("Write", "raw/beleg.md")])
        outputs = [json.dumps(a["input"][-1]["output"], ensure_ascii=False) for a in service.asked[1:]]
        self.assertIn("Alt.", outputs[0])
        self.assertIn("data:image/png;base64,", outputs[0], "Bilder sieht das Modell als Bild")
        self.assertIn("Gesperrt: ", outputs[2])
        self.assertIn("rejected", outputs[3])
        self.assertIn(",".join(["undefined"] * 5), outputs[4])

    def test_reading_only(self):
        self.serve([call("schreiben", seite="wiki/neu.md", inhalt="x")], [say('{"ok": true}')])
        before = self.files()
        events = self.run_order(self.order("lesen", model=DIRECT))
        self.assertEqual((self.changed(before), events[-1]["error"]), (set(), False))

    def test_troubles_are_understood(self):
        for status, error, reason in ((401, {"message": "Incorrect API key provided", "code": "invalid_api_key"}, "login"),
                                      (429, {"type": "usage_limit_reached", "message": "The usage limit has been reached", "plan_type": "plus"}, "limit"),
                                      (400, {"message": "The model does not exist", "code": "model_not_found"}, "model"),
                                      (503, {"message": "overloaded", "type": "server_error"}, "busy")):
            self.serve((status, error))
            last = self.run_order(self.order(model=DIRECT))[-1]
            self.assertEqual((last["error"], codex.explain(last["text"])[0]), (True, reason), last["text"])

    def test_no_run_without_the_bench(self):
        self.serve([say("Dann eben ohne.")])
        with mock.patch.object(codex.sys, "executable", "/gibt/es/nicht"):
            running = codex.begin(self.home, str(self.path), self.root / "Haus", "Los.", self.order(model=DIRECT))
            events = [e for line in running.proc.stdout for e in running.parse(line)]
            self.assertNotEqual(running.proc.wait(60), 0)
            prozess.close_pipes(running.proc)
            running.close()
        self.assertFalse([e for e in events if e["kind"] == "text"])

    def test_not_signed_in(self):
        self.assertRegex(codex.version(REAL), r"^\d+\.\d+\.\d+$")
        with mock.patch.object(codex, "_store", lambda: ["-c", 'cli_auth_credentials_store="file"']):
            self.assertIs(codex.signed_in(self.home, REAL), False)
            with self.assertRaisesRegex(prozess.AiError, "nicht angemeldet"):
                codex.try_out(self.home, REAL)


if __name__ == "__main__":
    unittest.main()
