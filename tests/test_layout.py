import unittest

from thebrain import layout


def ids(prefix, n):
    return [f"{prefix}{i}" for i in range(n)]


def sizes(lay, areas):
    return {key: sum(1 for r in lay["region"] if r == key) for key, _ in areas}


class SeatTests(unittest.TestCase):
    def test_seats_have_neighbours_on_both_sides(self):
        seats = layout.seats()
        n = len(seats.pos)
        self.assertGreater(n, 1500)
        self.assertGreater(seats.back, 80)
        for i, near in enumerate(seats.near):
            for j in near:
                self.assertTrue(0 <= j < n and j != i)
                self.assertIn(i, seats.near[j])

    def test_every_start_of_the_list_is_spread_out(self):
        pos = layout.seats().pos
        d = lambda a, b: sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5
        for n, least in ((20, 0.22), (200, 0.07)):
            closest = min(d(pos[i], pos[j]) for i in range(n) for j in range(i))
            self.assertGreater(closest, least)


class ArrangeTests(unittest.TestCase):
    def check(self, lay, areas):
        """Jede Seite sitzt in ihrem Bereich."""
        for key, pages in areas:
            for p in pages:
                self.assertEqual(lay["region"][lay["pages"][p]], key)

    def test_same_input_same_result(self):
        areas = [("haus", ids("h", 40)), ("garten", ids("g", 12))]
        self.assertEqual(layout.arrange(areas), layout.arrange(areas))

    def test_every_seat_belongs_to_an_area_and_shares_follow_size(self):
        areas = [("a", ids("a", 120)), ("b", ids("b", 60)), ("c", ids("c", 60)), ("d", ids("d", 20))]
        lay = layout.arrange(areas)
        self.check(lay, areas)
        size = sizes(lay, areas)
        self.assertEqual(sum(size.values()), 2 * len(layout.seats().pos))
        self.assertGreater(size["a"], 1.6 * size["b"])
        self.assertGreater(size["d"], 100)

    def test_nobody_shares_a_seat_while_there_is_room(self):
        areas = [("a", ids("a", 900)), ("b", ids("b", 500))]
        lay = layout.arrange(areas)
        self.check(lay, areas)
        self.assertEqual(len(set(lay["pages"].values())), 1400)

    def test_empty_single_and_huge(self):
        lay = layout.arrange([])
        self.assertEqual((lay["pages"], set(lay["region"])), ({}, {""}))
        one = layout.arrange([("a", ["x"])])
        self.assertEqual(set(one["region"]), {"a"})
        huge = [("a", ids("a", 6000)), ("b", ids("b", 3))]
        lay = layout.arrange(huge)
        self.check(lay, huge)
        used = {}
        for s in lay["pages"].values():
            used[s] = used.get(s, 0) + 1
        self.assertLessEqual(max(used.values()), 3)

    def test_area_without_pages_gets_a_place(self):
        lay = layout.arrange([("a", ids("a", 30)), ("leer", [])])
        self.assertGreater(sizes(lay, [("leer", [])])["leer"], 50)

    def test_new_pages_leave_the_others_where_they_are(self):
        areas = [("a", ids("a", 50)), ("b", ids("b", 40))]
        old = layout.arrange(areas)
        more = [("a", ids("a", 55)), ("b", ids("b", 40))]
        new = layout.arrange(more, old)
        self.assertEqual(new["region"], old["region"])
        for p, seat in old["pages"].items():
            self.assertEqual(new["pages"][p], seat)
        self.check(new, more)
        self.assertEqual(len(set(new["pages"].values())), 95)

    def test_removed_page_frees_its_seat(self):
        areas = [("a", ids("a", 10))]
        old = layout.arrange(areas)
        new = layout.arrange([("a", ids("a", 9) + ["neu"])], old)
        self.assertNotIn("a9", new["pages"])
        self.assertEqual(len(set(new["pages"].values())), 10)

    def test_new_area_keeps_most_pages(self):
        areas = [("a", ids("a", 60)), ("b", ids("b", 50)), ("c", ids("c", 40))]
        old = layout.arrange(areas)
        more = areas + [("d", ids("d", 15))]
        new = layout.arrange(more, old)
        self.check(new, more)
        same = sum(1 for p, seat in old["pages"].items() if new["pages"][p] == seat)
        self.assertGreater(same, 75)  # von 150, die Grenzen verschieben sich nur

    def test_area_that_outgrew_its_place_gets_more(self):
        old = layout.arrange([("a", ids("a", 10)), ("b", ids("b", 10))])
        more = [("a", ids("a", 10)), ("b", ids("b", 300))]
        new = layout.arrange(more, old)
        size = sizes(new, more)
        self.assertGreater(size["b"], 3 * size["a"])
        self.check(new, more)

    def test_damaged_memory_is_ignored(self):
        areas = [("a", ids("a", 5))]
        good = layout.arrange(areas)
        for bad in ({}, {"region": 5}, {"region": ["a"], "pages": {}}, {"region": ["x"] * 3946, "pages": []},
                    {"region": good["region"], "pages": {"a0": 99999, "a1": "x", "a2": True}}, [], None):
            self.check(layout.arrange(areas, bad), areas)

    def test_back_seats(self):
        old = layout.spread(["q1", "q2", "q3"], layout.back_seats())
        self.assertEqual(len(set(old.values())), 3)
        new = layout.spread(["q0", "q1", "q3"], layout.back_seats(), old)
        self.assertEqual((new["q1"], new["q3"]), (old["q1"], old["q3"]))
        self.assertEqual(new["q0"], old["q2"])


if __name__ == "__main__":
    unittest.main()
