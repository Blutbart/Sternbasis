"""Sperren für Claude Code: Ändern lassen sich nur Seiten in wiki/, „Nicht einlesen“ gilt auch für Claude."""
import re
import struct
import unicodedata
import unittest

from thebrain import sperren
from thebrain.scan import rule_matcher

NFD = lambda text: unicodedata.normalize("NFD", text)


def utf16(text: str) -> str:
    raw = text.encode("utf-16-le", "surrogatepass")
    return "".join(map(chr, struct.unpack(f"<{len(raw) // 2}H", raw)))


def matches(pattern: str, rel: str) -> bool:
    """So vergleicht Claude Code 2.1.355, am echten Programm nachgeprüft: wie eine .gitignore, ab dem Startordner, ohne
    Groß- und Kleinschreibung, Zeichen für Zeichen in UTF-16. Passt ein Muster auf einen Ordner, gilt es für alles darin.
    In einer Auswahl wie [x-z] zählt hier jedes Zeichen einzeln, weil Python „i“ und das türkische „ı“ sonst gleichsetzt."""
    assert pattern.startswith("/"), pattern
    out, rest = "", utf16(pattern[1:])
    while rest:
        for token, regex in (("**/", "(?:.*/)?"), ("**", ".+"), ("*", "[^/]*"), ("?", "[^/]")):
            if rest.startswith(token):
                out, rest = out + regex, rest[len(token):]
                break
        else:
            if rest[0] == "[":
                end = rest.index("]")
                out, rest = out + "(?!/)" + rest[:end + 1], rest[end + 1:]
            else:
                out, rest = out + f"(?i:{re.escape(rest[0])})", rest[1:]
    parts = utf16(rel).split("/")
    return any(re.fullmatch(out, "/".join(parts[:k])) for k in range(1, len(parts) + 1))


class WriteTests(unittest.TestCase):
    def locked(self, rel):
        return any(matches(p, rel) for p in sperren.WRITE)

    def test_everything_beside_the_wiki(self):
        """Auch was es noch gar nicht gibt: Eine neue CLAUDE.local.md würde Claude in jeder Sitzung lesen."""
        for rel in ("AGENTS.md", "CLAUDE.md", "CLAUDE.local.md", "raw/rechnung.pdf", "Raw/neu.md", "INDEX.md", ".mcp.json",
                    ".claude/settings.json", "Kommentare/wiki/dach.md", "wissen/x.md", "wikinger/x.md", "w", "wi", "wik", "w/x.md",
                    "wi.md", "wik/x.md", "wiki.md", "wiki alt/x.md", "Wein/x.md", "WEIN.md", "ärger/x.md", NFD("Übrig.md"),
                    "🧠 Kopf/x.md", "_x.md", "#x.md", "~x.md", "[x].md", "(alt)/x.md", " leer.md", "zettel.md", "日本.md"):
            self.assertTrue(self.locked(rel), rel)

    def test_pages_are_free(self):
        for rel in ("wiki/start.md", "WIKI/Technik/Ofen.md", "wiki/v1.2 notiz.md", "wiki/neuer Ordner/tief/x.md", "wiki/raw/r.md",
                    "wiki/🧠.md", "wiki/csv/liste.md", NFD("wiki/Küche.md")):
            self.assertFalse(self.locked(rel), rel)

    def test_attachments_and_hidden_files_in_the_wiki(self):
        for rel in ("wiki/foto.png", "wiki/bilder/FOTO.JPG", "wiki/technik/tab.csv", "wiki/plan.pdf", "wiki/seite.html",
                    "wiki/tafel.canvas", "wiki/.versteckt.md", "wiki/.obsidian/app.json", "wiki/technik/.git/config"):
            self.assertTrue(self.locked(rel), rel)

    def test_no_instructions_in_the_wiki(self):
        """CLAUDE.local.md läse Claude Code beim nächsten Mal als Anweisung. „claude.md“ kann eine Seite über Claude sein."""
        for rel in ("wiki/CLAUDE.local.md", "wiki/technik/claude.local.md"):
            self.assertTrue(self.locked(rel), rel)
        self.assertFalse(self.locked("wiki/technik/claude.md"))


