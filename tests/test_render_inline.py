import time
import unicodedata
import unittest

from thebrain.graph import LinkIndex
from thebrain.render import RenderContext, render_markdown

NOTES = ("n", "Haus", "ordner/Über Größe", "ordner/sub/Ziel", "Ä b#c?")
ASSETS = ("bilder/Bild 1.png", "bilder/plan.pdf", "ordner/foto.jpg")


def R(text, source="n", remote=False):
    ctx = RenderContext(source_id=source, links=LinkIndex(NOTES, ASSETS), file_base="/api/v/t/file/",
                        allow_remote_images=remote)
    return render_markdown(text, ctx).html


class InlineTests(unittest.TestCase):
    def test_emphasis_and_intraword_underscore(self):
        h = R("**fett** __auch__ *kursiv* _ital_ ~~weg~~ ==gelb== snake_case_name a*b*c")
        self.assertIn("<strong>fett</strong>", h)
        self.assertIn("<strong>auch</strong>", h)
        self.assertIn("<em>kursiv</em>", h)
        self.assertIn("<em>ital</em>", h)
        self.assertIn("<del>weg</del>", h)
        self.assertIn("<mark>gelb</mark>", h)
        self.assertIn("snake_case_name", h)
        self.assertIn("a<em>b</em>c", h)

    def test_nested_emphasis(self):
        self.assertIn("<strong>fett <em>und</em> mehr</strong>", R("**fett *und* mehr**"))

    def test_code_span_not_parsed(self):
        h = R("`**nicht** [[x]] <b>` und ``a ` b``")
        self.assertIn("<code>**nicht** [[x]] &lt;b&gt;</code>", h)
        self.assertIn("<code>a ` b</code>", h)

    def test_backslash_escape(self):
        self.assertIn("*kein*", R("\\*kein\\*"))
        self.assertNotIn("<em>", R("\\*kein\\*"))

    def test_wikilink_resolved_alias_anchor(self):
        h = R("[[Haus#Über Größe|hier]]")
        self.assertIn('<a class="wl" href="#/seite/Haus?a=über-größe" data-note="Haus">hier</a>', h)
        h = R("[[Ziel]] [[#Abschnitt Eins]]", source="ordner/x")
        self.assertIn('href="#/seite/ordner/sub/Ziel" data-note="ordner/sub/Ziel">Ziel</a>', h)
        self.assertIn('href="#/seite/ordner/x?a=abschnitt-eins"', h)
        self.assertIn(">Abschnitt Eins</a>", h)

    def test_wikilink_broken(self):
        self.assertIn('<span class="wl broken" title="Seite nicht gefunden">Fehlt</span>', R("[[Fehlt]]"))

    def test_wikilink_umlaut_nfd(self):
        nfd = unicodedata.normalize("NFD", "Über Größe")
        h = R(f"[[{nfd}]]")
        self.assertIn('data-note="ordner/Über Größe"', h)
        self.assertIn('href="#/seite/ordner/%C3%9Cber%20Gr%C3%B6%C3%9Fe"', h)

    def test_wikilink_special_chars_id_encoded(self):
        h = R("[[Ä b#c?]]")
        # „#“ trennt den Abschnitt ab: Ziel „Ä b“ fehlt → kaputt, aber kein Absturz
        self.assertIn("wl", h)
        h = R("[Text](%C3%84%20b%23c%3F.md)")
        self.assertIn('href="#/seite/%C3%84%20b%23c%3F"', h)

    def test_table_wikilink_alias(self):
        h = R("| A | B |\n|---|---|\n| [[Haus\\|b]] | x |")
        self.assertIn('data-note="Haus">b</a></td>', h)

    def test_links_without_text_can_show_the_title(self):
        ctx = RenderContext("x", LinkIndex(NOTES, ASSETS), "/f/", title_of=lambda note_id: f"Titel von {note_id}")
        html = render_markdown("[[Haus]], [[Haus#Teil]], [[Haus|Hütte]], [[fehlt]]", ctx).html
        self.assertIn('data-note="Haus">Titel von Haus</a>', html)
        self.assertIn(">Titel von Haus &gt; Teil</a>", html)
        self.assertIn(">Hütte</a>", html)
        self.assertIn(">fehlt</span>", html)

    def test_relative_md_link_is_internal(self):
        h = R("[Ziel](sub/Ziel.md#Teil) [weg](../nix.md)", source="ordner/x")
        self.assertIn('<a class="wl" href="#/seite/ordner/sub/Ziel?a=teil" data-note="ordner/sub/Ziel">Ziel</a>', h)
        self.assertIn('class="wl broken"', h)

    def test_external_links(self):
        h = R('[Seite](https://example.org/a?b=1&c=2 "Titel") <https://x.org> mailto [m](mailto:a@b.c) https://y.org/p.')
        self.assertIn('<a class="ext" href="https://example.org/a?b=1&amp;c=2" rel="noopener" title="Titel">Seite</a>', h)
        self.assertIn('<a class="ext" href="https://x.org" rel="noopener">https://x.org</a>', h)
        self.assertIn('<a class="ext" href="mailto:a@b.c" rel="noopener">m</a>', h)
        self.assertIn('<a class="ext" href="https://y.org/p" rel="noopener">https://y.org/p</a>.', h)

    def test_image_embed_with_width(self):
        h = R("![[foto.jpg|300]] ![[plan.pdf]] ![[fehlt.png]]")
        self.assertIn('<img src="/api/v/t/file/ordner/foto.jpg" alt="foto.jpg" loading="lazy" width="300">', h)
        self.assertIn('<a class="file" href="/api/v/t/file/bilder/plan.pdf">plan.pdf</a>', h)
        self.assertIn('<span class="wl broken" title="Anhang nicht gefunden">fehlt.png</span>', h)

    def test_image_name_with_space_urlencoded(self):
        h = R("![[Bild 1.png]] ![Alt](../bilder/Bild%201.png)", source="ordner/x")
        self.assertIn('src="/api/v/t/file/bilder/Bild%201.png" alt="Bild 1.png"', h)
        self.assertIn('src="/api/v/t/file/bilder/Bild%201.png" alt="Alt"', h)

    def test_note_embed_is_link(self):
        h = R("![[Haus]]")
        self.assertIn('<a class="embed-note wl" href="#/seite/Haus" data-note="Haus">↪ Haus</a>', h)

    def test_remote_image_blocked(self):
        h = R("![Logo](https://x.org/l.png)")
        self.assertIn('<a class="ext remote-img" href="https://x.org/l.png" rel="noopener">Externes Bild öffnen: Logo</a>', h)
        self.assertNotIn("<img", h)
        self.assertIn('<img src="https://x.org/l.png"', R("![Logo](https://x.org/l.png)", remote=True))

    def test_dangerous_html_escaped(self):
        h = R("<script>alert(1)</script> <img src=x onerror=alert(1)> <a href=\"javascript:x\">k</a>")
        self.assertNotIn("<script", h)
        self.assertNotIn("<img", h)
        self.assertNotIn("<a href", h)
        self.assertIn("&lt;script&gt;", h)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", h)

    def test_javascript_link_not_linked(self):
        for url in ["javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html,x", "file:///etc/passwd", "vbscript:x"]:
            h = R(f"[klick]({url})")
            self.assertNotIn("<a", h, url)
            self.assertIn("klick", h)
        self.assertNotIn("<img", R("![x](data:image/png;base64,AAA)"))

    def test_attribute_injection_escaped(self):
        h = R('[x](https://a.org/"onmouseover="alert(1)) [[Haus|"><b>]]')
        self.assertNotIn('"onmouseover', h)
        self.assertNotIn("<b>", h)

    def test_allowed_html_tags_kept(self):
        h = R("a<br>b <kbd>⌘</kbd> <sub>2</sub> <u>u</u> <kbd class=x>y</kbd>")
        self.assertIn("a<br>b", h)
        self.assertIn("<kbd>⌘</kbd>", h)
        self.assertIn("<sub>2</sub>", h)
        self.assertIn("&lt;kbd class=x&gt;", h)

    def test_url_with_balanced_parens(self):
        h = R("[Artikel](https://de.wikipedia.org/wiki/A_(B)) danach")
        self.assertIn('href="https://de.wikipedia.org/wiki/A_(B)"', h)
        self.assertIn("</a> danach", h)
        h = R("[x](https://a.de/a_(b_(c))) ende")
        self.assertIn('href="https://a.de/a_(b_(c))"', h)

    def test_url_unbalanced_paren_stops(self):
        h = R("[x](https://a.de/x) und (Klammer)")
        self.assertIn('href="https://a.de/x"', h)
        self.assertIn("</a> und (Klammer)", h)
        h = R("[x](https://a.de/a_(b) rest")
        self.assertIn('href="https://a.de/a_(b"', h)
        self.assertIn("</a> rest", h)

    def test_unclosed_details_escaped(self):
        h = R("<details>\n<summary>Mehr</summary>\nText\n\nRest der Notiz")
        self.assertNotIn("<details>", h)
        self.assertIn("&lt;details&gt;", h)
        self.assertIn("<summary>Mehr</summary>", h)
        self.assertIn("Rest der Notiz", h)
        h = R("Text </details> und </u> weiter")
        self.assertNotIn("</details>", h)
        self.assertIn("&lt;/details&gt;", h)
        self.assertIn("&lt;/u&gt;", h)
        h = R("**<u>a** b</u>")
        self.assertNotIn("<u>", h)
        self.assertNotIn("</u>", h)

    def test_closed_details_kept(self):
        h = R("<details>\n<summary>Mehr</summary>\nText\n</details>")
        self.assertIn("<details>", h)
        self.assertIn("</details>", h)
        self.assertIn("<summary>Mehr</summary>", h)
        self.assertIn("a<br>b <u>x</u>", R("a<br>b <u>x</u>"))

    def test_tags(self):
        h = R("Text #idee und #projekt/a aber nicht a#b oder &#32;")
        self.assertIn('<span class="tag">#idee</span>', h)
        self.assertIn('<span class="tag">#projekt/a</span>', h)
        self.assertNotIn('#b</span>', h)

    def test_unclosed_brackets_terminate(self):
        for text in ["[[" * 20000, "[" * 50000, "![[" * 10000, "](" * 20000, "**a" * 20000,
                     "`" * 30001, "<" * 50000, "_a" * 30000, "[x](" * 20000, "==" * 25001 + "x"]:
            t0 = time.perf_counter()
            self.assertIsInstance(R(text), str)
            self.assertLess(time.perf_counter() - t0, 10, text[:10])


