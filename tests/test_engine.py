import random
import unittest

from recall.leech import LeechRepairError, repair_leech
from recall.llm import LLMClient
from recall.providers.replay import ReplayProvider
from recall.scheduler import AGAIN, EASY, GOOD, NEW, REVIEW
from recall.session import interleave
from tests.helpers import Clock, ScriptedProvider, sample_engine


def study_card(engine, session, card, grade, answer="my guess", confidence=2):
    engine.reveal(session, card, answer, confidence)
    return engine.answer(session, card, grade)


def master_unit(engine, clock, unit):
    """Answer every card in `unit` Good (twice for learning steps) until graduated."""
    cards = [c for c in engine.cards.values() if c.type != "pretest" and engine.by_key[c.concept_key].unit == unit]
    for card in cards:
        for _ in range(2):
            s = engine.start_study()
            s.queue, s.pending = [], []
            s.queue.append(card)
            c = s.next_card(clock())
            study_card(engine, s, c, GOOD)
            clock.advance(minutes=11)


class Interleaving(unittest.TestCase):
    def test_no_adjacent_same_group_when_avoidable_and_order_preserved(self):
        groups = {"a": [("a", i) for i in range(4)], "b": [("b", i) for i in range(4)], "c": [("c", i) for i in range(4)]}
        out = interleave(groups, random.Random(1))
        self.assertEqual(len(out), 12)
        self.assertTrue(all(x[0] != y[0] for x, y in zip(out, out[1:])))
        for key in groups:
            self.assertEqual([i for k, i in out if k == key], [0, 1, 2, 3])

    def test_single_group_and_empty(self):
        self.assertEqual(interleave({"a": [1, 2]}, random.Random(0)), [1, 2])
        self.assertEqual(interleave({}, random.Random(0)), [])

    def test_gates_hold_back_dependent_groups(self):
        groups = {"base": ["b1", "b2"], "adv": ["a1", "a2"]}
        for seed in range(10):
            out = interleave(groups, random.Random(seed), {"adv": {"base"}})
            self.assertLess(out.index("b1"), out.index("a1"))


class Gating(unittest.TestCase):
    def test_only_first_unit_is_open_at_start(self):
        e = sample_engine()
        self.assertEqual(e.unlocked_units(), 1)
        statuses = e.unit_statuses()
        self.assertEqual([s.unlocked for s in statuses], [True, False, False])
        session = e.start_study()
        self.assertTrue(session.queue)
        self.assertTrue(all(e.by_key[c.concept_key].unit == 1 for c in session.queue))

    def test_next_unit_unlocks_after_mastery(self):
        clock = Clock()
        e = sample_engine(clock)
        master_unit(e, clock, 1)
        self.assertGreaterEqual(e.unit_statuses()[0].mastery, 0.8)
        self.assertEqual(e.unlocked_units(), 2)

    def test_mastery_stability_threshold_is_configurable(self):
        clock = Clock()
        e = sample_engine(clock, mastery_min_stability=1000.0)
        master_unit(e, clock, 1)
        self.assertEqual(e.unlocked_units(), 1)

    def test_intro_flow(self):
        e = sample_engine()
        self.assertEqual(e.pending_intro(), 1)
        intro = e.intro(1)
        self.assertTrue(intro["pretests"] and all(p.type == "pretest" for p in intro["pretests"]))
        e.log_pretest(intro["pretests"][0].id, "no idea", 1)
        e.complete_intro(1)
        self.assertIsNone(e.pending_intro())
        self.assertEqual(len(e.store.reviews(e.deck_id, "pretest")), 1)

    def test_pretests_can_be_disabled(self):
        self.assertEqual(sample_engine(pretests=False).intro(1)["pretests"], [])


