"""Suchen, wie man Deutsch schreibt. Die Beispiele sind erfunden, jede Seite steht für eine Art, etwas nicht zu finden."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from thebrain import woerter
from thebrain.note import parse_note
from thebrain.store import build_store, search

PAGES = {
    "solar": "Der Wechselrichter zeigt einen Fehler an.",
    "arzt": "Die nächste Impfung steht im Pass.",
    "bank": "Die Kontoauszüge liegen im Ordner.",
    "heizung": "Angebote für eine Luftwärmepumpe vergleichen.",
    "rad": "Der neue Fahrradhelm passt gut.",
    "abfall": "Die Müllabfuhr kommt donnerstags.",
    "gemeinde": "Der Straßenausbaubeitrag ist bezahlt.",
    "studio": "Den Vertrag zum Jahresende kündigen.",
    "verein": "Sportverein: Mitgliedsnummer 4711, Beitrag jährlich.",
    "verein2": "Der Musikverein probt freitags.",
    "leser": "Die Leserinnen treffen sich im Bücherhaus.",
    "auto": "Das Auto steht in der Garage.",
    "autos": "Zwei Autos, beide mit Automatik.",
}


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "index.sqlite"
        self.build(PAGES)

    def build(self, pages):
        notes = [parse_note(f"{name}.md", f"# Seite {name}\n\n{text}".encode(), ["titel"], ["tags"]) for name, text in pages.items()]
        build_store(self.db, notes, {n.id: "" for n in notes})

    def ids(self, query):
        return [r["id"] for r in search(self.db, query)]


class FindTests(Case):
    def test_other_endings(self):
        for query, page in (("Impfungen", "arzt"), ("Kontoauszug", "bank"), ("Kontoauszügen", "bank"), ("Wechselrichtern", "solar"),
                            ("gekündigt", "studio"), ("Leserin", "leser"), ("Beiträge", "verein")):
            self.assertEqual(self.ids(query)[:1], [page], query)

    def test_part_of_a_word(self):
        for query, page in (("Wärmepumpe", "heizung"), ("Wärmepumpen", "heizung"), ("Helm", "rad"), ("Helme", "rad")):
            self.assertEqual(self.ids(query), [page], query)

    def test_ae_and_ss(self):
        for query, page in (("Muellabfuhr", "abfall"), ("Mullabfuhr", "abfall"), ("strassenausbau", "gemeinde"), ("Straßenausbau", "gemeinde"),
                            ("Kontoauszuege", "bank")):
            self.assertEqual(self.ids(query), [page], query)

    def test_a_whole_question(self):
        self.assertEqual(self.ids("Welche Mitgliedsnummer hat der Sportverein?"), ["verein"])
        self.assertEqual(sorted(self.ids("Wo steht das Auto")), ["auto", "autos"])

    def test_typing_errors(self):
        for query, page in (("Wechselrihter", "solar"), ("Impufng", "arzt"), ("Garagge", "auto"), ("Strassenusbau", "gemeinde")):
            self.assertEqual(self.ids(query), [page], query)
        self.assertEqual(self.ids("Impft"), [])     # zu kurz, um am Anfang eines Wortes zu raten
        self.assertEqual(self.ids("4712"), [])

    def test_a_long_word_finds_its_last_part(self):
        self.assertEqual(self.ids("Firmenwagengarage"), ["auto"])

    def test_nearest_pages_if_no_page_has_every_word(self):
        found = search(self.db, "Sportverein Kegelbahn")
        self.assertEqual([(r["id"], r["stage"] == woerter.NEAR) for r in found], [("verein", True)])

    def test_every_word_still_counts(self):
        """Hat eine Seite alles, stehen die halben Treffer nicht daneben."""
        self.assertEqual(self.ids("Verein Beitrag"), ["verein"])

    def test_exact_hits_stay_on_top(self):
        self.build({"a": "Meldung vom Amt. Meldungen gibt es viele, noch mehr Meldungen.", "b": "Der Rauchmelder piept.", "c": "Ein Melder."})
        self.assertEqual(self.ids("Melder")[0], "c")
        self.assertEqual(self.ids("Rauchmelder"), ["b"])

    def test_short_words_do_not_match_inside(self):
        self.build({"a": "Das Rad ist rund.", "b": "Der Kamerad kommt.", "c": "Ein Fahrrad."})
        self.assertEqual(self.ids("Rad"), ["a"])

    def test_only_small_words(self):
        self.build({"a": "Wer das ist, weiß keiner.", "b": "Nichts davon."})
        self.assertEqual(self.ids("wer ist das"), ["a"])

    def test_marks_name_the_words_on_the_page(self):
        self.assertEqual(search(self.db, "Wärmepumpen")[0]["marks"], ["warmepumpen", "luftwarmepumpe"])
        self.assertIn("mitgliedsnummer", search(self.db, "Welche Mitgliedsnummer?")[0]["marks"])
        self.assertNotIn("welche", search(self.db, "Welche Mitgliedsnummer?")[0]["marks"])

    def test_strange_input(self):
        for query in ('"(*', "", " ", "AND OR NOT", "NEAR(a b)", "a-b", "'; DROP TABLE notes;--", "x " * 500, "ſ", "İ", "日本", "ß"):
            self.assertIsInstance(search(self.db, query), list, query)

    def test_a_new_index_brings_new_words(self):
        self.assertEqual(self.ids("Bohrmaschinen"), [])
        self.build({"neu": "Die Bohrmaschine ist da."})
        self.assertEqual(self.ids("Bohrmaschinen"), ["neu"])


class WordTests(unittest.TestCase):
    def test_same_stem(self):
        for one, other in (("vertrag", "vertragen"), ("vertrag", "vertrages"), ("vertrag", "vertrags"), ("haus", "hauser"), ("haus", "hausern"),
                           ("strasse", "strassen"), ("kind", "kindern"), ("gross", "grosseren"), ("schon", "schonsten"),
                           ("lehrerin", "lehrerinnen"), ("ergebnis", "ergebnisse"), ("auto", "autos"), ("kontrolle", "kontrollen")):
            self.assertEqual(woerter.stem(one), woerter.stem(other), (one, other))

    def test_other_words_keep_their_own_stem(self):
        for one, other in (("haus", "haut"), ("rechnung", "rechner"), ("gas", "gasse")):
            self.assertNotEqual(woerter.stem(one), woerter.stem(other), (one, other))

    def test_one_error(self):
        for word in ("pumpe", "umpe", "ppumpe", "pmupe", "pumpa"):
            self.assertTrue(woerter.near("pumpe", word), word)
        for word in ("pump er", "punkte", "mupep", "pu"):
            self.assertFalse(woerter.near("pumpe", word), word)

    def test_file_names(self):
        self.assertTrue(woerter.fits("Welche Rechnungen vom Muellwerk?", "2026-03 Rechnung Müllwerk.pdf"))
        self.assertFalse(woerter.fits("Rechnung Wasserwerk", "2026-03 Rechnung Müllwerk.pdf"))
        self.assertFalse(woerter.fits("", "a.pdf"))


if __name__ == "__main__":
    unittest.main()