class LinearTimeTests(unittest.TestCase):
    def test_many_unclosed_openers_one_far_closer(self):
        for text in ["[[a " * 200000 + "]]", "![[a " * 200000 + "]]", "[a](x " * 200000 + ")",
                     "[a " * 300000 + "](x)"]:
            t0 = time.perf_counter()
            R(text)
            self.assertLess(time.perf_counter() - t0, 5, text[:8])


def RL(text, first=1):
    ctx = RenderContext(source_id="n", links=LinkIndex(NOTES, ASSETS), file_base="/api/v/t/file/")
    return render_markdown(text, ctx, first_line=first).html


class BlockLineTests(unittest.TestCase):
    def test_render_block_lines(self):
        text = ("# Titel\n\nErster Absatz\nzweite Zeile\n\n%% Kommentar %%\nNach Kommentar\n\n```py\nx = 1\n```\n\n"
                "> Zitat\n> weiter\n\nSetext\n---\n")
        h = RL(text, first=4)  # Kopf mit drei Zeilen davor
        self.assertIn('<h1 id="h-titel" data-l="4">', h)
        self.assertIn('<p data-l="6">Erster Absatz', h)
        self.assertIn('<p data-l="10">Nach Kommentar', h)
        self.assertIn('<pre data-l="12"><code class="lang-py">', h)
        self.assertIn('<blockquote data-l="16">', h)
        self.assertIn('<p data-l="16">Zitat', h)
        self.assertIn('data-l="19">Setext</h2>', h)
        self.assertNotIn("data-l", R(text))  # ohne first_line wie bisher

    def test_render_lines_in_lists_and_tables(self):
        text = ("- eins\n- [x] zwei\n  - innen\n\n1. a\n\n   Absatz im Punkt\n\n| A | B |\n|---|---|\n| 1 | 2 |\n"
                "| 3 | 4 |\n\n> [!note] Hinweis\n> Text\n")
        h = RL(text)
        self.assertIn('<li data-l="1">eins</li>', h)
        self.assertIn('<li class="task" data-l="2"><input type="checkbox" disabled checked> zwei', h)
        self.assertIn('<li data-l="3">innen</li>', h)
        self.assertIn('<li data-l="5">', h)
        self.assertIn('<p data-l="7">Absatz im Punkt</p>', h)
        self.assertIn('<thead><tr data-l="9">', h)
        self.assertIn('<tr data-l="11"><td>1</td>', h)
        self.assertIn('<tr data-l="12"><td>3</td>', h)
        self.assertIn('class="callout callout-note" data-l="14"', h)


if __name__ == "__main__":
    unittest.main()
