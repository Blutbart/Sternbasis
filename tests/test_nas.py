"""Container auf der NAS: vorbereiten, koppeln, und was in Dockerfile und compose.yml stehen muss."""
import contextlib
import io
import os
import re
import shutil
import tarfile
import tempfile
import unicodedata
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from tests.helpers import on_nas
from thebrain import __main__, __version__, anschluss, config, laden, nas, ort

NAS = Path(__file__).resolve().parent.parent / "nas"
NOW = datetime(2030, 1, 6, 9, 0, 0)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "daten"
        self.home.mkdir()


class PrepareTests(Base):
    def saved(self):
        folder = self.home / "vor-update"
        return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []

    def test_saves_only_before_another_version(self):
        self.assertEqual(nas.save_before_update(self.home, NOW), "", "beim allerersten Start gibt es nichts zu sichern")
        self.assertEqual(nas.save_before_update(self.home, NOW), "")
        for path in ("vaults.json", "geraete.json", "anschluss/macs.json", "pflege.json", "settings.json", "vaults/a/index.sqlite", "vaults/a/growth.json", "pdftext/a.sqlite", "claude/2/claude", "codex/heim/auth.json",
                     "sicherungen/a/x.md", "tmp/x", "heim/.claude.json"):
            p = self.home / path
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("x")
        with mock.patch.object(nas, "__version__", "9.9"):
            name = nas.save_before_update(self.home, NOW)
        self.assertRegex(name, r"^2030-01-06-090000-version-[\d.]+\.tar\.gz$")
        file = self.home / "vor-update" / name
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        with tarfile.open(file) as archive:
            self.assertEqual({m.name for m in archive if m.isfile()},
                             {"vaults.json", "settings.json", "vaults/a/growth.json", "pdftext/a.sqlite", "version.txt"})

    def test_keeps_three(self):
        nas.save_before_update(self.home, NOW)
        for n in range(5):
            with mock.patch.object(nas, "__version__", f"9.{n}"):
                nas.save_before_update(self.home, NOW.replace(minute=n))
        self.assertEqual([n[-10:-7] for n in self.saved()], ["9.1", "9.2", "9.3"])

    def test_prepare_makes_room_and_names_claude(self):
        on_nas(self, THEBRAIN_CLAUDE="")
        left = self.home / "tmp" / "thebrain-alt"
        left.mkdir(parents=True)
        nas.prepare(self.home, NOW)
        self.assertEqual((left.exists(), (self.home / "heim").is_dir()), (False, True))
        self.assertEqual(os.environ["THEBRAIN_CLAUDE"], str(laden.CLAUDE.place(self.home)))

    def test_only_the_owner_looks_in(self):
        self.home.chmod(0o755)
        on_nas(self)
        nas.prepare(self.home, NOW)
        self.assertEqual(self.home.stat().st_mode & 0o777, 0o700)

    def test_says_which_folder_is_missing_or_locked(self):
        out, root = io.StringIO(), self.home.resolve() / "Buero"
        root.mkdir()
        config.add_vault(self.home, root, "Ablage")
        on_nas(self, THEBRAIN_PAPIERKORB="/gibt/es/nicht")
        real = os.access
        with mock.patch("os.access", lambda p, mode: False if str(p) == str(root) else real(p, mode)), contextlib.redirect_stdout(out):
            nas.prepare(self.home, NOW)
        self.assertIn("/gibt/es/nicht fehlt", out.getvalue())
        self.assertIn(f"In {root} darf der Container nicht schreiben", out.getvalue())

    def test_finds_folders_with_umlauts_again(self):
        """Der Mac schreibt „ü“ gern als u und zwei Punkte. Linux hält das für einen anderen Ordner."""
        one, two = (unicodedata.normalize(form, "Büro") for form in ("NFC", "NFD"))
        disk = self.home.resolve() / "platte"
        (disk / one / "Haus").mkdir(parents=True)
        if (disk / two).exists():
            self.skipTest("Auf dieser Platte sind beide Schreibweisen derselbe Ordner.")
        config.adopt_vault(self.home, "buero", "Büro", disk / two / "Haus")
        config.adopt_vault(self.home, "weg", "Weg", disk / "weg")
        config.find_again(self.home)
        self.assertEqual([v.path for v in config.load_registry(self.home)], [str(disk / one / "Haus"), str(disk / "weg")])
        with self.assertRaisesRegex(ValueError, "schon eingebunden"):
            config.add_vault(self.home, disk / two / "Haus", "Nochmal")

    def test_folder_belongs_to_someone_else(self):
        with mock.patch("os.access", return_value=False), self.assertRaisesRegex(OSError, "nicht schreiben"):
            nas.prepare(self.home, NOW)


