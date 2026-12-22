"""Skills und MCP-Server finden: nur Namen und Beschreibungen, nie Befehle oder Schlüssel."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from tests.helpers import make_vault
from thebrain import skills


class DiscoverTests(unittest.TestCase):
    def test_sources_and_secrets_never_read(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            root = make_vault(t / "v", {
                ".claude/skills/pflege/SKILL.md": "---\nname: brain-pflege\ndescription: Pflegt das Brain.\n---\n# x",
                ".claude/skills/ohne-kopf/SKILL.md": "# Nur Text",
                ".claude/skills/leer/README.md": "kein Skill",
                ".mcp.json": json.dumps({"mcpServers": {"paperless": {"command": "npx", "env": {"TOKEN": "geheim"}}}}),
            })
            home = make_vault(t / "h", {
                ".claude/skills/mail/SKILL.md": "---\nname: mail\ndescription: \"" + "lang " * 100 + "\"\n---\n",
                ".claude.json": json.dumps({"mcpServers": {"web": {"type": "http", "url": "https://x", "headers": {"A": "geheim"}}},
                                            "projects": {str(root.resolve()): {"mcpServers": {"brain-db": {"command": "x"}}},
                                                         "/anders": {"mcpServers": {"fremd": {}}}}}),
                "Library/Application Support/Claude/claude_desktop_config.json":
                    json.dumps({"mcpServers": {"kalender": {"command": "y", "args": ["--key", "geheim"]}}}),
            })
            items = skills.discover(root, home)
            names = [(i["kind"], i["name"], i["origin"]) for i in items]
            self.assertEqual(names, [
                ("skill", "ohne-kopf", "Dieser Ordner"), ("skill", "brain-pflege", "Dieser Ordner"), ("skill", "mail", "Persönlich"),
                ("mcp", "paperless", "Dieser Ordner (.mcp.json)"), ("mcp", "web", "Claude Code"),
                ("mcp", "brain-db", "Claude Code (dieser Ordner)"), ("mcp", "kalender", "Claude-App")])
            self.assertEqual(items[1]["desc"], "Pflegt das Brain.")
            self.assertLessEqual(len(items[2]["desc"]), skills.DESC_MAX)
            self.assertEqual(items[4]["desc"], "http")
            self.assertNotIn("geheim", json.dumps(items))
            self.assertNotIn("npx", json.dumps(items))

    def test_project_folders_symlinks_and_exclude(self):
        """Skills und MCP-Server in Unterordnern (Projektordner) zählen mit; verknüpfte Skill-Ordner auch, ein über
        Verknüpfungen mehrfach liegender Skill erscheint einmal mit allen Herkünften."""
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            root = make_vault(t / "v", {
                "Dienst/.claude/skills/messen/SKILL.md": "---\nname: messen\ndescription: Messwerte eintragen.\n---\n",
                "Projekte/Werkstatt/notiz.md": "# N",
                "Projekte/Werkstatt/.mcp.json": json.dumps({"mcpServers": {"lager": {"command": "x"}}}),
                "Projekte/Werkstatt/eigen.skill": "zip",
                "Archiv/.claude/skills/alt/SKILL.md": "---\nname: alt\n---\n",
                "a/b/c/d/e/.claude/skills/tief/SKILL.md": "---\nname: tief\n---\n",
            })
            sk = root / "Projekte/Werkstatt/.claude/skills"
            sk.mkdir(parents=True)
            os.symlink("../../../../Dienst/.claude/skills/messen", sk / "messen")
            pdir = str((root / "Projekte/Werkstatt").resolve())
            home = make_vault(t / "h", {".claude.json": json.dumps(
                {"projects": {pdir: {"mcpServers": {"projekt-db": {"command": "y"}}}}})})
            items = skills.discover(root, home, ["/Archiv/"])
            names = [(i["kind"], i["name"], i["origin"]) for i in items]
            self.assertEqual(names, [
                ("skill", "messen", "Ordner Dienst · Ordner Projekte/Werkstatt"),
                ("mcp", "lager", "Ordner Projekte/Werkstatt (.mcp.json)"),
                ("mcp", "projekt-db", "Claude Code (Ordner Projekte/Werkstatt)")])

    def test_nothing_found_and_broken_files(self):
        with tempfile.TemporaryDirectory() as t:
            root = make_vault(Path(t) / "v", {".mcp.json": "kaputt", "a.md": "# A"})
            home = make_vault(Path(t) / "h", {".claude.json": "[1, 2]"})
            self.assertEqual(skills.discover(root, home), [])


if __name__ == "__main__":
    unittest.main()
