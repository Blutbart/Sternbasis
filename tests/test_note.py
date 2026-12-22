import unicodedata
import unittest

from thebrain.note import parse_frontmatter, parse_note

TK = ["titel", "title"]
GK = ["tags"]


def parse(text, path="n.md"):
    raw = text if isinstance(text, bytes) else text.encode("utf-8")
    return parse_note(path, raw, TK, GK)


class NoteTests(unittest.TestCase):
    def test_title_from_frontmatter_key(self):
        n = parse("---\ntitel: Haus\n---\n# Andere\ntext")
        self.assertEqual(n.title, "Haus")
        self.assertEqual(n.id, "n")

    def test_title_fallback_heading_then_filename(self):
        self.assertEqual(parse("text\n# Überschrift\nmehr", "x/Datei.md").title, "Überschrift")
        self.assertEqual(parse("nur text", "x/Datei.md").title, "Datei")

    def test_tags_frontmatter_and_inline(self):
        n = parse("---\ntags: [rad, Sport]\n---\nText #sport #pv und 5 #1abc")
        self.assertEqual(n.tags, ["pv", "rad", "Sport"])

    def test_tags_block_list_and_comma_text(self):
        self.assertEqual(parse("---\ntags:\n  - b\n  - \"a\"\n---\nx").tags, ["a", "b"])
        self.assertEqual(parse("---\ntags: eins, zwei\n---\nx").tags, ["eins", "zwei"])

    def test_inline_list_keeps_commas_inside_quotes(self):
        n = parse("---\nquellen: [\"raw/Bericht, Teil 2.pdf\", '[[notiz]]', raw/b.md]\ntags: [\"a, b\", c]\n---\nx")
        self.assertEqual(n.frontmatter["quellen"], ["raw/Bericht, Teil 2.pdf", "[[notiz]]", "raw/b.md"])
        self.assertEqual(n.tags, ["a, b", "c"])

    def test_tags_not_in_code_or_headings(self):
        n = parse("# Titel #kopf\n```\n#code\n```\n`#inline` echt #ok [[a#abschnitt]]")
        self.assertEqual(n.tags, ["ok"])

    def test_links_alias_heading_embed(self):
        n = parse("[[a|b]] [[c#x]] ![[bild.png]] [[#lokal]]")
        self.assertEqual([(l.target, l.alias) for l in n.links], [("a", "b"), ("c", None)])
        self.assertEqual(n.embeds, ["bild.png"])

    def test_markdown_relative_link(self):
        n = parse("[t](../y/Ziel%20A.md) [w](https://x.de/a.md) ![i](b.png)", "x/n.md")
        self.assertEqual([l.target for l in n.links], ["y/Ziel A"])

    def test_ignores_code_blocks(self):
        n = parse("```\n[[nein]]\n```\n`[[auch nein]]` [[ja]]")
        self.assertEqual([l.target for l in n.links], ["ja"])

    def test_nfc_link_target(self):
        nfd = unicodedata.normalize("NFD", "Über Größe")
        n = parse(f"[[{nfd}]]")
        self.assertEqual(n.links[0].target, "Über Größe")
        self.assertTrue(unicodedata.is_normalized("NFC", n.links[0].target))

    def test_broken_frontmatter_no_crash(self):
        n = parse("---\ntitel: Offen\nkein ende\n# Heading")
        self.assertIn("Kopfbereich nicht geschlossen", n.warnings)
        self.assertEqual(n.title, "Heading")
        _, _, warn = parse_frontmatter("---\nx: 1\n")
        self.assertEqual(warn, ["Kopfbereich nicht geschlossen"])

    def test_non_utf8_no_crash(self):
        n = parse(b"\xff\xfe# T")
        self.assertIn("kein UTF-8", n.warnings)
        self.assertTrue(n.title)

    def test_bom_removed(self):
        n = parse(b"\xef\xbb\xbf---\ntitel: A\n---\nx")
        self.assertEqual(n.title, "A")

    def test_empty_file(self):
        n = parse(b"", "Leer.md")
        self.assertEqual((n.title, n.words, n.size), ("Leer", 0, 0))

    def test_words_without_frontmatter(self):
        self.assertEqual(parse("---\ntitel: A B C\n---\neins zwei drei").words, 3)

    def test_frontmatter_parsing(self):
        data, rest, warn = parse_frontmatter('---\na: "x y"\nb: [1, "z"]\n---\nRest')
        self.assertEqual(data, {"a": "x y", "b": ["1", "z"]})
        self.assertEqual((rest, warn), ("Rest", []))


