import csv
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from recall.export import import_json, to_csv, to_json, write_apkg
from recall.models import UNGROUNDED_LABEL
from recall.pipeline import build_deck
from recall.storage import Store
from tests.helpers import ROOT, build_sample


class Export(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store, cls.deck_id, cls.settings, _ = build_sample()
        cls.deck = cls.store.get_deck(cls.deck_id)
        cls.concepts = cls.store.concepts(cls.deck_id)
        cls.cards = cls.store.cards(cls.deck_id)

    def test_json_roundtrip_through_import(self):
        text = to_json(self.deck, self.concepts, self.cards)
        path = Path(tempfile.mkdtemp()) / "deck.json"
        path.write_text(text, encoding="utf-8")
        store = Store(":memory:")
        new_id = import_json(store, path)
        self.assertEqual(len(store.cards(new_id)), len(self.cards))
        self.assertEqual(store.get_deck(new_id).overview, self.deck.overview)
        self.assertTrue(store.get_deck(new_id).grounded)
        self.assertEqual([c.key for c in store.concepts(new_id)], [c.key for c in self.concepts])

    def test_import_rejects_foreign_files(self):
        path = Path(tempfile.mkdtemp()) / "x.json"
        path.write_text('{"hello": 1}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Cannot import"):
            import_json(Store(":memory:"), path)

    def test_csv_has_header_rows_and_excludes_pretests(self):
        rows = list(csv.DictReader(io.StringIO(to_csv(self.deck, self.concepts, self.cards))))
        self.assertEqual(len(rows), 35)
        self.assertNotIn("pretest", {r["type"] for r in rows})
        self.assertIn("Source-grounded", rows[0]["label"])
        self.assertTrue(all(r["excerpt"] for r in rows))

    def test_anki_package_contains_notes_with_excerpts_and_tags(self):
        path = Path(tempfile.mkdtemp()) / "deck.apkg"
        notes = write_apkg(self.deck, self.concepts, self.cards, path)
        self.assertEqual(notes, 35)
        with zipfile.ZipFile(path) as z:
            self.assertIn("collection.anki2", z.namelist())
            import sqlite3
            tmp = Path(tempfile.mkdtemp())
            z.extract("collection.anki2", tmp)
            db = sqlite3.connect(tmp / "collection.anki2")
            flds, tags = zip(*db.execute("SELECT flds, tags FROM notes").fetchall())
            db.close()
        self.assertTrue(any("{{c1::" in f for f in flds))
        self.assertTrue(all("Source:" in f for f in flds))
        self.assertTrue(any("unit-1" in t for t in tags))

    def test_ungrounded_deck_is_labelled_in_every_format(self):
        from recall.providers.replay import ReplayProvider
        from recall.llm import LLMClient
        from tests.helpers import temp_settings
        settings, store = temp_settings(), Store(":memory:")
        report = build_deck(LLMClient(ReplayProvider(settings)), store, settings, None, "compound interest")
        deck, concepts, cards = store.get_deck(report.deck_id), store.concepts(report.deck_id), store.cards(report.deck_id)
        self.assertEqual(json.loads(to_json(deck, concepts, cards))["label"], UNGROUNDED_LABEL)
        self.assertIn(UNGROUNDED_LABEL, to_csv(deck, concepts, cards))
        path = Path(tempfile.mkdtemp()) / "u.apkg"
        write_apkg(deck, concepts, cards, path)
        with zipfile.ZipFile(path) as z:
            import sqlite3
            tmp = Path(tempfile.mkdtemp())
            z.extract("collection.anki2", tmp)
            db = sqlite3.connect(tmp / "collection.anki2")
            flds = [r[0] for r in db.execute("SELECT flds FROM notes")]
            db.close()
        self.assertTrue(all("not source-grounded" in f for f in flds))

    def test_bundled_sample_deck_is_importable_and_consistent(self):
        store = Store(":memory:")
        deck_id = import_json(store, ROOT / "examples" / "sample_deck.json")
        self.assertEqual(len([c for c in store.cards(deck_id) if c.type != "pretest"]), 35)


if __name__ == "__main__":
    unittest.main()
