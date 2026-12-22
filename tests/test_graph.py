import json
import random
import unicodedata
import unittest

from thebrain.config import VaultConfig
from thebrain.graph import build_graph, cluster_labels, cluster_map, dump_json, resolve_links
from thebrain.note import parse_note


def N(path, text=""):
    return parse_note(path, text.encode("utf-8"), ["titel"], ["tags"])


VAULT = VaultConfig(id="t", name="Testtresor", path="/tmp/x")


class GraphTests(unittest.TestCase):
    def test_resolve_by_basename_case_insensitive(self):
        res = resolve_links([N("a/Quelle.md", "[[ziel]]"), N("b/Ziel.md")])
        self.assertEqual(res.edges, [("a/Quelle", "b/Ziel")])

    def test_embedded_page_counts_as_link(self):
        res = resolve_links([N("a.md", "![[Tabelle]] ![[Tabelle#Kopf|breit]] ![[bild.png]] ![[plan.canvas]] ![[fehlt]]"), N("x/Tabelle.md")])
        self.assertEqual(res.edges, [("a", "x/Tabelle")])
        self.assertEqual(res.broken, [("a", "fehlt")])    # fehlende Bilder und fremde Dateien sind keine fehlenden Seiten

    def test_resolve_nfd_file_nfc_link(self):
        nfd = unicodedata.normalize("NFD", "Über Größe")
        text = f"[[{nfd}]]"
        res = resolve_links([N("q.md", text), N("Über Größe.md")])
        self.assertEqual(res.edges, [("q", "Über Größe")])
        res2 = resolve_links([N("q.md", "[[Über Größe]]"), N(nfd + ".md")])
        self.assertEqual(len(res2.edges), 1)

    def test_resolve_path_suffix(self):
        res = resolve_links([N("q.md", "[[a/b]]"), N("x/a/b.md"), N("y/b.md")])
        self.assertEqual(res.edges, [("q", "x/a/b")])
        self.assertEqual(res.ambiguous, [])

    def test_ambiguous_prefers_same_folder(self):
        res = resolve_links([N("a/x.md", "[[index]]"), N("a/index.md"), N("b/index.md")])
        self.assertEqual(res.edges, [("a/x", "a/index")])
        self.assertEqual(len(res.ambiguous), 1)
        amb = res.ambiguous[0]
        self.assertEqual(amb["chosen"], "a/index")
        self.assertEqual(amb["candidates"], ["a/index", "b/index"])
        self.assertEqual((amb["source"], amb["target"]), ("a/x", "index"))

    def test_page_of_the_own_wiki_wins_without_question(self):
        # Zwei Brains haben beide einen Index, und ein Original heißt oft wie seine Quellenseite. Beides ist eindeutig.
        notes = [N("Privat/wiki/garten/tomaten.md", "[[index]] [[saatgut]]"), N("Privat/AGENTS.md", "[[saatgut]]"),
                 N("Privat/wiki/index.md"), N("Verein/wiki/index.md"),
                 N("Privat/raw/saatgut.md"), N("Privat/wiki/quellen/saatgut.md")]
        res = resolve_links(notes)
        self.assertEqual(res.ambiguous, [])
        self.assertEqual(res.edges, [("Privat/AGENTS", "Privat/wiki/quellen/saatgut"),
                                     ("Privat/wiki/garten/tomaten", "Privat/wiki/index"),
                                     ("Privat/wiki/garten/tomaten", "Privat/wiki/quellen/saatgut")])

    def test_same_name_twice_in_one_wiki_stays_ambiguous(self):
        res = resolve_links([N("wiki/garten/a.md", "[[plan]]"), N("wiki/garten/plan.md"), N("wiki/haus/plan.md")])
        self.assertEqual([(a["chosen"], a["candidates"]) for a in res.ambiguous],
                         [("wiki/garten/plan", ["wiki/garten/plan", "wiki/haus/plan"])])

    def test_ambiguous_tie_alphabetical(self):
        res = resolve_links([N("q.md", "[[index]]"), N("b/index.md"), N("a/index.md")])
        self.assertEqual(res.edges, [("q", "a/index")])

    def test_broken_link_recorded(self):
        res = resolve_links([N("q.md", "[[gibtsnicht]]")])
        self.assertEqual(res.broken, [("q", "gibtsnicht")])
        self.assertEqual(res.edges, [])

    def test_no_self_edges_no_duplicates(self):
        res = resolve_links([N("q.md", "[[q]] [[z]] [[z|alias]]"), N("z.md")])
        self.assertEqual(res.edges, [("q", "z")])

    def test_cluster_folder_and_root_label(self):
        notes = [N("a/b/n.md", "#x"), N("r.md")]
        v1 = VaultConfig(id="t", name="Testtresor", path="/tmp/x", cluster_min_size=1)
        self.assertEqual(cluster_map(notes, v1), {"a/b/n": "a/b", "r": ""})
        vt = VaultConfig(id="t", name="Testtresor", path="/tmp/x", cluster_mode="tag")
        self.assertEqual(cluster_map(notes, vt), {"a/b/n": "x", "r": ""})
        g = build_graph(v1, notes, resolve_links(notes))
        labels = {c["id"]: c["label"] for c in g["clusters"]}
        self.assertEqual(labels, {"": "Testtresor", "a/b": "b"})
        self.assertEqual(g["stats"]["clusters"], 2)

    def test_graph_content(self):
        notes = [N("a.md", "[[b]] [[fehlt]]"), N("b.md", "[[a]]")]
        g = build_graph(VAULT, notes, resolve_links(notes))
        self.assertEqual(g["stats"], {"notes": 2, "edges": 2, "broken": 1, "ambiguous": 0, "clusters": 1})
        by_id = {n["id"]: n for n in g["nodes"]}
        self.assertEqual((by_id["a"]["in"], by_id["a"]["out"]), (1, 1))
        self.assertEqual(g["edges"], [["a", "b"], ["b", "a"]])
        self.assertEqual(g["broken"], [["a", "fehlt"]])

    def test_graph_deterministic(self):
        notes = [N("a/x.md", "[[index]] [[c]]"), N("a/index.md"), N("b/index.md", "[[x]]"),
                 N("c.md", "#t [[a/index]]"), N("d.md", "[[nix]]")]
        g1 = dump_json(build_graph(VAULT, notes, resolve_links(notes)))
        g2 = dump_json(build_graph(VAULT, notes, resolve_links(notes)))
        shuffled = notes[:]
        random.Random(1).shuffle(shuffled)
        g3 = dump_json(build_graph(VAULT, shuffled, resolve_links(shuffled)))
        self.assertEqual(g1, g2)
        self.assertEqual(g1, g3)
        self.assertTrue(g1.endswith("\n"))
        json.loads(g1)


