import errno
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from tests.helpers import Drive, make_vault
from thebrain import brains, growth, indexer, store
from thebrain.config import add_vault, vault_data_dir
from thebrain.indexer import run_index
from thebrain.scan import scan_vault

REPO = Path(__file__).resolve().parent.parent

FILES = {
    "Start.md": "---\ntitel: Start\ntags: [a]\n---\nSiehe [[Über Größe]] und [[index]] [[fehlt]]",
    unicodedata.normalize("NFD", "Über Größe.md"): "# Über Größe\nZurück zu [[Start]] #idee",
    "eins/index.md": "# Index eins\n[[Start]]",
    "zwei/index.md": "# Index zwei\nnichts",
    "zwei/kaputt.md": "---\ntitel: offen\nkein ende\n# Überschrift\n",
    "leer.md": "",
    "latin.md": b"# Gr\xfc\xdfe\n[[Start]]",
    ".git/intern.md": "# darf nicht erscheinen",
}


def hash_tree(root: Path, skip=()):
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.relative_to(root).as_posix() not in skip:
            out[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


class IndexerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.root = make_vault(base / "Testtresor", FILES)
        self.vault = add_vault(self.home, self.root, catalog=True)

    def test_waste_of_a_network_drive_is_never_read(self):
        """Der Papierkorb einer NAS liegt im Ordner selbst und füllt sich mit alten Fassungen ganzer Brains."""
        make_vault(self.root, {f"{place}Mein Brain/{name}": "# Alt\n" for name in ("AGENTS.md", "wiki/start.md")
                               for place in ("", "#recycle/", "@Recycle/", "Haus/@eaDir/", "$RECYCLE.BIN/")})
        run_index(self.home, self.vault.id)
        ids = [n["id"] for n in store.list_notes(vault_data_dir(self.home, self.vault.id) / "index.sqlite")]
        self.assertEqual([i for i in ids if i.endswith("wiki/start")], ["Mein Brain/wiki/start"])
        found = brains.load(self.home, self.vault.id)["list"]
        self.assertEqual([b["id"] for b in found if b["kind"] == "brain"], ["Mein Brain"])

    def test_progress_callback_counts(self):
        calls = []
        r = run_index(self.home, self.vault.id, progress=lambda d, t: calls.append((d, t)))
        self.assertEqual(calls[0][0], 0)
        self.assertEqual(calls[-1][0], calls[-1][1])
        self.assertEqual(len({t for _, t in calls}), 1)
        dones = [d for d, _ in calls]
        self.assertEqual(dones, sorted(set(dones)))
        self.assertEqual(calls[-1][1], r.notes)

    def test_progress_callback_at_most_every_50(self):
        root = make_vault(Path(self.tmp.name) / "Gross", {f"n{i:03d}.md": f"# N{i}" for i in range(120)})
        v = add_vault(self.home, root)
        calls = []
        run_index(self.home, v.id, progress=lambda d, t: calls.append((d, t)))
        self.assertEqual(calls, [(0, 120), (50, 120), (100, 120), (120, 120)])

    def test_end_to_end_two_runs_identical(self):
        r1 = run_index(self.home, self.vault.id)
        g1 = (vault_data_dir(self.home, self.vault.id) / "graph.json").read_bytes()
        i1 = (self.root / "INDEX.md").read_bytes()
        r2 = run_index(self.home, self.vault.id)
        g2 = (vault_data_dir(self.home, self.vault.id) / "graph.json").read_bytes()
        i2 = (self.root / "INDEX.md").read_bytes()
        self.assertEqual(g1, g2)
        self.assertEqual(i1, i2)
        self.assertEqual(r1.catalog, "geschrieben")
        self.assertEqual(r2.catalog, "unveraendert")
        self.assertEqual(r1.notes, 7)
        self.assertEqual(r1.broken, 1)
        self.assertEqual(r1.ambiguous, 1)
        self.assertTrue(any("kaputt" in w and "Kopfbereich" in w for w in r1.warnings))
        self.assertTrue(any("latin" in w and "UTF-8" in w for w in r1.warnings))
        self.assertNotIn(b"intern", g1)
        self.assertIn("Über Größe".encode("utf-8"), g1)

    def test_writes_the_view_and_remembers_the_seats(self):
        root = make_vault(Path(self.tmp.name) / "Brain", {
            "AGENTS.md": "# Zuhause: Regeln für Claude\n", "wiki/start.md": "# Start\n", "raw/plan.docx": b"x",
            "wiki/haus/dach.md": "# Dach\n", "wiki/haus/ofen.md": "# Ofen\n[[dach]]\n"})
        v = add_vault(self.home, root)
        run_index(self.home, v.id, today=date(2030, 1, 6))
        d = vault_data_dir(self.home, v.id)
        first = json.loads((d / "brains.json").read_text(encoding="utf-8"))
        self.assertEqual([(b["id"], b["name"], b["pages"]) for b in first["list"]], [("", "Zuhause", 2)])
        view = first["views"][""]
        self.assertEqual((view["originals"], view["loose"]), (["raw/plan.docx"], [0]))
        make_vault(root, {"wiki/haus/anbau.md": "# Anbau\n"})
        run_index(self.home, v.id, today=date(2030, 1, 7))
        second = json.loads((d / "brains.json").read_text(encoding="utf-8"))["views"][""]
        seats = lambda view: {r[0]: r[3] for r in view["pages"]}
        self.assertEqual({k: seats(second)[k] for k in seats(view)}, seats(view))
        self.assertEqual(len(set(seats(second).values())), 3)
        self.assertFalse((d / "layout.json").exists())

    def test_vault_files_untouched(self):
        before = hash_tree(self.root)
        run_index(self.home, self.vault.id)
        after = hash_tree(self.root)
        self.assertEqual(set(after) - set(before), {"INDEX.md"})
        self.assertEqual({k: v for k, v in after.items() if k != "INDEX.md"}, before)
        self.assertEqual(sorted(os.listdir(self.root)), sorted(set(os.listdir(self.root))))
        self.assertFalse(any(n.endswith(".tmp") for n in os.listdir(self.root)))

    def test_data_not_in_vault(self):
        run_index(self.home, self.vault.id)
        self.assertFalse((self.root / "graph.json").exists())
        self.assertFalse((self.root / "index.sqlite").exists())

    def test_catalog_conflict_reported_not_fatal(self):
        (self.root / "INDEX.md").write_text("# Mein Index\n", encoding="utf-8")
        r = run_index(self.home, self.vault.id)
        self.assertTrue(r.catalog.startswith("Konflikt"))
        self.assertEqual((self.root / "INDEX.md").read_text(encoding="utf-8"), "# Mein Index\n")
        self.assertTrue((vault_data_dir(self.home, self.vault.id) / "graph.json").exists())
        self.assertEqual(r.notes, 7)

    def cli(self, *args):
        env = dict(os.environ, THEBRAIN_HOME=str(self.home))
        return subprocess.run([sys.executable, "-m", "thebrain", *args], cwd=REPO, env=env,
                              capture_output=True, text=True, encoding="utf-8")

    def test_cli_index_and_search(self):
        r = self.cli("index", self.vault.id)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("7 Seiten", r.stdout)
        s = self.cli("search", self.vault.id, "grösse")
        self.assertEqual(s.returncode, 0, s.stderr)
        s = self.cli("search", self.vault.id, "über")
        self.assertIn("Über Größe", s.stdout)
        self.assertEqual(self.cli("index", "gibtsnicht").returncode, 1)
        lst = self.cli("vault", "list")
        self.assertIn(self.vault.id, lst.stdout)

    def test_cli_add_and_conflict_exit_code(self):
        other = make_vault(Path(self.tmp.name) / "Zweiter", {"a.md": "# A", "INDEX.md": "# fremd"})
        a = self.cli("vault", "add", str(other), "--name", "Zweiter", "--catalog")
        self.assertEqual(a.returncode, 0, a.stderr)
        self.assertEqual(self.cli("index", "zweiter").returncode, 2)
        self.assertEqual(self.cli("vault", "add", str(other)).returncode, 1)


class ReviewFixTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.home = self.base / "home"

    def test_duplicate_ids_do_not_crash(self):
        root = make_vault(self.base / "T", {
            "Notiz.md": "# A", "Notiz.MD": "# B",
            unicodedata.normalize("NFD", "Über.md"): "# C", "Über.md": "# D",
        })
        v = add_vault(self.home, root)
        on_disk = len([f for f in os.listdir(root) if f.lower().endswith(".md")])
        r = run_index(self.home, v.id)
        # Auf macOS (Dateisystem ignoriert Groß/Klein und NFC/NFD) sind es nur 2 Dateien, auf Linux 4.
        self.assertEqual(r.notes, 2)
        self.assertEqual(r.notes + r.skipped, on_disk)
        self.assertEqual(sum("doppelt" in w for w in r.warnings), r.skipped)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "mkfifo fehlt")
    def test_named_pipe_skipped(self):
        root = make_vault(self.base / "T", {"a.md": "# A"})
        os.mkfifo(root / "pipe.md")
        res = scan_vault(root, [])
        self.assertEqual(res.notes, ["a.md"])
        self.assertIn(("pipe.md", "keine-datei"), res.skipped)

    def test_catalog_path_outside_vault_rejected(self):
        root = make_vault(self.base / "T", {"a.md": "# A"})
        v = add_vault(self.home, root, catalog=True)
        for bad in ["../draussen.md", str(self.base / "abs.md")]:
            reg = json.loads((self.home / "vaults.json").read_text(encoding="utf-8"))
            reg["vaults"][0]["catalog_path"] = bad
            (self.home / "vaults.json").write_text(json.dumps(reg), encoding="utf-8")
            r = run_index(self.home, v.id)
            self.assertTrue(r.catalog.startswith("Konflikt"), r.catalog)
        self.assertFalse((self.base / "draussen.md").exists())
        self.assertFalse((self.base / "abs.md").exists())

    def test_cli_catalog_write_error_exit_1(self):
        root = make_vault(self.base / "T", {"a.md": "# A"})
        v = add_vault(self.home, root, catalog=True)
        (root / "INDEX.md").mkdir()  # Ordner am Katalogpfad
        env = dict(os.environ, THEBRAIN_HOME=str(self.home))
        r = subprocess.run([sys.executable, "-m", "thebrain", "index", v.id], cwd=REPO, env=env,
                           capture_output=True, text=True, encoding="utf-8")
        self.assertIn(r.returncode, (1, 2), r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_broken_registry_german_error(self):
        (self.home).mkdir(parents=True)
        for content in ['{"vaults": [{"id": "x", "bogus": 1}]}', '[]', '{"vaults": [', '{"vaults": [{"id":"a","name":"a","path":"p","exclude":null}]}']:
            (self.home / "vaults.json").write_text(content, encoding="utf-8")
            env = dict(os.environ, THEBRAIN_HOME=str(self.home))
            r = subprocess.run([sys.executable, "-m", "thebrain", "vault", "list"], cwd=REPO, env=env,
                               capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 1, content)
            self.assertIn("vaults.json", r.stderr)
            self.assertNotIn("Traceback", r.stderr)


class CliVaultAdminTests(unittest.TestCase):
    def test_cli_vault_remove_and_exclude(self):
        with tempfile.TemporaryDirectory() as t:
            base = Path(t)
            home = base / "home"
            root = make_vault(base / "Klein", {"a.md": "# A"})
            env = dict(os.environ, THEBRAIN_HOME=str(home))
            def cli(*args):
                return subprocess.run([sys.executable, "-m", "thebrain", *args], cwd=REPO, env=env,
                                      capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(cli("vault", "add", str(root)).returncode, 0)
            r = cli("vault", "exclude", "klein", "--add", "/Archiv/")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("/Archiv/", r.stdout)
            r = cli("vault", "exclude", "klein", "--remove", "/Archiv/")
            self.assertNotIn("/Archiv/", r.stdout)
            self.assertEqual(cli("vault", "exclude", "klein", "--add", "../x").returncode, 1)
            r = cli("vault", "remove", "klein")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("ausgetragen", r.stdout)
            self.assertTrue((root / "a.md").exists())
            r = cli("vault", "remove", "klein")
            self.assertEqual(r.returncode, 1)
            self.assertNotIn("Traceback", r.stderr)


class DriveTests(unittest.TestCase):
    """Fällt das Netzlaufwerk beim Einlesen weg, bleibt der letzte Stand stehen. Ein halber wäre schlimmer als ein alter:
    Seiten fehlten in der Suche, verlören ihren Platz auf der Station und den Tag, seit dem es sie gibt."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.home = base / "home"
        files = {f"Haus/wiki/{area}/{area}-{k}.md": f"# {area} {k}\n" for area in ("dach", "garten", "keller") for k in range(4)}
        self.root = make_vault(base / "Ablage", {**files, "Haus/AGENTS.md": "# Haus\n", "Haus/wiki/start.md": "# Start\n",
                                                 "Haus/raw/plan.pdf": b"%PDF"})
        self.vid = add_vault(self.home, self.root, "Ablage").id
        run_index(self.home, self.vid, today=date(2030, 1, 1))
        self.before = self.stored()

    def stored(self) -> dict:
        d = vault_data_dir(self.home, self.vid)
        return {n: hashlib.sha256((d / n).read_bytes()).hexdigest()[:8]
                for n in ("graph.json", "brains.json", "lage.json", "growth.json", "index.sqlite")}

    def again(self):
        return run_index(self.home, self.vid, today=date(2030, 6, 1))

    def test_drops_while_the_folders_are_listed(self):
        for error in (errno.EIO, errno.ETIMEDOUT, errno.ENOENT):
            with self.subTest(errno.errorcode[error]):
                drive = Drive(self, self.root)
                drive.drop(after=12, error=error)
                with self.assertRaises(OSError):
                    self.again()
                drive.back()
                self.assertEqual(self.stored(), self.before)

    def test_drops_while_the_pages_are_read(self):
        real = indexer.parse_note
        for error in (errno.EIO, errno.ETIMEDOUT, errno.ENOENT):
            with self.subTest(errno.errorcode[error]):
                drive, done = Drive(self, self.root), []

                def parse(rel, *args):
                    done.append(rel)
                    if len(done) == 5:
                        drive.drop(error=error)
                    return real(rel, *args)
                with mock.patch.object(indexer, "parse_note", parse), self.assertRaises(OSError):
                    self.again()
                drive.back()
                self.assertEqual(self.stored(), self.before)

    def test_mount_point_without_its_drive(self):
        """Der Ordner ist noch da, aber leer."""
        away = self.root.with_name("weg")
        self.root.rename(away)
        self.root.mkdir()
        with self.assertRaises(OSError):
            self.again()
        self.assertEqual(self.stored(), self.before)
        self.root.rmdir()
        away.rename(self.root)
        self.assertEqual(self.again().notes, 14)

    def test_an_empty_folder_can_be_the_beginning(self):
        root = make_vault(Path(self.tmp.name) / "Leer", {})
        vid = add_vault(self.home, root, "Leer").id
        self.assertEqual(run_index(self.home, vid).notes, 0)
        self.assertEqual(run_index(self.home, vid).notes, 0)

    def test_one_broken_file_does_not_stop_the_rest(self):
        drive = Drive(self, self.root)
        drive.drop(only=lambda path: path.endswith("dach-2.md"))
        report = self.again()
        self.assertEqual((report.notes, report.skipped), (13, 1))

    def test_a_page_deleted_meanwhile_is_simply_gone(self):
        real, gone = indexer.parse_note, self.root / "Haus/wiki/keller"

        def parse(rel, *args):
            shutil.rmtree(gone, ignore_errors=True)
            return real(rel, *args)
        with mock.patch.object(indexer, "parse_note", parse):
            self.assertEqual(self.again().notes, 10)

    def test_a_short_dropout_costs_nothing(self):
        drive = Drive(self, self.root)
        drive.drop(only=lambda path: path.endswith("dach-2.md"), times=1)
        self.assertEqual(self.again().notes, 14)
        self.assertEqual(growth.load(self.home, self.vid)["first_seen"]["Haus/wiki/dach/dach-2"], "")
        self.assertEqual(len(brains.load(self.home, self.vid)["views"]["Haus"]["pages"]), 12)


if __name__ == "__main__":
    unittest.main()
