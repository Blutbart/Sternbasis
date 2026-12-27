"""Die Programme der KIs laden: Prüfsumme, halbe Pakete, neue Fassungen, und welche KI gerade gewünscht ist. Ohne Netz."""
import base64
import dataclasses
import hashlib
import http.client
import io
import tarfile
import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from tests.helpers import on_nas
from thebrain import claude_code, codex, config, laden, prozess


def package(files, kind=tarfile.REGTYPE):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.type, info.linkname = len(data) if kind == tarfile.REGTYPE else 0, kind, "/etc/passwd"
            archive.addfile(info, io.BytesIO(data) if info.size else None)
    return out.getvalue()


WHOLE = package({"package/ziel/bin/codex": b"#!/bin/sh\necho 1\n", "package/ziel/bin/helfer": b"zwei", "package/README.md": b"x"})


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "daten"
        self.home.mkdir()
        self.asked = []
        self.program = laden.Program("Codex", "codex/programm", "2.0.0", "https://beispiel.invalid/{0}-{1}.tgz", {},
                                     {"codex": "package/{0}/bin/codex", "helfer": "package/{0}/bin/helfer"})
        self.data = self.given(WHOLE)

    def given(self, data):
        """Ab jetzt gilt die Prüfsumme dieses Pakets."""
        self.program.packages["test"] = ("linux-test", base64.b64encode(hashlib.sha512(data).digest()).decode(), "ziel")
        return data

    def fetch(self, url, timeout):
        self.asked.append(url)
        return io.BytesIO(self.data)

    def load(self):
        return self.program.load(self.home, "test", self.fetch)

    def left(self):
        return sorted(p.name for p in (self.home / "codex" / "programm").iterdir())