class RetrievalGate(unittest.TestCase):
    def test_cannot_grade_before_attempt_and_confidence(self):
        e = sample_engine()
        s = e.start_study()
        card = s.next_card(e.clock())
        with self.assertRaises(ValueError):
            e.answer(s, card, GOOD)
        with self.assertRaises(ValueError):
            e.reveal(s, card, "   ", 2)
        with self.assertRaises(ValueError):
            e.reveal(s, card, "guess", 7)

    def test_answer_updates_state_and_logs_full_review(self):
        e = sample_engine()
        s = e.start_study()
        card = s.next_card(e.clock())
        study_card(e, s, card, GOOD, "x", 3)
        self.assertNotEqual(e.states[card.id].state, NEW)
        rows = e.store.reviews(e.deck_id, "study")
        self.assertEqual((rows[0]["grade"], rows[0]["confidence"], rows[0]["user_answer"], rows[0]["state_before"]),
                         (GOOD, 3, "x", "new"))
        self.assertGreater(rows[0]["stability_after"], 0)

    def test_state_persists_in_database(self):
        e = sample_engine()
        s = e.start_study()
        card = s.next_card(e.clock())
        study_card(e, s, card, EASY)
        self.assertEqual(e.store.states(e.deck_id)[card.id].state, REVIEW)


