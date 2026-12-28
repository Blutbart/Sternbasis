"""Hilfe: eine Quelle (web/hilfe.html und hilfe.css) für die App und für die Seite zum Weitergeben.

Vieles darin steht auch im Programm: Kürzel, Regeln, Grenzwerte. Diese Prüfungen vergleichen beides, damit die Hilfe
nicht veraltet.
"""
import io
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import thebrain
from thebrain import care, config, eingang, frage, geraete, hilfe, pflege, rules, settings, vorlagen
from thebrain.__main__ import main

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "thebrain" / "web"
HTML = (WEB / "hilfe.html").read_text(encoding="utf-8")


def plain(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", "", html).split())


CHAPTERS = {name: text for name, text in re.findall(r'<section class="m-sec" id="m-(\w+)">(.*?)</section>', HTML, re.S)}
TEXT = {name: plain(text) for name, text in CHAPTERS.items()}


class ContentTests(unittest.TestCase):
    def test_every_chapter_is_listed_with_a_line(self):
        listed = re.findall(r'<li><a href="#m-(\w+)">([^<]+)</a> <span>([^<]+)</span></li>', HTML.split('<nav class="m-toc"')[1].split("</nav>")[0])
        self.assertEqual([name for name, _, _ in listed], list(CHAPTERS))
        self.assertGreater(len(listed), 12)
        for name, title, line in listed:
            self.assertIn(f"<h2>{title}</h2>", CHAPTERS[name])
            self.assertLess(len(line), 90, name)

    def test_every_link_leads_somewhere(self):
        ids = re.findall(r'id="(m-[\w-]+)"', HTML)
        self.assertEqual(sorted(set(ids)), sorted(ids))
        for target in re.findall(r'href="#(m-[\w-]+)"', HTML):
            self.assertIn(target, ids)
        app = (WEB / "app.js").read_text(encoding="utf-8")
        places = re.findall(r"^  (\w+): \{", app.split("const PLACES = {")[1].split("\n};")[0], re.M)
        parts = re.findall(r"(\w+): \['", (WEB / "einstellungen.js").read_text(encoding="utf-8").split("const PARTS = {")[1].split("};")[0])
        links = re.findall(r'data-ort="([^"]+)"', HTML)
        self.assertGreater(len(links), 15)
        for link in links:
            name, _, rest = link.removeprefix("#/").partition("/")
            self.assertIn(name, places, link)
            if name == "einstellungen" and rest:
                self.assertIn(rest, parts, link)

    def test_shortcuts_are_the_real_ones(self):
        """Jedes Kürzel der Tabelle gibt es in der Mac-App, und jedes eigene Kürzel der App steht in der Tabelle."""
        told = set(re.findall(r"<kbd>([⌃⌥⇧⌘]+[^<⌃⌥⇧⌘])</kbd>", CHAPTERS["kuerzel"]))
        swift = (ROOT / "mac" / "Sources" / "main.swift").read_text(encoding="utf-8")
        signs = {".control": "⌃", ".option": "⌥", ".shift": "⇧", ".command": "⌘"}
        real, own = set(), set()
        for kind, key, mods in re.findall(r'\b(standard|item|place)\("[^\n]*?, "(.)"(?:, \[([^\]]*)\])?\)', swift.split("func buildMenu()")[1]):
            wanted = [m.strip() for m in mods.split(",")] if mods else [".command"]
            combo = "".join(sign for name, sign in signs.items() if name in wanted) + key.upper()
            real.add(combo)
            if kind != "standard":
                own.add(combo)
        everywhere = {"⌥⌘K", "⌥⌘J"}   # gelten in jedem Programm
        self.assertEqual(told - real - everywhere, set())
        self.assertEqual((own | everywhere) - told, set())

    def test_rules_are_the_real_ones(self):
        rows = re.findall(r"<li><strong>([^<]+)</strong>", CHAPTERS["regeln"].split("<ol")[1].split("</ol>")[0])
        self.assertEqual(rows, [title for _, title, _ in vorlagen.RULES.values()])
        self.assertIn(f"{rules.LINES_MAX} Zeilen", TEXT["regeln"])

    def test_findings_are_explained(self):
        for label in care.KINDS.values():
            self.assertIn(f"<dt>{label}</dt>", CHAPTERS["pflege"])

    def test_numbers_are_the_real_ones(self):
        minutes, many = geraete.CODE_FOR.seconds // 60, {2: "zwei", 3: "drei", 4: "vier", 6: "sechs"}
        for chapter, words in (
                ("pflege", f"höchstens {pflege.OLD_PAGES} Seiten, die seit {pflege.OLD_AFTER} Tagen"),
                ("pflege", f"höchstens {pflege.ORIGINALS_MAX} neue Originale"), ("pflege", f"nach {settings.DEFAULTS['run_minutes']} Minuten"),
                ("fragen", f"letzten {frage.KEEP} Fragen"), ("fragen", f"{frage.MINUTES} Minuten"),
                ("neues", f"{eingang.SIZE_MAX // 1024 ** 2} MB"), ("geraete", f"gilt {minutes} Minuten"), ("geraete", f"{geraete.DEVICES_MAX} Geräte"),
                ("geraete", str(geraete.PORT)), ("sicherungen", f"letzten {config.VaultConfig.backup_keep} Stände"),
                ("ki", f"nach {many[pflege.RETRY.seconds // 3600]} Stunden"), ("ki", f"höchstens {many[pflege.TRIES]}mal")):
            self.assertIn(words, TEXT[chapter])

    def test_names_every_button_as_the_app_does(self):
        app = "".join(p.read_text(encoding="utf-8") for p in [*sorted(WEB.glob("*.js")), WEB / "index.html", ROOT / "mac" / "Sources" / "main.swift"] if p.name != "hilfe.js")
        for label in ("Einarbeiten", "Nur ablegen", "Steht auf", "Weiterfragen", "Ins Brain übernehmen", "Korrektur melden", "Jetzt zeigen", "Für den Wochenlauf merken",
                      "Übernehmen", "Neue Regel", "Neues Brain", "Jetzt aufräumen", "Alles rückgängig", "Rückgängig", "Fragen an dich", "Was auffällt", "Zuletzt gepflegt",
                      "Zum Löschen vormerken", "Gerät koppeln", "Koppeln", "Seite wird nicht gefunden?", "Noch einmal suchen", "Skills und MCP", "Neues hineingeben", "Liste", "Gehirn",
                      "Code zeigen", "Verbindung prüfen", "Beide", "Bei ChatGPT anmelden", "Abmelden", "Abbrechen", "Wieder auf diesem Mac arbeiten", "Beim Anmelden starten", "Neu starten", "Protokoll kopieren", "Zum Home-Bildschirm"):
            self.assertIn(label, " ".join(TEXT.values()), "steht nicht in der Hilfe")
            self.assertRegex(app, r"['\"„>]" + re.escape(label) + r"[\.“'\"<]", "gibt es so nicht in der App")

    def test_what_is_only_true_for_claude_stays(self):
        """hilfe.js setzt für „Claude“ den Namen der gewählten KI ein, außer in data-fest und wo ein Satz beide nennt."""
        open_text, fixed = [], 0
        for tag, text in re.findall(r"(<[^>]+>)|([^<]+)", HTML.split("</header>")[1]):
            if fixed:
                fixed += (tag.startswith(f"<{name}")) - (tag == f"</{name}>")
            elif " data-fest" in tag:
                name, fixed = re.match(r"<(\w+)", tag).group(1), 1
            elif text and "ChatGPT" not in text:
                open_text.append(text)
        self.assertEqual(fixed, 0)
        self.assertNotRegex(" ".join(open_text), r"Claude (Code|Desktop)|Claude-|Claudes|Anthropic|OpenAI|Codex")

    def test_version_and_license(self):
        self.assertIn("Stand: Version " + ".".join(thebrain.__version__.split(".")[:2]), HTML)
        self.assertIn("MIT-Lizenz", HTML)

    def test_no_personal_data(self):
        for bad in ("AI_OS", "/Users/", "blutbart", "Sven"):
            self.assertNotIn(bad.lower(), HTML.lower())
        self.assertIsNone(re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", HTML))

    def test_nothing_from_older_versions(self):
        """Was es nicht mehr gibt, steht nur noch beim Umstieg."""
        for name, text in TEXT.items():
            if name != "umstieg":
                self.assertNotRegex(text, r"Tresor|Posteingang|Vorplanung|Prompt|Wolke|Paperless|Wiedervorlage|Tagesnotiz|Satellit", name)


class PageTests(unittest.TestCase):
    def test_page_structure(self):
        self.assertEqual(HTML.count('<article class="manual"'), 1)
        self.assertEqual(re.findall(r'(?:src|href)="(/[^"]*)"', HTML), ["/static/hilfe.css", "/static/symbol.png"])
        self.assertNotIn("<script", HTML)
        self.assertNotIn("style=", HTML)

    def test_css_has_both_themes_and_own_prefix(self):
        css = (WEB / "hilfe.css").read_text(encoding="utf-8")
        self.assertIn("@media (prefers-color-scheme: dark)", css)
        self.assertNotIn("url(", css)
        names = set(re.findall(r'class="([^"]+)"', HTML))
        for name in re.findall(r"\.(m-[\w-]+)", css):
            self.assertIn(name, {part for group in names for part in group.split()}, "ungenutzt")

    def test_standalone_page(self):
        page = hilfe.standalone()
        self.assertNotIn("<link", page)
        self.assertNotIn("/static/", page)
        self.assertIn("<style>", page)
        self.assertIn('src="data:image/png;base64,', page)
        self.assertNotRegex(page, r"https?://")
        with tempfile.TemporaryDirectory() as d:
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(main(["hilfe", d]), 0)
            target = Path(d) / "Sternbasis Hilfe.html"
            self.assertEqual(target.read_text(encoding="utf-8"), page)
            self.assertIn("Hilfe geschrieben", out.getvalue())

    def test_help_menu(self):
        swift = (ROOT / "mac" / "Sources" / "main.swift").read_text(encoding="utf-8")
        self.assertIn('submenu("Hilfe", [place("\\(appName) Hilfe", "#/hilfe", "?")])', swift)
        self.assertIn("NSApp.helpMenu = helpMenu.submenu", swift)


if __name__ == "__main__":
    unittest.main()