class ReadTests(unittest.TestCase):
    def hidden(self, rel, rules, brain=""):
        return any(matches(p, rel) for p in sperren.hidden(rules, brain))

    def test_forms_of_the_rules(self):
        """„/pfad/“ gilt ab dem eingebundenen Ordner, alles andere überall, mit „/“ am Ende nur für Ordner."""
        self.assertEqual(sperren.hidden(["/Haus/wiki/Alt/", "Privat/", "*.geheim.md", ""], "Haus"),
                         ["/wiki/Alt/**", "/**/Privat/**", "/**/*.geheim.md", "/**/*.geheim.md/**"])
        self.assertEqual(sperren.hidden(["/Garten/wiki/", "/Haus/"], "Haus"), [], "liegt neben dem Brain oder ist es selbst")
        self.assertEqual(sperren.hidden(["/Kommentare/"], ""), ["/Kommentare/**"])
        self.assertEqual(sperren.hidden(["Haus/Privat/"], "Haus"), ["/Privat/**", "/**/Haus/Privat/**"])
        self.assertEqual(sperren.hidden(["Haus/Privat/"], "Familie/Haus"), ["/Privat/**", "/**/Haus/Privat/**"])

    def test_the_same_as_everywhere_else(self):
        """Was die App selbst nicht einliest (scan.rule_matcher), ist auch für Claude gesperrt, und umgekehrt."""
        rules = ("Haus/Privat/", "raw/privat/", "/Haus/wiki/geheim.md", "Privat", "Privat/**", "**/Privat/", "Haus/**/Alt/", "raw/*.pdf",
                 "Priv*/", "privat/", "/haus/WIKI/alt/", "Notizen (alt)/", "./Privat/", "*.tmp.md", "/Haus/raw/")
        paths = ("Privat/a.md", "wiki/Privat/tief/a.md", "raw/privat/a.md", "raw/a.md", "raw/scan.pdf", "raw/tief/scan.pdf", "wiki/geheim.md",
                 "wiki/tief/geheim.md", "wiki/Alt/a.md", "wiki/tief/Alt/a.md", "Notizen (alt)/a.md", "wiki/x.tmp.md", "wiki/start.md")
        for brain in ("Haus", ""):
            for rule in rules:
                for rel in paths:
                    inside = rule_matcher([rule])(f"{brain}/{rel}" if brain else rel)
                    self.assertEqual(self.hidden(rel, [rule], brain), inside, (brain, rule, rel))

    def test_what_they_hide(self):
        rules = ["/Haus/wiki/Alt/", "Privat/", "*.geheim.md"]
        for rel in ("wiki/Alt/x.md", "wiki/Alt/tief/x.pdf", "Privat/x.md", "wiki/personen/privat/x.md", "wiki/a.geheim.md", "b.geheim.md"):
            self.assertTrue(self.hidden(rel, rules, "Haus"), rel)
        for rel in ("wiki/x.md", "wiki/technik/Alt/x.md", "wiki/Privatpost.md", "wiki/geheim.md", "Alt/x.md"):
            self.assertFalse(self.hidden(rel, rules, "Haus"), rel)

    def test_special_characters(self):
        """Klammern beenden die Regel oder bedeuten eine Auswahl, deshalb steht dort „?“ für ein beliebiges Zeichen."""
        self.assertEqual(sperren.hidden(["Notizen (alt)/", "/a[1]/b#c/", "$x/"], ""),
                         ["/**/Notizen ?alt?/**", "/a?1?/b?c/**", "/a?/b?c/**", f"/a?{sperren._MARK}/b?c/**", "/**/?x/**"])
        self.assertIn("/**/?*.md", sperren.hidden(["[!a]*.md"], ""))
        self.assertTrue(self.hidden("wiki/Notizen (alt)/x.md", ["Notizen (alt)/"]))

    def test_umlauts_in_both_spellings(self):
        """Auf der Platte kann „ü“ ein Zeichen sein oder zwei, und Claude Code unterscheidet das."""
        got = sperren.hidden(["Entwürfe/"], "")
        self.assertEqual(got, ["/**/Entwürfe/**", NFD("/**/Entwürfe/**")])
        for name in ("Entwürfe", NFD("Entwürfe")):
            self.assertTrue(self.hidden(f"wiki/{name}/x.md", ["Entwürfe/"]))
        self.assertEqual(sperren.hidden(["/Küche/wiki/Alt/"], "Küche"), ["/wiki/Alt/**"])
        self.assertEqual(sperren.hidden(["/küche/wiki/Alt/"], "Küche"), ["/wiki/Alt/**"])

    def test_every_folder_can_have_its_own_spelling(self):
        """Der obere Ordner kam vom Mac, den unteren hat die NAS angelegt."""
        for upper in ("Verträge", NFD("Verträge")):
            for lower in ("Löhne", NFD("Löhne")):
                self.assertTrue(self.hidden(f"wiki/{upper}/{lower}/x.md", ["Verträge/Löhne/"]))

    def test_one_sign_can_be_two(self):
        for rule, names, free in (("B?ro/", ("Büro", NFD("Büro"), "Bäro"), "Bistro"), ("B[uü]ro/", ("Buro", NFD("Büro")), "Bistro"),
                                  ("? Akten/", ("🗂 Akten", "x Akten"), "Akten"), ("Müll/", (NFD("Müll"),), "Modell")):
            for name in names:
                self.assertTrue(self.hidden(f"wiki/{name}/x.md", [rule]), (rule, name))
            self.assertFalse(self.hidden(f"wiki/{free}/x.md", [rule]), (rule, free))
        self.assertLess(len(sperren.hidden(["?" * 30 + "/"], "")), 5, "sonst wären es Milliarden")


if __name__ == "__main__":
    unittest.main()
