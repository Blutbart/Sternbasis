"""Fremde Programme starten, mitlesen, beenden: was Claude Code und Codex gemeinsam nutzen."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from thebrain import prozess


class AwakeTests(unittest.TestCase):
    """Während die KI arbeitet, schläft der Mac nicht von selbst ein. Sonst bliebe ein Lauf mitten in der Arbeit stehen."""
    def test_until_the_run_is_done(self):
        with tempfile.TemporaryDirectory() as tmp:
            tool = Path(tmp) / "caffeinate"
            tool.write_text('#!/bin/sh\necho "$@" > "$0.gerufen"\n', encoding="utf-8")
            tool.chmod(0o755)
            prozess.keep_awake(4711, platform="darwin", tool=str(tool)).join(20)
            self.assertEqual(Path(f"{tool}.gerufen").read_text(encoding="utf-8").split(), ["-i", "-w", "4711"])

    def test_without_the_tool_nothing_happens(self):
        def never(*args, **kw):
            self.fail("gestartet")

        def broken(*args, **kw):
            raise OSError("kaputt")
        self.assertIsNone(prozess.keep_awake(1, popen=never, platform="linux", tool=sys.executable))
        self.assertIsNone(prozess.keep_awake(1, popen=never, platform="darwin", tool="/gibt/es/nicht"))
        self.assertIsNone(prozess.keep_awake(1, popen=broken, platform="darwin", tool=sys.executable))


class AnswerTests(unittest.TestCase):
    def test_from_the_text_when_the_field_is_missing(self):
        F = prozess.find_answer
        self.assertEqual(F(None, '{"a": 1}'), {"a": 1})
        self.assertEqual(F(None, 'Fertig:\n```json\n{"a": 2}\n```\nGruß'), {"a": 2})
        self.assertEqual(F(None, 'Hier: {"a": {"b": 3}} fertig'), {"a": {"b": 3}})
        for text in ("", "nichts", "[1]"):
            with self.assertRaises(prozess.AiError):
                F(None, text)


class StartTests(unittest.TestCase):
    def test_env_without_secrets(self):
        env = prozess.child_env("/a/b/ki", {"PATH": "/usr/bin", "THEBRAIN_TOKEN": "t", "GEHEIM": "g", "HOME": "/h"},
                                ("THEBRAIN_TOKEN", "GEHEIM"), MEHR="1")
        self.assertFalse({"THEBRAIN_TOKEN", "GEHEIM"} & set(env))
        self.assertEqual((env["MEHR"], env["HOME"]), ("1", "/h"))
        self.assertTrue(env["PATH"].startswith("/a/b" + os.pathsep))

    def test_missing_program(self):
        with self.assertRaisesRegex(prozess.AiError, "Codex wurde nicht gefunden"):
            prozess.start(["/gibt/es/nicht"], "/", {}, "Codex")

        def broken(*args, **kw):
            raise OSError(8, "Exec format error")
        with self.assertRaisesRegex(prozess.AiError, "Codex ließ sich nicht starten: Exec format error"):
            prozess.start(["/x"], "/", {}, "Codex", broken)

    def test_feed_survives_a_program_that_is_already_gone(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = prozess.start([sys.executable, "-c", ""], tmp, dict(os.environ), "Python")
            proc.wait()
            prozess.feed(proc, "x" * 200_000)
            prozess.close_pipes(proc)

    def test_talk_reports_a_kill(self):
        proc = subprocess.Popen([sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGKILL)"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        with self.assertRaisesRegex(prozess.AiError, "Codex wurde abgebrochen"):
            prozess.talk(proc, "", 60, "Codex")

    def test_talk_reports_a_stop(self):
        """Codex und Claude Code fangen SIGTERM ab und enden mit 1 oder 143. Wer abbricht, soll keinen Fehler sehen."""
        code = "import signal, sys\nsignal.signal(signal.SIGTERM, lambda *a: sys.exit(1))\nprint('da', flush=True)\nsignal.pause()"
        proc = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                start_new_session=True)
        proc.stdout.read(1)
        prozess.stop_group(proc)
        with self.assertRaisesRegex(prozess.AiError, "Codex wurde abgebrochen"):
            prozess.talk(proc, "", 60, "Codex")


if __name__ == "__main__":
    unittest.main()
