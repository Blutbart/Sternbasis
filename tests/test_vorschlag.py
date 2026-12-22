"""Vorschläge: erst Vorher/Nachher zeigen, dann auf Klick schreiben."""
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from tests.helpers import Clock, make_vault
from thebrain import backup, vorschlag
from thebrain import vaultwrite as vw


class ProposalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.root = make_vault(base / "T", {"a.md": "# A\n", "sub/b.md": "# B\n"})
        self.clock = Clock()
        vorschlag.forget_all()

    def change(self, rel, new):
        raw, fp = vorschlag.read(self.root, rel)
        return vorschlag.Change(rel, fp, new)

    def remember(self, *changes, meta=None):
        return vorschlag.remember("t", list(changes), "vor Test", self.clock(), meta)

    def accept(self, pid, vault="t", clock=None):
        return vorschlag.accept(self.home, vault, self.root, pid, clock or self.clock)

    def test_writes_all_files_after_one_backup(self):
        pid = self.remember(self.change("a.md", b"# A neu\n"), vorschlag.Change("neu/c.md", None, b"# C\n"),
                            meta={"x": 1})
        self.assertEqual((self.root / "a.md").read_bytes(), b"# A\n")  # noch nichts geschrieben
        res = self.accept(pid)
        self.assertEqual((self.root / "a.md").read_bytes(), b"# A neu\n")
        self.assertEqual((self.root / "neu/c.md").read_bytes(), b"# C\n")
        self.assertEqual([f["path"] for f in res["files"]], ["a.md", "neu/c.md"])
        self.assertEqual(res["files"][0]["fp"], vw.fingerprint(self.root / "a.md"))
        self.assertEqual(res["meta"], {"x": 1})
        info = backup.info(self.home, "t", res["backup"])
        self.assertEqual((info["reason"], [f["path"] for f in info["files"]]), ("vor Test", ["a.md"]))
        with self.assertRaises(vorschlag.ProposalGone):
            self.accept(pid)  # ein Vorschlag gilt genau einmal

    def test_a_changed_file_stops_everything(self):
        pid = self.remember(self.change("a.md", b"x"), self.change("sub/b.md", b"y"))
        (self.root / "sub/b.md").write_text("von Hand", encoding="utf-8")
        with self.assertRaises(vw.WriteConflict):
            self.accept(pid)
        self.assertEqual((self.root / "a.md").read_bytes(), b"# A\n")
        self.assertEqual(backup.list_backups(self.home, "t"), [])

    def test_a_new_file_that_exists_meanwhile_stops_everything(self):
        pid = self.remember(self.change("a.md", b"x"), vorschlag.Change("c.md", None, b"neu"))
        (self.root / "c.md").write_text("von Hand", encoding="utf-8")
        with self.assertRaises(vw.WriteConflict):
            self.accept(pid)
        self.assertEqual((self.root / "a.md").read_bytes(), b"# A\n")
        self.assertEqual((self.root / "c.md").read_text(encoding="utf-8"), "von Hand")

    def test_gone_after_half_an_hour_or_in_another_vault(self):
        pid = self.remember(self.change("a.md", b"x"))
        with self.assertRaises(vorschlag.ProposalGone):
            self.accept(pid, vault="anderer")
        with self.assertRaises(vorschlag.ProposalGone):
            self.accept(pid, clock=Clock(self.clock.t + timedelta(minutes=31)))
        self.assertEqual((self.root / "a.md").read_bytes(), b"# A\n")

    def test_cancel(self):
        pid = self.remember(self.change("a.md", b"x"))
        vorschlag.cancel(pid)
        vorschlag.cancel("gibt es nicht")
        with self.assertRaises(vorschlag.ProposalGone):
            self.accept(pid)

    def test_show_lists_old_and_new_per_file(self):
        shown = vorschlag.show(self.root, [self.change("a.md", b"# A neu\n"), vorschlag.Change("c.md", None, b"neu\n")])
        self.assertEqual([(f["path"], f["new"]) for f in shown], [("a.md", False), ("c.md", True)])
        self.assertEqual([ln[:2] for ln in shown[0]["diff"]][-2:], [["-", "# A"], ["+", "# A neu"]])
        self.assertIn(["+", "neu"], [ln[:2] for ln in shown[1]["diff"]])

    def test_read_refuses_links_and_missing_files(self):
        (self.root / "l.md").symlink_to(self.root / "a.md")
        for rel in ("l.md", "fehlt.md"):
            with self.assertRaises((vw.WriteConflict, ValueError), msg=rel):
                vorschlag.read(self.root, rel)


class RuleTextTests(unittest.TestCase):
    def test_nearest_rules(self):
        with tempfile.TemporaryDirectory() as t:
            root = make_vault(Path(t) / "T", {"CLAUDE.md": "oben", "AGENTS.md": "oben A", "x/CLAUDE.md": "@AGENTS.md\n",
                                              "x/AGENTS.md": "mitte A", "x/y/n.md": "# N"})
            # Eine CLAUDE.md, die nur auf AGENTS.md zeigt, bringt nichts Neues
            self.assertEqual(vorschlag.rules_for(root, "x/y/n.md"), [("x/AGENTS.md", "mitte A")])
            self.assertEqual(vorschlag.rules_for(root, "n.md"), [("AGENTS.md", "oben A"), ("CLAUDE.md", "oben")])

    def test_header_lines(self):
        self.assertEqual(vorschlag.header_lines(["---\n", "titel: x\n", "---\n", "text\n"]), 3)
        self.assertEqual(vorschlag.header_lines(["---\n", "titel: x\n"]), 0)
        self.assertEqual(vorschlag.header_lines(["text\n"]), 0)


if __name__ == "__main__":
    unittest.main()
