import unittest
from datetime import timedelta

from recall.scheduler import (AGAIN, EASY, GOOD, HARD, LEARNING, NEW, RELEARNING, REVIEW, CardState,
                              SchedulerParams, current_retrievability, next_interval_days, preview_intervals,
                              retrievability, schedule)
from tests.helpers import T0


def learn_to_review(grade_sequence=(GOOD, GOOD), params=None):
    state, now = CardState(NEW), T0
    for grade in grade_sequence:
        out = schedule(state, grade, now, params)
        state, now = out.state, now + out.interval
    return state, now


class RetentionMath(unittest.TestCase):
    def test_retrievability_is_90_percent_at_one_stability(self):
        self.assertAlmostEqual(retrievability(10, 10), 0.9, places=6)

    def test_retrievability_decreases_with_time_and_increases_with_stability(self):
        self.assertGreater(retrievability(1, 5), retrievability(10, 5))
        self.assertGreater(retrievability(5, 20), retrievability(5, 5))
        self.assertEqual(retrievability(0, 5), 1.0)

    def test_interval_at_90_percent_equals_stability(self):
        self.assertAlmostEqual(next_interval_days(7.0, 0.9), 7.0, places=6)

    def test_higher_target_retention_means_shorter_intervals(self):
        self.assertLess(next_interval_days(10, 0.95), next_interval_days(10, 0.9))
        self.assertGreater(next_interval_days(10, 0.8), next_interval_days(10, 0.9))

    def test_params_validation(self):
        with self.assertRaises(ValueError):
            SchedulerParams(desired_retention=0.5)
        with self.assertRaises(ValueError):
            SchedulerParams(weights=(1.0,))


class LearningSteps(unittest.TestCase):
    def test_new_card_uses_minute_steps_then_graduates_to_days(self):
        first = schedule(CardState(NEW), GOOD, T0)
        self.assertEqual(first.state.state, LEARNING)
        self.assertEqual(first.interval, timedelta(minutes=10))
        second = schedule(first.state, GOOD, T0 + first.interval)
        self.assertEqual(second.state.state, REVIEW)
        self.assertGreaterEqual(second.interval, timedelta(days=1))

    def test_again_restarts_at_first_step(self):
        out = schedule(CardState(NEW), AGAIN, T0)
        self.assertEqual(out.interval, timedelta(minutes=1))
        self.assertEqual(out.state.state, LEARNING)

    def test_easy_graduates_immediately(self):
        out = schedule(CardState(NEW), EASY, T0)
        self.assertEqual(out.state.state, REVIEW)
        self.assertGreaterEqual(out.interval, timedelta(days=1))

    def test_invalid_grade(self):
        with self.assertRaises(ValueError):
            schedule(CardState(NEW), 5, T0)


class ReviewIntervals(unittest.TestCase):
    def test_intervals_grow_after_repeated_success(self):
        state, now = learn_to_review()
        intervals = []
        for _ in range(5):
            out = schedule(state, GOOD, now)
            intervals.append(out.interval)
            state, now = out.state, now + out.interval
        self.assertEqual(intervals, sorted(intervals))
        self.assertGreater(intervals[-1], intervals[0] * 2)

    def test_stability_increases_after_success(self):
        state, now = learn_to_review()
        out = schedule(state, GOOD, state.due)
        self.assertGreater(out.state.stability, state.stability)

    def test_hard_good_easy_are_strictly_ordered(self):
        state, _ = learn_to_review()
        p = preview_intervals(state, state.due)
        self.assertLess(p[HARD], p[GOOD])
        self.assertLess(p[GOOD], p[EASY])

    def test_failure_shrinks_interval_and_enters_relearning(self):
        state, _ = learn_to_review((GOOD, GOOD))
        for _ in range(3):
            state = schedule(state, GOOD, state.due).state
        before_days = (state.due - state.last_review).days
        out = schedule(state, AGAIN, state.due)
        self.assertTrue(out.lapsed)
        self.assertEqual(out.state.state, RELEARNING)
        self.assertEqual(out.state.lapses, 1)
        self.assertLess(out.interval, timedelta(days=before_days))
        self.assertLess(out.state.stability, state.stability)
        back = schedule(out.state, GOOD, out.state.due)
        self.assertEqual(back.state.state, REVIEW)

    def test_difficulty_rises_on_hard_and_falls_on_easy(self):
        state, _ = learn_to_review()
        self.assertGreater(schedule(state, HARD, state.due).state.difficulty,
                           schedule(state, EASY, state.due).state.difficulty)

    def test_high_confidence_lapse_is_penalised_and_flagged(self):
        state, _ = learn_to_review()
        plain = schedule(state, AGAIN, state.due)
        confident = schedule(state, AGAIN, state.due, high_confidence=True)
        self.assertLess(confident.state.stability, plain.state.stability)
        self.assertTrue(confident.state.hypercorrect)
        self.assertFalse(plain.state.hypercorrect)

    def test_lower_target_retention_gives_longer_interval(self):
        state_hi, _ = learn_to_review(params=SchedulerParams(desired_retention=0.95))
        state_lo, _ = learn_to_review(params=SchedulerParams(desired_retention=0.8))
        self.assertGreater(state_lo.due - state_lo.last_review, state_hi.due - state_hi.last_review)

    def test_current_retrievability_decays(self):
        state, _ = learn_to_review()
        self.assertGreater(current_retrievability(state, state.last_review + timedelta(days=1)),
                           current_retrievability(state, state.last_review + timedelta(days=30)))
        self.assertEqual(current_retrievability(CardState(NEW), T0), 0.0)


if __name__ == "__main__":
    unittest.main()