def V(**kw):
    return VaultConfig(id="t", name="Testtresor", path="/tmp/x", **kw)


class ClusterTests(unittest.TestCase):
    def test_cluster_depth_two(self):
        notes = [N(f"a/b/c/n{i}.md") for i in range(3)]
        self.assertEqual(set(cluster_map(notes, V()).values()), {"a/b"})

    def test_small_cluster_merges_into_parent(self):
        notes = [N("a/x/1.md")] + [N(f"a/y/{i}.md") for i in range(3)] + [N(f"a/{i}.md") for i in range(2)]
        m = cluster_map(notes, V())
        self.assertEqual(m["a/x/1"], "a")
        self.assertEqual({m[f"a/y/{i}"] for i in range(3)}, {"a/y"})
        self.assertEqual(m["a/0"], "a")

    def test_merge_climbs_to_root(self):
        notes = [N("a/x/1.md"), N("r.md")]
        self.assertEqual(cluster_map(notes, V()), {"a/x/1": "", "r": ""})

    def test_duplicate_labels_get_parent(self):
        notes = [N(f"p/wiki/{i}.md") for i in range(3)] + [N(f"q/wiki/{i}.md") for i in range(3)]
        m = cluster_map(notes, V())
        labels = cluster_labels(set(m.values()), "Testtresor")
        self.assertEqual(labels, {"p/wiki": "p / wiki", "q/wiki": "q / wiki"})

    def test_duplicate_labels_deeper(self):
        labels = cluster_labels(["a/x/wiki", "b/x/wiki", "c", ""], "T")
        self.assertEqual(labels, {"a/x/wiki": "a / x / wiki", "b/x/wiki": "b / x / wiki", "c": "c", "": "T"})

    def test_label_clash_with_vault_name(self):
        labels = cluster_labels(["", "Projekte/Garten", "x"], "Garten")
        self.assertEqual(labels, {"": "Garten", "Projekte/Garten": "Projekte / Garten", "x": "x"})

    def test_graph_uses_merged_clusters(self):
        notes = [N("a/x/1.md")] + [N(f"q/wiki/{i}.md") for i in range(3)]
        g = build_graph(V(), notes, resolve_links(notes))
        self.assertEqual([(c["id"], c["label"], c["count"]) for c in g["clusters"]],
                         [("", "Testtresor", 1), ("q/wiki", "wiki", 3)])


