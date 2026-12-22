import hashlib
import json
import os
import tempfile
import threading
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

from thebrain import config

# So speichert Version 0.10.1 einen Tresor (alle Felder, auch die, die es in 1.0 nicht mehr gibt)
ALT = {
    "id": "wissen", "name": "Wissen", "path": "/x/Wissen", "exclude": ["/raw/"], "cluster_mode": "folder",
    "cluster_depth": 2, "cluster_min_size": 3, "catalog_path": None, "catalog_top_n": 10,
    "title_keys": ["titel", "title"], "tag_keys": ["tags"], "watch": True, "inbox_dir": "Eingang",
    "plan_dir": "Vorplanung", "project_dir": "Projekte", "template_dir": "Vorlagen", "review_field": "wiedervorlage",
    "daily_dir": "Tage", "pdf_search": True, "ocr": True, "backup": True, "backup_keep": 10, "care_required": [],
    "care_updated_field": "aktualisiert", "care_stale_months": 12, "care_conflict_word": "Widerspr",
    "comment_dir": "Kommentare", "check_max": 20, "usage_files": ["CLAUDE.md"], "care_exclude": ["/raw/"],
    "care_thin_chars": 400, "care_thin_mentions": 5, "care_missing_min": 3, "care_sources_field": "quellen",
    "intake_heading": "Was gehört hinein", "status_file": "STATUS.md",
}
ENTFALLEN = ("inbox_dir", "plan_dir", "project_dir", "template_dir", "review_field", "daily_dir", "check_max",
             "intake_heading")


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.vault = Path(self.tmp.name) / "Mein Tresor"
        self.vault.mkdir()

    def test_add_and_load_roundtrip(self):
        v = config.add_vault(self.home, self.vault)
        self.assertEqual((v.name, v.id), ("Mein Tresor", "mein-tresor"))
        self.assertEqual(v.exclude, list(config.DEFAULT_EXCLUDE))
        self.assertIsNone(v.catalog_path)  # ohne Auftrag schreibt die App nichts in den Ordner
        self.assertEqual(config.load_registry(self.home), [v])
        self.assertEqual(config.get_vault(self.home, v.id), v)

    def test_changes_at_the_same_moment_are_all_kept(self):
        v, real, both = config.add_vault(self.home, self.vault), config.load_registry, threading.Barrier(2)

        def meet(home):
            found = real(home)
            try:
                both.wait(0.2)
            except threading.BrokenBarrierError:
                pass    # der andere wartet, bis er dran ist
            return found

        with mock.patch.object(config, "load_registry", meet):
            jobs = [threading.Thread(target=config.update_vault, args=(self.home, v.id, c))
                    for c in ({"backup_keep": 7}, {"watch": False})]
            for j in jobs:
                j.start()
            for j in jobs:
                j.join(10)
        got = config.get_vault(self.home, v.id)
        self.assertEqual((got.backup_keep, got.watch), (7, False))

    def test_load_registry_missing_is_empty(self):
        self.assertEqual(config.load_registry(self.home), [])

    def test_broken_registry_names_the_file(self):
        for text in ("kein json", '{"vaults": [{"id": 3, "name": "A", "path": "/x"}]}', '{"vaults": [{"id": "a"}]}',
                     '{"vaults": [{"id": "a", "name": "A", "path": "/x", "exclude": "raw"}]}'):
            (self.home / "vaults.json").write_text(text, encoding="utf-8")
            with self.assertRaises(ValueError, msg=text) as cm:
                config.load_registry(self.home)
            self.assertIn("vaults.json", str(cm.exception))

    def test_slugify(self):
        self.assertEqual(config.slugify("Mein Brain (neu)"), "mein-brain-neu")
        self.assertEqual(config.slugify("Größe Ü"), "groesse-ue")
        self.assertEqual(config.slugify(unicodedata.normalize("NFD", "Größe Ü")), "groesse-ue")
        self.assertEqual(config.slugify("???"), "tresor")
        self.assertEqual(config.slugify("???", "bereich"), "bereich")

    def test_add_vault_nfd_folder_name_is_nfc(self):
        folder = Path(self.tmp.name) / unicodedata.normalize("NFD", "Größe")
        folder.mkdir()
        v = config.add_vault(self.home, folder)
        self.assertEqual((v.id, v.name), ("groesse", "Größe"))

    def test_add_vault_twice_raises(self):
        other = Path(self.tmp.name) / "zweiter"
        other.mkdir()
        config.add_vault(self.home, self.vault, name="Test")
        with self.assertRaises(ValueError):
            config.add_vault(self.home, self.vault, name="Anders")  # derselbe Ordner
        with self.assertRaises(ValueError):
            config.add_vault(self.home, other, name="Test")  # dieselbe Kennung
        with self.assertRaises(ValueError):
            config.add_vault(self.home, Path(self.tmp.name) / "gibtsnicht")

    def test_get_vault_unknown_raises_german(self):
        with self.assertRaises(KeyError) as cm:
            config.get_vault(self.home, "x")
        self.assertIn("Kein Ordner", str(cm.exception))

    def test_app_home_env_override(self):
        with mock.patch.dict(os.environ, {"THEBRAIN_HOME": str(self.home)}):
            self.assertEqual(config.app_home(), self.home)

    def test_vault_data_dir_created(self):
        d = config.vault_data_dir(self.home, "abc")
        self.assertTrue(d.is_dir())
        self.assertEqual(d, self.home / "vaults" / "abc")

    def test_comment_folder_is_always_excluded(self):
        v = config.add_vault(self.home, self.vault)
        self.assertEqual(config.effective_exclude(v), list(config.DEFAULT_EXCLUDE) + ["/Kommentare/", *config.NEVER])


