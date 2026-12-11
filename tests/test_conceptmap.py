import unittest

from recall.conceptmap import assign_units, slugify, to_mermaid, topological_order


class TopologicalOrder(unittest.TestCase):
    def test_prerequisites_come_first(self):
        result = topological_order(["c", "b", "a"], {"c": ["b"], "b": ["a"]})
        self.assertEqual(result.order, ["a", "b", "c"])
        self.assertEqual(result.dropped_edges, [])

    def test_ties_keep_original_order(self):
        self.assertEqual(topological_order(["x", "y", "z"], {}).order, ["x", "y", "z"])

    def test_diamond(self):
        order = topological_order(["d", "b", "c", "a"], {"d": ["b", "c"], "b": ["a"], "c": ["a"]}).order
        self.assertEqual(order[0], "a")
        self.assertEqual(order[-1], "d")

    def test_cycle_is_broken_and_reported(self):
        result = topological_order(["a", "b", "c"], {"a": ["c"], "b": ["a"], "c": ["b"]})
        self.assertEqual(sorted(result.order), ["a", "b", "c"])
        self.assertEqual(len(result.dropped_edges), 1)

    def test_cycle_does_not_disturb_unrelated_nodes(self):
        result = topological_order(["a", "b", "x", "y"], {"a": ["b"], "b": ["a"], "y": ["x"]})
        self.assertLess(result.order.index("x"), result.order.index("y"))
        self.assertEqual(len(result.order), 4)

    def test_unknown_and_self_prerequisites_are_ignored(self):
        result = topological_order(["a", "b"], {"a": ["a", "ghost"], "b": ["a", "a"]})
        self.assertEqual(result.order, ["a", "b"])
        self.assertEqual(result.dropped_edges, [])

    def test_empty(self):
        self.assertEqual(topological_order([], {}).order, [])


class Units(unittest.TestCase):
    def test_assign_units(self):
        self.assertEqual(assign_units(["a", "b", "c", "d"], 3), {"a": 1, "b": 1, "c": 1, "d": 2})
        with self.assertRaises(ValueError):
            assign_units(["a"], 0)

    def test_slugify(self):
        self.assertEqual(slugify("Rule of 72!"), "rule-of-72")
        self.assertEqual(slugify("???"), "concept")

    def test_mermaid_contains_edges_and_escapes_labels(self):
        text = to_mermaid(["a", "b"], {"a": 'A "quoted" [x]', "b": "B"}, {"b": ["a"]}, {"a": 1, "b": 1})
        self.assertIn("c0 --> c1", text)
        self.assertNotIn('"quoted"', text)
        self.assertTrue(text.startswith("flowchart TD"))


if __name__ == "__main__":
    unittest.main()