if __name__ == "__main__":
    unittest.main()


class LinkIndexTests(unittest.TestCase):
    def test_link_index_matches_resolve_links(self):
        from tests.test_indexer import FILES
        from thebrain.graph import LinkIndex
        notes = [parse_note(unicodedata.normalize("NFC", p), c if isinstance(c, bytes) else c.encode("utf-8"),
                            ["titel"], ["tags"]) for p, c in FILES.items()]
        notes += [N("q.md", "[[a/b]] [[index]] [[x.md]]"), N("x/a/b.md"), N("y/b.md"), N("x.md")]
        res = resolve_links(notes)
        li = LinkIndex([n.id for n in notes])
        edges = set()
        for n in notes:
            for link in n.links:
                chosen, _ = li.resolve_note(n.id, link.target)
                if chosen and chosen != n.id:
                    edges.add((n.id, chosen))
        self.assertEqual(sorted(edges), res.edges)
        self.assertEqual(li.resolve_note("q", "gibtsnicht"), (None, []))
        self.assertEqual(li.resolve_note("eins/x", "index"), ("eins/index", ["eins/index", "zwei/index"]))

    def test_resolve_asset_nearest_folder(self):
        from thebrain.graph import LinkIndex
        li = LinkIndex(["b/n"], ["a/bild.png", "b/bild.png"])
        self.assertEqual(li.resolve_asset("b/n", "bild.png"), "b/bild.png")
        self.assertEqual(li.resolve_asset("c/n", "Bild.PNG"), "a/bild.png")
        self.assertIsNone(li.resolve_asset("b/n", "bild"))
        self.assertIsNone(li.resolve_asset("b/n", "fehlt.png"))

    def test_resolve_asset_relative_path(self):
        from thebrain.graph import LinkIndex
        li = LinkIndex(["a/n"], ["a/img/x.png", "img/x.png", "tief/c/img/y.png"])
        self.assertEqual(li.resolve_asset("a/n", "img/x.png"), "a/img/x.png")
        self.assertEqual(li.resolve_asset("z/n", "img/x.png"), "img/x.png")
        self.assertEqual(li.resolve_asset("a/n", "../img/x.png"), "img/x.png")
        self.assertEqual(li.resolve_asset("a/n", "img/y.png"), "tief/c/img/y.png")
        nfd = unicodedata.normalize("NFD", "Ä/Bild 1.png")
        li2 = LinkIndex(["n"], ["Ä/Bild 1.png"])
        self.assertEqual(li2.resolve_asset("n", nfd), "Ä/Bild 1.png")