class Sessions(unittest.TestCase):
    def test_daily_new_card_limit(self):
        e = sample_engine(new_cards_per_day=4, session_minutes=999)
        self.assertEqual(len(e.start_study().queue), 4)
        s = e.start_study()
        for _ in range(4):
            card = s.next_card(e.clock())
            study_card(e, s, card, EASY)
        self.assertEqual(e.new_budget(e.clock()), 0)
        self.assertEqual(e.start_study().queue, [])

    def test_time_cap_limits_queue_and_ends_session(self):
        clock = Clock()
        e = sample_engine(clock, session_minutes=2, new_cards_per_day=50)
        s = e.start_study()
        self.assertLessEqual(len(s.queue), 5)
        self.assertGreater(len(s.queue), 0)
        clock.advance(minutes=3)
        self.assertIsNone(s.next_card(clock()))

    def test_new_cards_are_interleaved_across_concepts(self):
        e = sample_engine(new_cards_per_day=15)
        keys = [c.concept_key for c in e.start_study().queue]
        self.assertGreater(len(set(keys)), 1)
        self.assertGreater(sum(a != b for a, b in zip(keys, keys[1:])), len(keys) // 2)

    def test_gated_new_cards_follow_prerequisite_order(self):
        e = sample_engine(new_cards_per_day=15)
        queue = e.start_study().queue
        first_seen = {}
        for i, c in enumerate(queue):
            first_seen.setdefault(c.concept_key, i)
        for concept in e.concepts:
            for pre in concept.prerequisites:
                if pre in first_seen and concept.key in first_seen:
                    self.assertLess(first_seen[pre], first_seen[concept.key])

    def test_failed_learning_card_returns_within_session(self):
        clock = Clock()
        e = sample_engine(clock)
        s = e.start_study()
        card = s.next_card(clock())
        study_card(e, s, card, AGAIN)
        self.assertTrue(any(p[1].id == card.id for p in s.pending))
        clock.advance(minutes=2)
        ids = []
        while (c := s.next_card(clock())) is not None:
            ids.append(c.id)
            if c.id == card.id:
                break
        self.assertIn(card.id, ids)

    def test_high_confidence_error_is_flagged_prioritised_and_summarised(self):
        clock = Clock()
        e = sample_engine(clock)
        s = e.start_study()
        card = s.next_card(clock())
        study_card(e, s, card, EASY)  # graduate to review
        clock.advance(days=30)
        s2 = e.start_study()
        due = next(c for c in s2.queue if c.id == card.id)
        study_card(e, s2, due, AGAIN, confidence=3)
        self.assertTrue(e.states[card.id].hypercorrect)
        clock.advance(minutes=11)
        self.assertEqual(e.start_study().queue[0].id, card.id)
        summary = e.summary(s2)
        self.assertEqual(summary["high_confidence_errors"], 1)
        self.assertTrue(summary["weak_concepts"])

    def test_summary_reports_due_tomorrow(self):
        clock = Clock()
        e = sample_engine(clock)
        s = e.start_study()
        study_card(e, s, s.next_card(clock()), EASY)
        counts = e.due_counts()
        self.assertEqual(counts["new"], len([c for c in e.cards.values() if c.type != "pretest"]) - 1)


class Leeches(unittest.TestCase):
    def test_card_becomes_leech_after_threshold_lapses(self):
        clock = Clock()
        e = sample_engine(clock, leech_threshold=2)
        s = e.start_study()
        card = s.next_card(clock())
        study_card(e, s, card, EASY)
        for lapse in (1, 2):
            clock.advance(days=60)
            s = e.start_study()
            s.queue = [card]
            study_card(e, s, s.next_card(clock()), AGAIN)
            self.assertEqual(e.states[card.id].lapses, lapse)
            self.assertEqual(card.leech, lapse == 2)
            clock.advance(minutes=11)
            s = e.start_study()
            s.queue = [card]
            study_card(e, s, s.next_card(clock()), GOOD)
        self.assertTrue(next(c for c in e.store.cards(e.deck_id) if c.id == card.id).leech)

    def test_repair_suspends_original_and_adds_validated_cards(self):
        e = sample_engine()
        card = next(c for c in e.cards.values() if c.concept_key == "compound-interest-formula" and c.type == "qa")
        fresh = repair_leech(LLMClient(ReplayProvider(e.settings)), e, card, "split")
        self.assertEqual(len(fresh), 2)
        self.assertTrue(card.suspended)
        self.assertTrue(all(c.id in e.states and e.states[c.id].state == NEW for c in fresh))
        self.assertEqual(len(e.store.cards(e.deck_id)), len(e.cards))

    def test_repair_rejects_invalid_replacements(self):
        e = sample_engine()
        card = next(iter(e.cards.values()))
        bad = {"cards": [{"type": "qa", "front": "List all the things?", "back": "Many", "excerpt": "The amount you deposit at the start is called the principal"}]}
        with self.assertRaises(LeechRepairError):
            repair_leech(LLMClient(ScriptedProvider([bad])), e, card, "split")
        with self.assertRaises(ValueError):
            repair_leech(LLMClient(ScriptedProvider([])), e, card, "bogus")


class Quiz(unittest.TestCase):
    def test_quiz_needs_studied_cards(self):
        with self.assertRaises(ValueError):
            sample_engine().start_quiz()

    def test_quiz_is_logged_but_does_not_change_schedule(self):
        clock = Clock()
        e = sample_engine(clock, new_cards_per_day=15)
        s = e.start_study()
        for _ in range(6):
            study_card(e, s, s.next_card(clock()), GOOD)
        before = dict(e.states)
        q = e.start_quiz(count=5)
        self.assertEqual(q.mode, "quiz")
        card = q.next_card(clock())
        study_card(e, q, card, AGAIN)
        self.assertEqual(e.states[card.id], before[card.id])
        self.assertEqual(len(e.store.reviews(e.deck_id, "quiz")), 1)

    def test_locked_unit_cannot_be_quizzed(self):
        clock = Clock()
        e = sample_engine(clock)
        s = e.start_study()
        study_card(e, s, s.next_card(clock()), GOOD)
        with self.assertRaisesRegex(ValueError, "locked"):
            e.start_quiz(unit=2)

    def test_timed_quiz_stops(self):
        clock = Clock()
        e = sample_engine(clock)
        s = e.start_study()
        for _ in range(5):
            study_card(e, s, s.next_card(clock()), GOOD)
        q = e.start_quiz(count=5, time_limit_minutes=1)
        clock.advance(minutes=2)
        self.assertIsNone(q.next_card(clock()))


if __name__ == "__main__":
    unittest.main()