class OldRegistryTests(unittest.TestCase):
    """vaults.json bleibt für 0.10.1 lesbar: nichts geht verloren, kein neuer Schlüssel kommt dazu."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.file = self.home / "vaults.json"

    def write(self, *items):
        self.file.write_text(json.dumps({"vaults": list(items)}), encoding="utf-8")

    def read(self):
        return json.loads(self.file.read_text(encoding="utf-8"))["vaults"]

    def test_unknown_fields_survive_a_change(self):
        self.write(ALT)
        v = config.update_vault(self.home, "wissen", {"name": "Wissen neu"})
        self.assertEqual(v.name, "Wissen neu")
        self.assertEqual(self.read(), [{**ALT, "name": "Wissen neu"}])

    def test_no_key_that_the_old_version_does_not_know(self):
        self.write(ALT)
        folder = self.home / "Zwei"
        folder.mkdir()
        config.add_vault(self.home, folder)
        new = self.read()[1]
        self.assertLessEqual(set(new), set(ALT))  # 0.10.1 lehnt unbekannte Felder ab
        self.assertFalse(set(new) & set(ENTFALLEN))

    def test_missing_fields_get_defaults(self):
        self.write({"id": "a", "name": "A", "path": "/x"})
        v = config.load_registry(self.home)[0]
        self.assertEqual((v.cluster_depth, v.cluster_min_size, v.watch, v.ocr, v.backup_keep, v.comment_dir),
                         (2, 3, True, True, 10, "Kommentare"))


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.vault = Path(self.tmp.name) / "Tresor"
        self.vault.mkdir()
        (self.vault / "a.md").write_text("# A", encoding="utf-8")
        self.v = config.add_vault(self.home, self.vault)

    def update(self, **kw):
        return config.update_vault(self.home, self.v.id, kw)

    def test_values_are_checked_and_saved(self):
        v = self.update(name="  Neu ", exclude=["/A/", " ", "/A/"], cluster_mode="tag", cluster_depth=3,
                        cluster_min_size=5, watch=False, pdf_search=False, ocr=False, backup_keep=3,
                        comment_dir="Meine Kommentare/", catalog=True)
        self.assertEqual(v, config.get_vault(self.home, self.v.id))
        self.assertEqual((v.id, v.name, v.exclude, v.cluster_mode), (self.v.id, "Neu", ["/A/"], "tag"))
        self.assertEqual((v.watch, v.pdf_search, v.ocr, v.backup_keep), (False, False, False, 3))
        self.assertEqual((v.comment_dir, v.catalog_path), ("Meine Kommentare", "INDEX.md"))
        self.assertIsNone(self.update(catalog=False).catalog_path)

    def test_bad_values_change_nothing(self):
        before = (self.home / "vaults.json").read_bytes()
        for bad in ({"name": ""}, {"exclude": ["../x"]}, {"exclude": ["a\\b"]}, {"exclude": "x"}, {"cluster_mode": "link"},
                    {"cluster_depth": 0}, {"cluster_depth": 11}, {"cluster_min_size": 1001}, {"watch": "ja"},
                    {"ocr": 1}, {"backup_keep": 2}, {"backup_keep": 51}, {"backup_keep": True}, {"comment_dir": "../raus"},
                    {"comment_dir": "/abs"}, {"comment_dir": ".geheim"}):
            with self.assertRaises(ValueError, msg=bad):
                self.update(**bad)
        self.assertEqual((self.home / "vaults.json").read_bytes(), before)

    def test_unknown_keys_and_none_are_ignored(self):
        self.assertEqual(self.update(bogus="x", name=None), self.v)

    def test_remove_vault_deletes_data_not_folder(self):
        tree = lambda: {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.vault.iterdir()}
        before = tree()
        data = config.vault_data_dir(self.home, self.v.id)
        (data / "graph.json").write_text("{}", encoding="utf-8")
        self.assertEqual(config.remove_vault(self.home, self.v.id).id, self.v.id)
        self.assertEqual(config.load_registry(self.home), [])
        self.assertFalse(data.exists())
        self.assertEqual(tree(), before)
        with self.assertRaises(KeyError):
            config.remove_vault(self.home, "gibtsnicht")

    def test_save_atomic_no_tmp_left(self):
        self.update(name="X")
        self.assertEqual(sorted(p.name for p in self.home.iterdir() if p.is_file()), ["vaults.json"])

    def test_private_file_is_only_for_the_user(self):
        f = self.home / "geheim.json"
        config.write_json(f, {"a": 1}, private=True)
        self.assertEqual(f.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(f.read_text(encoding="utf-8")), {"a": 1})


if __name__ == "__main__":
    unittest.main()
