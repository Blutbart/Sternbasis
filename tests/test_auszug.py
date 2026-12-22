"""Kurztexte aus Seiten: schlichter Text, Anfang einer Seite, Ausschnitt um einen Treffer."""
import unittest

from thebrain.auszug import extract, plain, plain_start

BODY = """# Titel

Siehe [[haus/ofen|Ofen]], [[dach]] und [Karte](https://x.org/a).

## Werte

- [ ] **fett** und `code`
1. mein_name, *schräg* und _auch_

> zitiert <b>hier</b>

| A | B |
|---|--:|
| 1 | 2 |

![[bild.png]]
```
weg
```
"""


class PlainTests(unittest.TestCase):
    def test_text_as_it_is_read(self):
        self.assertEqual(plain(BODY), "Siehe Ofen, dach und Karte. fett und code mein_name, schräg und auch zitiert hier A B 1 2")

    def test_with_headings_but_without_the_title(self):
        self.assertEqual(plain(BODY, headings=True),
                         "Siehe Ofen, dach und Karte. Werte: fett und code mein_name, schräg und auch zitiert hier A B 1 2")
        self.assertEqual(plain("Vorweg.\n\n# Was nun?\n\nJa.\n", headings=True), "Vorweg. Was nun? Ja.")

    def test_start_ends_at_a_word(self):
        self.assertEqual(plain_start("# T\n\neins zwei, drei vier", 11), "eins zwei…")
        self.assertEqual(plain_start("# T\n\neins zwei"), "eins zwei")


class ExtractTests(unittest.TestCase):
    def test_starts_with_the_sentence_of_the_hit(self):
        near = "Am besten gelingen sie im Gewächshaus, vorgezogen ab Mitte März. Danach geht es ins Freie."
        marked = near.replace("Gewächshaus", "<mark>Gewächshaus</mark>")
        self.assertEqual(extract("Kurz vorweg. " + near, "gewachshaus"), "Kurz vorweg. " + marked)
        self.assertEqual(extract("Vorweg steht hier ein Satz, der nichts zur Sache tut und lang genug ist, damit er wegfällt. " + near, "gewachshaus"), marked)

    def test_every_word_by_its_beginning(self):
        self.assertEqual(extract("Dächer und Ziegelwerk, nicht Hausdach", "zieg DACH"),
                         "<mark>Dächer</mark> und <mark>Ziegelwerk</mark>, nicht Hausdach")

    def test_long_text_is_cut_between_words(self):
        text = "wort " * 100 + "Treffer " + "ende " * 100
        cut = extract(text, "treffer")
        self.assertTrue(cut.startswith("… wort ") and cut.endswith(" ende …"), cut)
        self.assertIn(" <mark>Treffer</mark> ", cut)
        self.assertLess(len(cut), 200)

    def test_without_a_hit_the_beginning(self):
        self.assertEqual(extract("Eins & zwei.", "nichts"), "Eins &amp; zwei.")
        self.assertEqual(extract("Eins", "?!"), "Eins")
        self.assertEqual(extract("", "x"), "")

    def test_everything_else_is_escaped(self):
        self.assertEqual(extract('a < b & "c" haus', "haus"), "a &lt; b &amp; &quot;c&quot; <mark>haus</mark>")

    def test_for_the_terminal(self):
        self.assertEqual(extract("Das Haus & Dach", "haus", marks=("[", "]"), quote=str), "Das [Haus] & Dach")

    def test_a_very_long_word_does_not_break_it(self):
        self.assertIn("<mark>" + "x" * 400 + "</mark>", extract("a " + "x" * 400 + " b", "xx"))

    def test_letters_that_grow_in_lower_case(self):
        self.assertEqual(extract("İstanbul und Haus", "haus"), "İstanbul und <mark>Haus</mark>")