@unittest.skipUnless(shutil.which("openssl"), "ohne openssl")
class PairingCommandTests(Base):
    def command(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict("os.environ", {"THEBRAIN_HOME": str(self.home)}), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = __main__.main(["koppeln", *args])
        return code, out.getvalue() + err.getvalue()

    def test_prints_one_line_to_copy(self):
        on_nas(self)
        code, text = self.command()
        lines = [t for t in text.splitlines() if t.startswith(anschluss.START)]
        self.assertEqual((code, len(lines)), (0, 1))
        self.assertEqual(anschluss.read_line(lines[0])["host"], ort.address())
        anschluss.pair(self.home, anschluss.read_line(lines[0])["code"], "Mac", datetime.now())
        self.assertIn("Getrennt: 1", self.command("--alle-trennen")[1])
        self.assertEqual(anschluss.macs(self.home), [])

    def test_address_is_missing(self):
        on_nas(self, THEBRAIN_ADRESSE="")
        code, text = self.command()
        self.assertEqual((code, "THEBRAIN_ADRESSE" in text), (1, True))


class FileTests(unittest.TestCase):
    """Die Sperren des Containers sollen nicht aus Versehen verschwinden."""

    def test_compose_keeps_the_locks(self):
        text = (NAS / "compose.yml").read_text(encoding="utf-8")
        for lock in ("read_only: true", "cap_drop: [ALL]", "no-new-privileges:true", "init: true", "mem_limit:", "pids_limit:", "stop_grace_period: 40s"):
            self.assertIn(lock, text)
        self.assertEqual(re.findall(r"- (\S+):(\d+):\2\b", text), [("${ADRESSE}", "27246"), ("${ADRESSE}", str(anschluss.PORT))])
        self.assertNotIn("docker.sock", text)

    def test_every_setting_has_a_place_in_the_template(self):
        used = set(re.findall(r"\$\{(\w+)", (NAS / "compose.yml").read_text(encoding="utf-8")))
        given = set(re.findall(r"^(\w+)=", (NAS / "env.beispiel").read_text(encoding="utf-8"), re.M))
        self.assertEqual(used - given, {"ABBILD"}, "nur zum Ausprobieren")
        self.assertEqual(given - used, set())
        self.assertRegex((NAS / "env.beispiel").read_text(encoding="utf-8"), r"(?m)^CLAUDE_CODE_OAUTH_TOKEN=$")

    def test_guide_and_template_name_this_version(self):
        self.assertIn(f"\nVERSION={__version__}\n", (NAS / "env.beispiel").read_text(encoding="utf-8"))
        guide = (NAS / "README.md").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"Sternbasis/v([\d.]+)/", guide)), {__version__})
        self.assertIn(f"Sternbasis {__version__} läuft", guide)
        for name in re.findall(r"^\| (`[^|]+`) \|", guide, re.M):
            for key in re.findall(r"`(\w+)`", name):
                self.assertIn(f"\n{key}=", (NAS / "env.beispiel").read_text(encoding="utf-8"), key)

    def test_no_secrets_travel_into_the_image(self):
        for name in (".gitignore", ".dockerignore"):
            self.assertIn(".env", (NAS.parent / name).read_text(encoding="utf-8"))
        text = (NAS / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("USER 1000:10", text)
        self.assertIn("DISABLE_UPDATES=1", text)
        self.assertNotRegex(text, r"(?i)oauth|npm |install\.sh")


if __name__ == "__main__":
    unittest.main()
