import copy
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from recall.chunking import chunk_text
from recall.config import Settings
from recall.ingest import IngestError, Source, load_source
from recall.llm import LLMClient
from recall.providers.replay import ReplayProvider
from recall.pipeline import _normalise_concepts, build_deck, extract_concepts
from recall.storage import Store
from recall.validation import SourceIndex, check_grounding
from tests.helpers import ROOT, SAMPLE_SOURCE, ScriptedProvider, build_sample, temp_settings

FIXTURE = json.loads((ROOT / "examples" / "sample_llm_output.json").read_text(encoding="utf-8"))


class SampleBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store, cls.deck_id, cls.settings, cls.report = build_sample()

    def test_counts_and_no_rejections(self):
        self.assertEqual((self.report.concepts, self.report.cards, self.report.pretests), (7, 35, 7))
        self.assertEqual(self.report.dropped, [])

    def test_concepts_are_in_prerequisite_order_and_united(self):
        concepts = self.store.concepts(self.deck_id)
        position = {c.key: c.position for c in concepts}
        for c in concepts:
            for p in c.prerequisites:
                self.assertLess(position[p], c.position)
        self.assertEqual([c.unit for c in concepts], [1, 1, 1, 2, 2, 2, 3])

    def test_every_card_excerpt_appears_in_source(self):
        deck = self.store.get_deck(self.deck_id)
        index = SourceIndex(deck.source_text)
        cards = self.store.cards(self.deck_id)
        self.assertTrue(deck.grounded)
        for card in cards:
            self.assertTrue(card.grounded)
            self.assertTrue(check_grounding(card.excerpt, index).ok, card.front)

    def test_overview_and_mermaid(self):
        deck = self.store.get_deck(self.deck_id)
        self.assertGreaterEqual(len(deck.overview["core_ideas"]), 5)
        self.assertTrue(deck.mermaid.startswith("flowchart TD"))
        self.assertIn("-->", deck.mermaid)

    def test_card_variety_and_procedural_content(self):
        cards = self.store.cards(self.deck_id)
        self.assertTrue({"qa", "cloze", "elaborate", "explain", "discriminate", "faded", "problem", "pretest"}
                        <= {c.type for c in cards})
        procedural = [c for c in self.store.concepts(self.deck_id) if c.kind == "procedural"]
        self.assertTrue(procedural and all(c.worked_example for c in procedural))


class Gates(unittest.TestCase):
    def run_with(self, mutate, topic=""):
        fx = copy.deepcopy(FIXTURE)
        mutate(fx)
        path = os.path.join(tempfile.mkdtemp(), "fx.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(fx, fh)
        os.environ["RECALL_REPLAY_FILE"] = path
        self.addCleanup(os.environ.pop, "RECALL_REPLAY_FILE", None)
        settings = temp_settings()
        store = Store(":memory:")
        report = build_deck(LLMClient(ReplayProvider(settings)), store, settings,
                            load_source(str(SAMPLE_SOURCE)) if not topic else None, topic)
        return store, report

    def test_fabricated_excerpt_is_dropped(self):
        def mutate(fx):
            fx["cards"]["Simple interest"]["cards"][1]["excerpt"] = "Banks secretly double all deposits every seven years"
        store, report = self.run_with(mutate)
        self.assertEqual(len(report.dropped), 1)
        self.assertIn("excerpt not found", report.dropped[0])
        self.assertEqual(report.cards, 34)

    def test_missing_excerpt_is_dropped_in_grounded_mode(self):
        def mutate(fx):
            fx["cards"]["Simple interest"]["cards"][0]["excerpt"] = ""
        _, report = self.run_with(mutate)
        self.assertIn("missing source excerpt", report.dropped[0])

    def test_non_atomic_card_is_dropped(self):
        def mutate(fx):
            fx["cards"]["Simple interest"]["cards"][1]["front"] = "List all the kinds of interest there are?"
        _, report = self.run_with(mutate)
        self.assertIn("asks for a list", report.dropped[0])

    def test_duplicate_questions_are_dropped(self):
        def mutate(fx):
            cards = fx["cards"]["Simple interest"]["cards"]
            cards.append(dict(cards[1]))
        _, report = self.run_with(mutate)
        self.assertTrue(any("duplicate" in d for d in report.dropped))

    def test_topic_only_mode_is_flagged_ungrounded(self):
        store, report = self.run_with(lambda fx: None, topic="compound interest")
        deck = store.get_deck(report.deck_id)
        self.assertFalse(deck.grounded)
        self.assertEqual(deck.source_text, "")
        cards = store.cards(report.deck_id)
        self.assertTrue(cards and all(not c.grounded and c.excerpt == "" for c in cards))
        self.assertEqual(report.dropped, [])

    def test_topic_mode_requires_topic(self):
        with self.assertRaises(ValueError):
            build_deck(LLMClient(ScriptedProvider([])), Store(":memory:"), Settings(), None, "")

    def test_prerequisite_cycle_is_reported_not_fatal(self):
        def mutate(fx):
            fx["concepts"]["concepts"][0]["prerequisites"] = ["Compound interest on debt"]
            fx["concepts"]["concepts"][6]["prerequisites"] = ["Principal and interest rate"]
        store, report = self.run_with(mutate)
        self.assertTrue(any("cycle" in w for w in report.warnings))
        self.assertEqual(report.concepts, 7)


class Ingest(unittest.TestCase):
    def test_file_loading_and_errors(self):
        self.assertIn("Compound", load_source(str(SAMPLE_SOURCE)).text)
        with self.assertRaisesRegex(IngestError, "not found"):
            load_source("missing.txt")

    def test_too_short(self):
        path = os.path.join(tempfile.mkdtemp(), "s.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("tiny")
        with self.assertRaisesRegex(IngestError, "too short"):
            load_source(path)

    def test_stdin(self):
        with mock.patch("sys.stdin", io.StringIO("word " * 100)):
            self.assertEqual(load_source("-").description, "stdin")


class MapReduce(unittest.TestCase):
    def test_long_source_is_chunked_then_merged(self):
        source = Source("Alpha is first. " * 30 + "\n\n" + "Beta is second. " * 30, "t")
        chunks = chunk_text(source.text, 300)
        self.assertGreater(len(chunks), 1)
        merged = {"concepts": [{"name": "Alpha", "summary": "a"},
                               {"name": "Beta", "summary": "b", "prerequisites": ["Alpha"]}]}
        provider = ScriptedProvider([{"concepts": [{"name": "Alpha", "summary": "a"}]} for _ in chunks] + [merged])
        out = extract_concepts(LLMClient(provider), source, "", Settings(chunk_chars=300), chunks, [])
        self.assertEqual([c["key"] for c in out], ["alpha", "beta"])
        self.assertEqual(out[1]["prerequisites"], ["alpha"])
        self.assertEqual(len(provider.prompts), len(chunks) + 1)
        self.assertIn("TASK: merge", provider.prompts[-1])

    def test_normalisation_dedupes_caps_and_drops_unknown_prerequisites(self):
        raw = [{"name": "A", "summary": "s"}, {"name": "a", "summary": "dup"},
               {"name": "B", "summary": "s", "prerequisites": ["A", "Ghost", "B"]}, {"name": "C", "summary": "s"}]
        out = _normalise_concepts(raw, 2)
        self.assertEqual([c["key"] for c in out], ["a", "b"])
        self.assertEqual(out[1]["prerequisites"], ["a"])


if __name__ == "__main__":
    unittest.main()
