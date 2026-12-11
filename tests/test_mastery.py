import unittest
from datetime import timedelta

from recall.mastery import is_mastered, unit_mastery, unlocked_unit_count
from recall.scheduler import LEARNING, NEW, REVIEW, CardState
from tests.helpers import T0


def review(stability):
    return CardState(REVIEW, stability=stability, due=T0 + timedelta(days=1), last_review=T0)


class Mastery(unittest.TestCase):
    def test_is_mastered_requires_review_state_and_stability(self):
        self.assertTrue(is_mastered(review(5), 3))
        self.assertFalse(is_mastered(review(1), 3))
        self.assertFalse(is_mastered(CardState(LEARNING, stability=9), 3))
        self.assertFalse(is_mastered(CardState(NEW), 3))

    def test_unit_mastery_fraction(self):
        states = [review(5), review(5), review(1), CardState(NEW)]
        self.assertEqual(unit_mastery(states, 3), 0.5)
        self.assertEqual(unit_mastery([], 3), 1.0)

    def test_unlocking_is_sequential_and_thresholded(self):
        self.assertEqual(unlocked_unit_count([0.0, 0.0, 0.0], 0.8), 1)
        self.assertEqual(unlocked_unit_count([0.8, 0.0, 0.0], 0.8), 2)
        self.assertEqual(unlocked_unit_count([0.9, 0.9, 0.0], 0.8), 3)
        self.assertEqual(unlocked_unit_count([0.5, 1.0, 1.0], 0.8), 1)  # later mastery cannot skip a gate
        self.assertEqual(unlocked_unit_count([], 0.8), 0)

    def test_threshold_is_configurable(self):
        self.assertEqual(unlocked_unit_count([0.5, 0.0], 0.5), 2)
        self.assertEqual(unlocked_unit_count([0.5, 0.0], 0.6), 1)


if __name__ == "__main__":
    unittest.main()
