import time
import unittest

from thebrain.graph import LinkIndex
from thebrain.render import RenderContext, heading_slug, render_markdown


def R(text, source="n", notes=("n",), assets=()):
    ctx = RenderContext(source_id=source, links=LinkIndex(notes, assets), file_base="/api/v/t/file/")
    return render_markdown(text, ctx)


class BlockTests(unittest.TestCase):
    def test_headings_and_slugs(self):
        r = R("# Haus\n\n## Haus\n\n### Über Größe 2\n")
        self.assertIn('<h1 id="h-haus">Haus</h1>', r.html)
        self.assertIn('<h2 id="h-haus-2">Haus</h2>', r.html)
        self.assertIn('<h3 id="h-über-größe-2">Über Größe 2</h3>', r.html)
        self.assertEqual(r.headings, [(1, "Haus", "haus"), (2, "Haus", "haus-2"), (3, "Über Größe 2", "über-größe-2")])
        self.assertEqual(heading_slug("  A  b?! c "), "a-b-c")

    def test_heading_ids_have_prefix(self):
        # Überschriften dürfen keine ids der Oberfläche (tb-…) überdecken
        r = R("# tb-view\n## Suche\n")
        self.assertIn('<h1 id="h-tb-view">', r.html)
        self.assertIn('<h2 id="h-suche">', r.html)
        self.assertNotIn('id="tb-view"', r.html)
        self.assertEqual([h[2] for h in r.headings], ["tb-view", "suche"])

    def test_anchor_link_matches_prefixed_id(self):
        r = R("[[Ziel#Mein Teil]]\n\n[hier](#Mein%20Teil)\n\n## Mein Teil\n", notes=("n", "Ziel"))
        self.assertIn('href="#/seite/Ziel?a=mein-teil"', r.html)
        self.assertIn('href="#/seite/n?a=mein-teil"', r.html)
        self.assertIn('<h2 id="h-mein-teil">', r.html)
        self.assertEqual(r.headings[0][2], "mein-teil")

    def test_heading_c_sharp(self):
        r = R("# C#\n## Titel ##\n#tag kein Titel")
        self.assertIn(">C#</h1>", r.html)
        self.assertIn(">Titel</h2>", r.html)
        self.assertNotIn("<h1>tag", r.html)
        self.assertEqual(len(r.headings), 2)

    def test_paragraph_soft_break_br(self):
        r = R("eins\nzwei\n\ndrei")
        self.assertIn("<p>eins<br>\nzwei</p>", r.html)
        self.assertIn("<p>drei</p>", r.html)

    def test_fenced_code_escaped(self):
        r = R("```python\n<b>x</b>\n# kein Titel\n```\n~~~\nzwei\n~~~")
        self.assertIn('<pre><code class="lang-python">&lt;b&gt;x&lt;/b&gt;\n# kein Titel\n</code></pre>', r.html)
        self.assertIn("<pre><code>zwei\n</code></pre>", r.html)
        self.assertEqual(r.headings, [])

    def test_unclosed_fence_runs_to_end(self):
        r = R("```\ncode\nmehr")
        self.assertIn("<pre><code>code\nmehr\n</code></pre>", r.html)

    def test_indented_code(self):
        r = R("Text\n\n    code <a>\n    zwei\n\nNach")
        self.assertIn("<pre><code>code &lt;a&gt;\nzwei\n</code></pre>", r.html)

    def test_nested_lists_and_tasks(self):
        r = R("- eins\n  - zwei\n    - drei\n- [ ] offen\n- [x] erledigt\n\n1. a\n2. b\n\n3) c")
        h = r.html
        self.assertEqual(h.count("<ul>"), 3)
        self.assertIn("<li>eins<ul>", h.replace("\n", ""))
        self.assertIn('<li class="task"><input type="checkbox" disabled> offen</li>', h)
        self.assertIn('<li class="task"><input type="checkbox" disabled checked> erledigt</li>', h)
        self.assertIn("<ol>", h)
        self.assertIn('<ol start="3">', h)
        self.assertIn("<li>a</li>", h)

    def test_list_indented_code_not_code(self):
        r = R("- eins\n\n      noch eins")
        self.assertNotIn("<pre>", r.html)

    def test_blockquote_and_callout(self):
        r = R("> Zitat\n> > innen\n\n> [!warning] Achtung\n> Text\n\n> [!tip]- Zu\n> Inhalt\n\n> [!note]\n> x")
        h = r.html
        self.assertIn("<blockquote>", h)
        self.assertEqual(h.count("<blockquote>"), 2)
        self.assertIn('<div class="callout callout-warning">', h)
        self.assertIn('<div class="callout-title">Achtung</div>', h)
        self.assertIn('<details class="callout callout-tip">', h)
        self.assertIn('<summary class="callout-title">Zu</summary>', h)
        self.assertIn('<div class="callout-title">Note</div>', h)

    def test_table_alignment_and_escaped_pipe(self):
        r = R("| A | B | C |\n|:--|:-:|--:|\n| [[a\\|b]] | x |\n| 1 | 2 | 3 | 4 |\n\nDanach")
        h = r.html
        self.assertIn('<th class="al-l">A</th>', h)
        self.assertIn('<th class="al-c">B</th>', h)
        self.assertIn('<th class="al-r">C</th>', h)
        rows = h.split("<tr>")[2:]
        self.assertEqual(rows[0].count("<td"), 3)
        self.assertIn(">b</span></td>", rows[0])
        self.assertEqual(rows[1].count("<td"), 3)
        self.assertIn('<div class="table-wrap"><table>', h)
        self.assertIn("<p>Danach</p>", h)

    def test_setext_heading(self):
        r = R("Groß\n===\n\nKlein\n---\n\n---\n")
        self.assertIn('<h1 id="h-groß">Groß</h1>', r.html)
        self.assertIn('<h2 id="h-klein">Klein</h2>', r.html)
        self.assertIn("<hr>", r.html)

    def test_obsidian_comment_hidden(self):
        r = R("sichtbar %%geheim%% weiter\n%%\nblock geheim\n%%\nende\n```\n%%im code%%\n```")
        self.assertNotIn("geheim", r.html)
        self.assertIn("sichtbar", r.html)
        self.assertIn("ende", r.html)
        self.assertIn("%%im code%%", r.html)

    def test_no_style_attributes(self):
        r = R("| a |\n|:-:|\n| b |\n\n> [!info] x\n> y")
        self.assertNotIn("style=", r.html)

    def test_pathological_input_terminates(self):
        big = ("Ein ganz normaler Satz mit Wörtern und **fett** und [[Link]].\n" * 32000)
        for text in ["*" * 50000, "[" * 50000, "> " * 5000 + "x", "- " * 3000 + "x", "`" * 50000,
                     "|" * 50000, "#" * 50000, "_" * 50000, big]:
            t0 = time.perf_counter()
            r = R(text)
            self.assertIsInstance(r.html, str)
            self.assertLess(time.perf_counter() - t0, 30, text[:20])


if __name__ == "__main__":
    unittest.main()
