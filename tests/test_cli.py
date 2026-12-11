import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from recall.cli import main
from recall.study_cli import Console, print_stats, run_quiz, run_study
from tests.helpers import ROOT, SAMPLE_SOURCE, Clock, sample_engine


class Script:
    """Feeds scripted replies to prompts and records the transcript in order."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.log: list[str] = []

    def input(self, prompt):
        self.log.append(f"INPUT? {prompt}")
        if not self.replies:
            raise EOFError
        reply = self.replies.pop(0)
        self.log.append(f"REPLY {reply}")
        return reply

    def say(self, *args, **_):
        self.log.append(" ".join(str(a) for a in args))

    def console(self):
        return Console(self.input, self.say)

    @property
    def text(self):
        return "\n".join(self.log)


class StudyFlow(unittest.TestCase):
    def test_answer_is_hidden_until_attempt_and_confidence(self):
        e = sample_engine(pretests=False, session_minutes=999)
        e.complete_intro(1)
        script = Script(["", "my attempt", "2", "3", "/q"])
        run_study(e, script.console())
        log = script.log
        first_answer = next(i for i, line in enumerate(log) if line.startswith("\nAnswer:") or line.startswith("Answer:"))
        attempt = log.index("REPLY my attempt")
        confidence = log.index("REPLY 2")
        self.assertLess(attempt, first_answer)
        self.assertLess(confidence, first_answer)
        self.assertTrue(any("Commit to an attempt first" in line for line in log[:first_answer]))

    def test_full_session_with_grades_and_summary(self):
        e = sample_engine(session_minutes=999, new_cards_per_day=6)
        script = Script([])

        def answer_everything(prompt):
            script.log.append(f"INPUT? {prompt}")
            if "Press Enter" in prompt or "Your guess" in prompt:
                return ""
            if "Your answer" in prompt:
                return "my answer"
            if "Confidence" in prompt:
                return "3"
            if "Did you cover" in prompt:
                return "y"
            return "3"  # grade Good

        summary = run_study(e, Console(answer_everything, script.say))
        # 6 new cards, each needing a second learning step (inside the learn-ahead window).
        self.assertEqual(summary["answered"], 12)
        self.assertIn("Session summary", script.text)
        self.assertIn("PRETEST - expected to be hard", script.text)
        self.assertIn("Sketch it:", script.text)
        self.assertIn("big picture", script.text)
        self.assertEqual(len(e.store.reviews(e.deck_id, "pretest")), 3)

    def test_nothing_to_study_message(self):
        e = sample_engine(new_cards_per_day=0)
        script = Script([""] * 10)
        run_study(e, script.console())
        self.assertIn("Nothing to study", script.text)

    def test_stats_and_quiz_output(self):
        clock = Clock()
        e = sample_engine(clock, session_minutes=999)
        s = e.start_study()
        for _ in range(4):
            card = s.next_card(clock())
            e.reveal(s, card, "a", 2)
            e.answer(s, card, 3)
        script = Script([])
        print_stats(e, script.console())
        self.assertIn("Concept mastery", script.text)
        self.assertIn("Unit 2 locked", script.text)

        def quiz_input(prompt):
            if "Your answer" in prompt:
                return "guess"
            if "Confidence" in prompt:
                return "1"
            if "Did you cover" in prompt:
                return "n"
            return "1"
        quiz = Script([])
        summary = run_quiz(e, Console(quiz_input, quiz.say), None, True, 3, None)
        self.assertEqual(summary["mode"], "quiz")
        self.assertEqual(summary["answered"], 3)
        self.assertIn("Quiz summary", quiz.text)
        self.assertIn("Weak concepts", quiz.text)


class CommandLine(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_offline_end_to_end_build_export(self):
        data = tempfile.mkdtemp()
        common = ["--data-dir", data, "--provider", "replay"]
        code, out, _ = self.run_cli("build", str(SAMPLE_SOURCE), *common)
        self.assertEqual(code, 0, out)
        self.assertIn("7 concepts, 35 cards", out)
        for fmt, ext in (("json", "json"), ("csv", "csv"), ("anki", "apkg")):
            target = Path(data) / f"out.{ext}"
            code, out, err = self.run_cli("export", "--format", fmt, "-o", str(target), "--data-dir", data)
            self.assertEqual(code, 0, err)
            self.assertGreater(target.stat().st_size, 100)
        code, out, _ = self.run_cli("stats", "--data-dir", data)
        self.assertEqual(code, 0)
        self.assertIn("Compound Interest", out)
        code, out, _ = self.run_cli("overview", "--data-dir", data)
        self.assertIn("```mermaid", out)

    def test_cached_rebuild_makes_no_provider_calls(self):
        data = tempfile.mkdtemp()
        args = ["build", str(SAMPLE_SOURCE), "--data-dir", data, "--provider", "replay"]
        self.run_cli(*args)
        with mock.patch("recall.providers.replay.ReplayProvider.complete", side_effect=AssertionError("called")):
            code, out, _ = self.run_cli(*args)
        self.assertEqual(code, 0, out)

    def test_import_sample_then_decks(self):
        data = tempfile.mkdtemp()
        self.run_cli("import", str(ROOT / "examples" / "sample_deck.json"), "--data-dir", data)
        code, out, _ = self.run_cli("decks", "--data-dir", data)
        self.assertIn("Compound Interest", out)

    def test_errors_are_friendly(self):
        code, _, err = self.run_cli("build", "--data-dir", tempfile.mkdtemp(), "--provider", "replay")
        self.assertEqual(code, 1)
        self.assertIn("--topic", err)
        code, _, err = self.run_cli("build", "nope.txt", "--data-dir", tempfile.mkdtemp(), "--provider", "replay")
        self.assertIn("File not found", err)
        with mock.patch.dict(os.environ, {}, clear=True):
            code, _, err = self.run_cli("build", "--topic", "x", "--provider", "gemini", "--data-dir", tempfile.mkdtemp())
        self.assertEqual(code, 1)
        self.assertIn("Gemini API key", err)

    def test_topic_only_build_warns(self):
        code, out, _ = self.run_cli("build", "--topic", "compound interest", "--provider", "replay",
                                    "--data-dir", tempfile.mkdtemp())
        self.assertEqual(code, 0)
        self.assertIn("not source-grounded", out)


if __name__ == "__main__":
    unittest.main()
