import tempfile
import unittest
from pathlib import Path

from recall.cache import DiskCache, make_key


class Cache(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.cache = DiskCache(self.dir)

    def test_roundtrip_and_miss(self):
        key = make_key("p", "m", "prompt")
        self.assertIsNone(self.cache.get(key))
        self.cache.set(key, {"a": [1, 2], "b": "é"})
        self.assertEqual(self.cache.get(key), {"a": [1, 2], "b": "é"})

    def test_keys_depend_on_every_part_unambiguously(self):
        self.assertNotEqual(make_key("a", "bc"), make_key("ab", "c"))
        self.assertEqual(make_key("a", "b"), make_key("a", "b"))

    def test_corrupt_entry_reads_as_miss(self):
        key = make_key("x")
        self.cache.set(key, {"ok": True})
        next(self.dir.rglob("*.json")).write_text("{broken", encoding="utf-8")
        self.assertIsNone(self.cache.get(key))

    def test_persists_across_instances_and_leaves_no_temp_files(self):
        key = make_key("persist")
        self.cache.set(key, [1])
        self.assertEqual(DiskCache(self.dir).get(key), [1])
        self.assertEqual(list(self.dir.rglob("*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
