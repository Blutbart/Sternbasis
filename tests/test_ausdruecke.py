"""Suchausdrücke, die sich an ungewöhnlichem Text festfahren, halten die ganze App an. Jede dieser Seiten muss sofort durch sein."""
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CODE = """
import sys
from thebrain import auszug, brains, note, pflege, rules
from thebrain.graph import LinkIndex
from thebrain.render import RenderContext, render_markdown
N = 20_000
TEXTE = {
    "leere Zeilen": "Text\\n" + "  \\n" * N + "Ende",
    "Leerzeichen": "Text" + " " * N + "Ende\\n" + " " * N + "x",
    "Leerzeichen in der Überschrift": "# T\\n\\n## a" + " " * N + "b\\n",
    "Linie": "-" * N + "x\\n" + "| -- " * (N // 5) + "x",
    "Klammern": "[" * N + "\\n" + "![" * N + "\\n" + "[a](" * (N // 4) + "\\n" + "[[a|" * (N // 4),
    "Kopf": "---\\ntitel" + " " * N + "x\\n---\\n## [2030-01-06] a" + " " * N + "b",
    "Sternchen": "*a " * N + "_b " * N,
    "Regeln ohne log und Original": "# Regeln\\n\\n" + "1. Trage es in den Index ein. Nie löschen.\\n" * 2000,
    "Bereiche": "- `a/`" + " " * N + "\\n" + "- `" * N,
}
name = sys.argv[1]
if name == "?":
    print("\\n".join(TEXTE))
    sys.exit()
text = TEXTE[name]
auszug.plain(text), auszug.plain(text, headings=True), auszug.extract(text, "Ende")
note.parse_note("wiki/a.md", text.encode(), ["titel"], ["tags"])
rules.missing_topics(text), rules.contradictions(rules.parse(text))
list(brains._AREA_LINE.finditer(text))
pflege.log_entries(text), pflege.questions(text)
render_markdown(text, RenderContext("wiki/a", LinkIndex([], []), "/"))
"""


def run(name):
    return subprocess.run([sys.executable, "-c", CODE, name], cwd=REPO, capture_output=True, text=True, encoding="utf-8", timeout=30)


class SpeedTests(unittest.TestCase):
    def test_no_text_stops_the_app(self):
        names = run("?").stdout.splitlines()
        self.assertGreater(len(names), 5)
        for name in names:
            with self.subTest(name):
                p = run(name)
                self.assertEqual(p.returncode, 0, p.stderr)


if __name__ == "__main__":
    unittest.main()