class Stage7NoteTests(unittest.TestCase):
    def test_props_and_sections_parsed(self):
        text = ("---\ntitel: Haus\naktualisiert: 2030-01-02\ntags: [a, b]\nlang: " + "x" * 300 + "\n---\n"
                "# Haus\n\nEinleitung\n\n## Offene Widersprüche\n- Zahl A\n### Detail\ntext\n"
                "```\n## kein Abschnitt\n```\n## Ende\n- [x] erledigt\n- [X] auch\n- [ ] offen\n")
        n = parse(text)
        self.assertEqual(n.props["titel"], "Haus")
        self.assertEqual(n.props["aktualisiert"], "2030-01-02")
        self.assertEqual(n.props["tags"], "a, b")
        self.assertEqual(len(n.props["lang"]), 200)
        heads = [(lv, h, line, end) for lv, h, line, end, _ in n.sections]
        # Zeilen zählen in der Datei (Kopf hat 6 Zeilen)
        self.assertEqual(heads, [(1, "Haus", 7, 21), (2, "Offene Widersprüche", 11, 17), (3, "Detail", 13, 17),
                                 (2, "Ende", 18, 21)])
        self.assertEqual(n.sections[1][4], "- Zahl A\n### Detail\ntext\n```\n## kein Abschnitt\n```")
        self.assertEqual(n.done_tasks, [(19, "erledigt"), (20, "auch")])
        self.assertEqual(n.tasks, [(21, "offen")])
        self.assertGreater(n.chars, 20)
        self.assertEqual(parse("---\nx: 1\n---\n  kurz \n").chars, 4)
        long = parse("# A\n" + "y" * 5000)
        self.assertEqual(len(long.sections[0][4]), 4096)


if __name__ == "__main__":
    unittest.main()


class CleanTitleTests(unittest.TestCase):
    def test_title_html_entities(self):
        self.assertEqual(parse('---\ntitel: "Plan&#32;A"\n---\n').title, "Plan A")
        self.assertEqual(parse("# Fisch &amp; Chips\n").title, "Fisch & Chips")
        self.assertEqual(parse("# &amp;#32;Haus\n").title, "Haus")

    def test_title_strips_markdown(self):
        self.assertEqual(parse("# **Haus** [[Garten|Beet]]\n").title, "Haus Beet")
        self.assertEqual(parse("# `Code` und [Link](http://x) __fett__ [[Ziel]]\n").title,
                         "Code und Link fett Ziel")

    def test_title_c_sharp(self):
        self.assertEqual(parse("# C#\n").title, "C#")

    def test_filename_title_not_cleaned(self):
        self.assertEqual(parse("text", path="a/**b**.md").title, "**b**")

    def test_clean_title_function(self):
        from thebrain.note import clean_title
        self.assertEqual(clean_title("  a \t  b  "), "a b")


class NoteStage5Tests(unittest.TestCase):
    def test_note_review_date_parsed(self):
        n = parse("---\nwiedervorlage: 2026-12-24\n---\n# A")
        self.assertEqual(n.review, "2026-12-24")
        self.assertEqual(n.warnings, [])
        self.assertEqual(parse("# ohne").review, "")
        # anderer Feldname
        n = parse_note("n.md", b"---\nfollowup: '2027-01-02'\n---\nx", TK, GK, review_key="FollowUp")
        self.assertEqual(n.review, "2027-01-02")

    def test_note_review_invalid_warns(self):
        for bad in ("morgen", "2026-13-01", "2026-02-30", "24.12.2026"):
            n = parse(f"---\nwiedervorlage: {bad}\n---\nx")
            self.assertEqual(n.review, "", bad)
            self.assertEqual(len(n.warnings), 1, bad)
            self.assertIn("Wiedervorlage", n.warnings[0])
        self.assertEqual(parse("---\nwiedervorlage:\n---\nx").warnings, [])

    def test_tasks_open_only_outside_code(self):
        text = ("---\ntitel: T\n---\n# T\n- [ ] offen eins\n- [x] erledigt\n  * [ ]  eingerückt  \n"
                "```\n- [ ] im Code\n```\n- [ ]\n+ [ ] plus\n1. [ ] nummeriert\n")
        n = parse(text)
        # Zeilennummern zählen ab 1 in der ganzen Datei (mit Kopf)
        self.assertEqual(n.tasks, [(5, "offen eins"), (7, "eingerückt"), (12, "plus"), (13, "nummeriert")])