class LoadingTests(Base):
    def test_loads_once(self):
        self.assertFalse(self.program.ready(self.home))
        path = self.load()
        self.assertEqual((path, path.stat().st_mode & 0o777), (self.home / "codex/programm/2.0.0/codex", 0o755))
        self.assertEqual(path.with_name("helfer").read_bytes(), b"zwei")
        self.assertEqual(self.load(), path)
        self.assertEqual(self.asked, ["https://beispiel.invalid/linux-test-2.0.0.tgz"])
        self.assertEqual(self.left(), ["2.0.0"])
        self.assertEqual(self.program.state(self.home), {"da": True, "version": "2.0.0", "anteil": None, "problem": ""})

    def test_half_a_program_is_loaded_again(self):
        """Der Strom fiel aus, kurz nachdem es fertig schien."""
        path = self.load()
        for name in ("codex", "helfer"):
            file = path.with_name(name)
            whole = file.read_bytes()
            for rest in (b"", whole[:3]):
                file.write_bytes(rest)
                self.assertFalse(self.program.ready(self.home))
                self.load()
                self.assertEqual(file.read_bytes(), whole)
        path.with_name("fertig.json").unlink()
        self.load()
        self.assertEqual(len(self.asked), 6)

    def test_a_note_from_1_3_0_still_counts(self):
        """Dort lag nur eine Datei, und in der Notiz stand nur ihre Größe. Sonst lädt jede NAS Claude Code noch einmal."""
        one = dataclasses.replace(self.program, folder="claude", files={"claude": "package/claude"})
        file = one.place(self.home)
        file.parent.mkdir(parents=True)
        file.write_bytes(b"12345")
        config.write_json(file.with_name("fertig.json"), {"groesse": 5})
        self.assertTrue(one.ready(self.home))
        file.write_bytes(b"1234")
        self.assertFalse(one.ready(self.home))

    def test_older_version_goes_when_the_new_one_is_there(self):
        old = self.home / "codex" / "programm" / "1.0.0"
        old.mkdir(parents=True)
        self.data = b"kaputt"
        with self.assertRaisesRegex(OSError, "Prüfsumme"):
            self.load()
        self.assertEqual(self.left(), ["1.0.0"], "der alte Stand bleibt, solange der neue fehlt")
        self.data = WHOLE
        self.load()
        self.assertEqual(self.left(), ["2.0.0"])

    def test_takes_only_what_it_expects(self):
        names = ("package/ziel/bin/codex", "package/ziel/bin/helfer")
        for data in (package({"package/anderes": b"x"}), package({names[0]: b"x"}), package(dict.fromkeys(names, b""), tarfile.SYMTYPE)):
            self.data = self.given(data)
            with self.assertRaises((OSError, KeyError)):
                self.load()
            self.assertEqual(self.left(), [])

    def test_unknown_computer(self):
        with self.assertRaisesRegex(OSError, "riscv64.*kein Codex"):
            self.program.load(self.home, "linux-riscv64", self.fetch)

    def test_says_how_far_it_is(self):
        seen = []

        class Slow(io.BytesIO):
            length = len(WHOLE)

            def read(slow, size=-1):  # noqa: N805
                seen.append(self.program.share)
                return super().read(len(WHOLE) // 2 + 1)
        self.program.load(self.home, "test", lambda url, timeout: Slow(WHOLE))
        self.assertEqual((seen, self.program.share), ([0, 50, 99], None))

    def test_checksums_are_complete(self):
        self.assertEqual(set(laden.CLAUDE.packages), {"linux-x86_64", "linux-aarch64"})
        self.assertEqual(set(laden.CODEX.packages), {"linux-x86_64", "linux-aarch64", "darwin-arm64"})
        for _, digest, _ in (*laden.CLAUDE.packages.values(), *laden.CODEX.packages.values()):
            self.assertEqual(len(base64.b64decode(digest)), 64)
        self.assertRegex(laden.here(), r"^(linux|darwin)-\w+$")


class KeepingTests(Base):
    def keep(self, wanted, fetch, rounds):
        """Lässt die Schleife so viele Blicke tun. Liefert je Blick (Sekunden, was in den Einstellungen steht)."""
        seen, done = [], threading.Event()

        def wait(seconds):
            seen.append(self.program.problem)
            if len(seen) == rounds:
                done.set()
        with mock.patch.object(done, "wait", wait), self.assertLogs("thebrain", "INFO") as said:
            laden.log.info("los")
            laden.keep(self.home, done, wanted, fetch, "test")
        return seen, said.output[1:]

    def test_tries_again_and_says_so(self):
        on_nas(self)

        def fetch(url, timeout):
            if len(self.asked) < 2:
                self.asked.append(url)
                raise OSError("kein Netz.")
            return self.fetch(url, timeout)
        seen, said = self.keep(lambda: self.program, fetch, 1 + (60 + 600) // laden.LOOK)
        self.assertEqual((len(self.asked), seen[-1]), (3, ""))
        self.assertEqual(set(seen[:-1]), {"Der Container konnte es nicht laden: kein Netz. Er versucht es weiter."})
        self.assertEqual([line.split(":")[0] for line in said], ["ERROR", "ERROR", "INFO"])
        self.assertTrue(self.program.ready(self.home))

    def test_an_answer_that_is_none(self):
        """Das WLAN im Hotel schickt erst seine Anmeldeseite, oder die Verbindung bricht mitten im Paket ab."""
        def fetch(url, timeout):
            self.asked.append(url)
            if len(self.asked) < 3:
                raise (http.client.BadStatusLine("Bitte anmelden"), http.client.IncompleteRead(b"x", 9))[len(self.asked) - 1]
            return self.fetch(url, timeout)
        seen, _ = self.keep(lambda: self.program, fetch, 1 + (60 + 600) // laden.LOOK)
        self.assertEqual((len(self.asked), seen[-1]), (4, ""))

    def test_without_a_network_it_tries_every_minute(self):
        """Am Mac wartet jemand vor dem Bildschirm. Eine Stunde Pause nach einem Zug durch den Tunnel wäre zu lang."""
        def fetch(url, timeout):
            self.asked.append(url)
            if len(self.asked) < 6:
                raise urllib.error.URLError("[Errno -2] Name or service not known")
            return self.fetch(url, timeout)
        self.program.url = "https://registry.example/{0}/{1}"
        seen, said = self.keep(lambda: self.program, fetch, 1 + 5 * 60 // laden.LOOK)
        self.assertEqual(seen[-1], "")
        self.assertEqual(set(seen[:-1]), {"Die App erreicht registry.example gerade nicht. Sie versucht es jede Minute wieder."})
        self.assertEqual([line.split(":")[0] for line in said], ["ERROR", "INFO"])

    def test_loads_only_what_is_wanted(self):
        """Umgestellt wird im laufenden Betrieb, geladen dann gleich."""
        rounds = iter((None, None, self.program, self.program, self.program))
        self.assertEqual(self.keep(lambda: next(rounds), self.fetch, 2)[1], [])
        self.assertEqual(self.asked, [])
        self.assertEqual(len(self.keep(lambda: next(rounds), self.fetch, 3)[1]), 1)
        self.assertEqual(len(self.asked), 1)

    def test_the_problem_reaches_the_person(self):
        with mock.patch.object(laden.CLAUDE, "problem", "Er versucht es weiter."), self.assertRaisesRegex(prozess.AiError, "NAS. Er versucht es weiter"):
            on_nas(self, THEBRAIN_CLAUDE="")
            claude_code.locate(self.home, which=lambda p: False, runner=lambda *a: (1, ""))
        with mock.patch.object(laden.CODEX, "problem", "Die App lädt es gerade."), self.assertRaisesRegex(prozess.AiError, "Codex.*fehlt noch. Die App lädt"):
            codex.locate(self.home)


if __name__ == "__main__":
    unittest.main()
