import json
import unittest
from datetime import date

from thebrain import brains, vorlagen
from thebrain.config import VaultConfig
from thebrain.graph import resolve_links
from thebrain.note import parse_note

DAY = lambda y, m, d: (date(y, m, d) - date(1970, 1, 1)).days
MTIME = 1_900_000_000.0


def page(title, erstellt="", aktualisiert="", quellen="[]", body=""):
    head = f"---\ntitel: {title}\n"
    head += f"erstellt: {erstellt}\n" if erstellt else ""
    head += f"aktualisiert: {aktualisiert}\n" if aktualisiert else ""
    return head + f"quellen: {quellen}\n---\n# {title}\n{body}\n"


BRAIN = {
    "Zuhause/AGENTS.md": "# Zuhause: Regeln für Claude\n\n**Worum es geht:** Haus und Garten.\n\n  - `leer/`: Noch leer\n",
    "Zuhause/CLAUDE.md": "@AGENTS.md\n",
    "Zuhause/wiki/start.md": page("Start", "2029-01-01", body="[[heizung]]"),
    "Zuhause/wiki/index.md": "# Index\n\n## Küche & Bad\n\n- [[herd]]\n\n## Haus\n\n- [[heizung]]\n- [[dach]]\n",
    "Zuhause/wiki/log.md": "# Log\n\n## [2029-03-04] neu | Dach\n\n[[dach]] angelegt.\n\n## [2029-04-01] neu | Dach\n\n[[dach]] ergänzt.\n",
    "Zuhause/wiki/haus/heizung.md": page("Heizung", "2029-02-01", "2029-12-24", body="[[dach]] [[heizung-anleitung]]"),
    "Zuhause/wiki/haus/dach.md": page("Dach", body="[[heizung]]"),
    "Zuhause/wiki/kueche-bad/herd.md": page("Herd", "2029-05-05"),
    "Zuhause/wiki/buecher/roman.md": page("Lieblingsbücher", "2029-06-01"),
    "Zuhause/wiki/einzeln.md": page("Einzeln", "2029-06-02"),
    "Zuhause/wiki/quellen/heizung-anleitung.md": page("Anleitung", "2029-02-01", quellen='["raw/2029/Anleitung Heizung.pdf"]'),
    "Zuhause/wiki/archiv/alt.md": page("Alt", "2028-01-01"),
    "Zuhause/raw/brief.md": "Lieber Kunde",
}
RAW = ["Zuhause/raw/2029/Anleitung Heizung.pdf", "Zuhause/raw/brief.md", "Zuhause/raw/neu.docx"]


def build(files, raw=(), first_seen=None, old=None, vault=None):
    vault = vault or VaultConfig(id="v", name="Wissen", path="/x")
    notes = []
    for path, text in files.items():
        n = parse_note(path, text.encode("utf-8"), vault.title_keys, vault.tag_keys)
        n.mtime = MTIME
        notes.append(n)
    return brains.build(vault, notes, resolve_links(notes).edges, list(raw), first_seen or {}, old)


def names(view, key):
    return [row[1] for row in view[key]]


class FindTests(unittest.TestCase):
    def test_finds_brains_and_the_whole_folder(self):
        data, _ = build({**BRAIN, "Notizen/a.md": "# A\n", "40 Büro/CLAUDE.md": "1. Regel\n", "40 Büro/wiki/start.md": "# S\n",
                         "Vorlage/wiki/x.md": "ohne Regeln"})
        got = [(b["id"], b["name"], b["purpose"], b["kind"]) for b in data["list"]]
        self.assertEqual(got, [("40 Büro", "Büro", "", "brain"), ("Zuhause", "Zuhause", "Haus und Garten.", "brain"),
                               ("*", "Ganzer Ordner", "", "folder")])

    def test_the_folder_itself_is_a_brain(self):
        files = {k.removeprefix("Zuhause/"): v for k, v in BRAIN.items()}
        data, _ = build(files)
        self.assertEqual([(b["id"], b["name"]) for b in data["list"]], [("", "Zuhause")])
        files["Projekte/a.md"] = "# A\n"  # gehört nicht zum Brain, bleibt aber erreichbar
        data, _ = build(files)
        self.assertEqual([b["id"] for b in data["list"]], ["", "*"])

    def test_folder_without_brain(self):
        data, _ = build({"Reise/a.md": "# A\n", "Reise/b.md": "# B\n", "10 Rezepte/c.md": "# C\n", "README.md": "# Lies\n"})
        self.assertEqual([b["id"] for b in data["list"]], ["*"])
        v = data["views"]["*"]
        self.assertEqual([a["name"] for a in v["areas"]], ["Reise", "Rezepte"])
        self.assertEqual(names(v, "core"), ["Lies"])

    def test_single_top_folder_is_opened(self):
        data, _ = build({"Alles/Reise/a.md": "# A\n", "Alles/Musik/b.md": "# B\n"})
        self.assertEqual([a["name"] for a in data["views"]["*"]["areas"]], ["Musik", "Reise"])

    def test_flat_and_empty_folder(self):
        data, _ = build({f"n{i}.md": f"# N{i}\n" for i in range(9)})
        v = data["views"]["*"]
        self.assertEqual([(a["name"], a["count"]) for a in v["areas"]], [("Einzelne Seiten", 9)])
        data, _ = build({})
        self.assertEqual((data["list"][0]["id"], data["views"]["*"]["pages"]), ("*", []))


class ViewTests(unittest.TestCase):
    def setUp(self):
        self.data, self.lage = build(BRAIN, RAW, {"Zuhause/wiki/einzeln": "2029-07-07"})
        self.v = self.data["views"]["Zuhause"]

    def row(self, name):
        for key in ("pages", "core", "sources"):
            for r in self.v[key]:
                if r[1] == name:
                    return r
        raise LookupError(name)

    def test_pages_are_sorted_into_their_kind(self):
        self.assertEqual(sorted(names(self.v, "pages")), ["Dach", "Einzeln", "Heizung", "Herd", "Lieblingsbücher"])
        self.assertEqual(names(self.v, "core"), ["Start", "Index", "Log"])
        self.assertEqual(names(self.v, "sources"), ["Anleitung"])
        self.assertEqual(names(self.v, "archive"), ["Alt"])
        self.assertEqual(self.v["originals"], RAW)

    def test_area_names_and_order(self):
        # Reihenfolge und Namen aus dem Index, dann aus den Regeln, sonst aus dem Ordnernamen mit Umlaut aus den Titeln
        self.assertEqual([(a["key"], a["name"], a["count"]) for a in self.v["areas"]],
                         [("kueche-bad", "Küche & Bad", 1), ("haus", "Haus", 2), ("buecher", "Bücher", 1),
                          ("leer", "Noch leer", 0), ("wiki", "Ohne Bereich", 1)])
        self.assertEqual(len({a["color"] for a in self.v["areas"]}), 5)

    def test_every_page_has_a_seat_in_its_area(self):
        for r in self.v["pages"]:
            self.assertEqual(ord(self.v["region"][r[3]]) - 65, r[2])

    def test_dates(self):
        self.assertEqual(self.row("Heizung")[4:6], [DAY(2029, 2, 1), DAY(2029, 12, 24)])
        self.assertEqual(self.row("Dach")[4], DAY(2029, 3, 4))       # erste Nennung im Log
        self.assertEqual(self.row("Einzeln")[4], DAY(2029, 6, 2))
        files = {"a/x.md": "# X\n", "a/y.md": "---\nstand: 2029-09-09\n---\n", "a/z.md": "---\nerstellt: 0001-01-01\n---\n"}
        rows = {r[0]: r for r in build(files, first_seen={"a/x": "2029-08-08"})[0]["views"]["*"]["pages"]}
        self.assertEqual((rows["a/x"][4], rows["a/y"][4]), (DAY(2029, 8, 8), DAY(2029, 9, 9)))
        self.assertEqual(rows["a/z"][4], brains.day_of(MTIME))      # unsinniges Datum zählt nicht

    def test_words(self):
        rows = self.v["pages"] + self.v["core"] + self.v["sources"]
        self.assertEqual({len(r) for r in rows}, {8})
        files = {"a/x.md": "Das sind genau fünf Wörter.\n", "a/leer.md": ""}
        self.assertEqual({r[0]: r[7] for r in build(files)[0]["views"]["*"]["pages"]}, {"a/x": 5, "a/leer": 0})

    def test_links(self):
        rows = self.v["pages"] + self.v["core"] + self.v["sources"]
        got = {frozenset((rows[a][1], rows[b][1])) for a, b in zip(self.v["links"][::2], self.v["links"][1::2])}
        self.assertIn(frozenset(("Heizung", "Dach")), got)
        self.assertIn(frozenset(("Heizung", "Anleitung")), got)
        self.assertIn(frozenset(("Start", "Heizung")), got)
        self.assertNotIn(frozenset(("Log", "Dach")), got)            # das Log nennt jede Seite
        self.assertEqual(len(self.v["links"]) // 2, len(got))        # hin und zurück zählt einmal
        self.assertEqual(self.row("Heizung")[6], 5)                  # Verweise: Dach hin und zurück, Quelle, Start, Index

    def test_originals(self):
        self.assertEqual(self.v["roots"], [[len(self.v["pages"]) + len(self.v["core"]), 0]])
        self.assertEqual([self.v["originals"][i] for i in self.v["loose"]], ["Zuhause/raw/brief.md", "Zuhause/raw/neu.docx"])

    def test_original_named_only_in_the_text_counts_as_used(self):
        files = {**BRAIN, "Zuhause/wiki/haus/dach.md": page("Dach", body="Aus `raw/neu.docx` und [[raw/brief]].")}
        v = build(files, RAW)[0]["views"]["Zuhause"]
        self.assertEqual(v["loose"], [])

    def test_stays_the_same_when_read_again(self):
        again, lage = build(BRAIN, RAW, {"Zuhause/wiki/einzeln": "2029-07-07"}, json.loads(json.dumps(self.lage)))
        self.assertEqual((again, lage), (self.data, self.lage))

    def test_new_area_gets_its_own_colour(self):
        files = {**BRAIN, "Zuhause/wiki/garten/rose.md": page("Rose", "2029-08-01")}
        v = build(files, RAW, None, self.lage)[0]["views"]["Zuhause"]
        old = {a["key"]: a["color"] for a in self.v["areas"]}
        new = {a["key"]: a["color"] for a in v["areas"]}
        self.assertEqual({k: new[k] for k in old}, old)
        self.assertNotIn(new["garten"], old.values())

    def test_too_many_areas_are_put_together(self):
        files = {f"b{i:02}/{k}.md": "# x\n" for i in range(30) for k in range(1 + (i < 20))}
        v = build(files)[0]["views"]["*"]
        self.assertEqual(len(v["areas"]), brains.AREAS_MAX)
        self.assertEqual((v["areas"][-1]["name"], v["areas"][-1]["key"], v["areas"][-1]["color"]), ("Weitere", "+", -1))
        self.assertEqual(sum(a["count"] for a in v["areas"]), 50)

    def test_fresh_brain_shows_exactly_the_areas_it_was_made_with(self):
        areas = [("Haus", "haus"), ("Küche", "kueche")]
        files = {"A/AGENTS.md": vorlagen.agents("A", "Zweck", areas, "privat")}
        files |= {f"A/wiki/{p}.md": vorlagen.core_page(p, "A", "Zweck", areas, "2030-01-06") for p in vorlagen.CORE_PAGES}
        v = build(files)[0]["views"]["A"]
        self.assertEqual([(a["key"], a["name"], a["count"]) for a in v["areas"]], [("haus", "Haus", 0), ("kueche", "Küche", 0)])
        self.assertEqual(names(v, "core"), ["Start", "Index", "Log", "Meine Arbeitsregeln"])
        self.assertEqual((v["pages"], v["name"], v["purpose"]), ([], "A", "Zweck"))

    def test_sketch_shows_the_split_before_the_brain_exists(self):
        shown = brains.sketch([("Haus und Garten", "haus-und-garten"), ("Reisen", "reisen")])
        self.assertEqual([(a["key"], a["name"], a["count"], a["color"]) for a in shown["areas"]],
                         [("haus-und-garten", "Haus und Garten", 0, 0), ("reisen", "Reisen", 0, 1)])
        self.assertEqual(set(shown["region"]), {"A", "B"})
        self.assertEqual(set(brains.sketch([])["region"]), {"-"})

    def test_nested_brain_keeps_its_pages(self):
        files = {k.removeprefix("Zuhause/"): v for k, v in BRAIN.items()}
        files |= {"wiki/haus/innen/AGENTS.md": "# Innen: Regeln für Claude\n", "wiki/haus/innen/wiki/start.md": "# S\n",
                  "wiki/haus/innen/wiki/a/b.md": "# B\n"}
        data, _ = build(files)
        self.assertNotIn("B", names(data["views"][""], "pages"))
        self.assertEqual(names(data["views"]["wiki/haus/innen"], "pages"), ["B"])


if __name__ == "__main__":
    unittest.main()
