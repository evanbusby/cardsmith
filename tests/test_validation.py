import unittest

from recall.models import Card
from recall.validation import SourceIndex, check_grounding, cloze_answer, cloze_prompt, validate_card

SOURCE = ("The amount you deposit at the start is called the principal. Simple interest is calculated only "
          "on the principal, so you earn 50 dollars every year.")


def qa(front, back, **kw):
    return Card(kw.pop("type", "qa"), front, back, "c", **kw)


class AtomicCards(unittest.TestCase):
    def test_good_cards_pass(self):
        self.assertEqual(validate_card(qa("What does the annual interest rate measure?",
                                          "The percentage of the principal paid each year.")), [])
        self.assertEqual(validate_card(qa("The starting deposit is called the {{c1::principal}}.", "principal",
                                          type="cloze")), [])

    def test_rejects_list_requests_and_enumerated_answers(self):
        self.assertTrue(validate_card(qa("List all the types of interest that exist?", "Simple and compound")))
        self.assertTrue(validate_card(qa("What are the steps of the formula process?", "Several")))
        self.assertTrue(validate_card(qa("How do you compute interest on a deposit?", "1. Convert 2. Divide 3. Add")))

    def test_rejects_yes_no(self):
        self.assertTrue(any("yes/no" in p for p in validate_card(qa("Is compound interest larger than simple interest?", "It can be"))))
        self.assertTrue(any("yes/no" in p for p in validate_card(qa("How does interest compare over time?", "Yes."))))

    def test_rejects_compound_questions(self):
        problems = validate_card(qa("What is the principal and how is interest calculated on it?", "Start amount"))
        self.assertTrue(any("not atomic" in p for p in problems))
        self.assertTrue(validate_card(qa("What is interest? What is principal?", "Payment; start amount")))

    def test_rejects_long_answers(self):
        self.assertTrue(any("longer than" in p for p in validate_card(qa("What is compound interest in general?", "word " * 40))))

    def test_rejects_answer_leaked_in_question(self):
        problems = validate_card(qa("Compound interest means you earn interest on interest; what is it called?", "Compound interest"))
        self.assertTrue(any("contained in the question" in p for p in problems))

    def test_rejects_ambiguous_cards(self):
        self.assertTrue(validate_card(qa("What is it?", "A thing")))
        self.assertTrue(validate_card(qa("According to the text, what is the principal?", "Starting money")))
        self.assertTrue(validate_card(qa("This is calculated how, exactly?", "On the principal")))

    def test_cloze_rules(self):
        self.assertTrue(validate_card(qa("The {{c1::bank}} pays {{c2::interest}} on deposits.", "x", type="cloze")))
        self.assertTrue(validate_card(qa("{{c1::Principal}} is.", "x", type="cloze")))
        self.assertTrue(validate_card(qa("A deposit earns {{c1::a very long deletion that goes on and on}} yes.", "x", type="cloze")))

    def test_explain_and_discriminate_requirements(self):
        self.assertTrue(validate_card(qa("Explain simple interest in your own words.", "Model answer", type="explain", key_points=["one"])))
        self.assertEqual(validate_card(qa("Explain simple interest in your own words.", "Model answer", type="explain", key_points=["a", "b"])), [])
        self.assertTrue(validate_card(qa("Which of these is the principal, and why?", "The deposit", type="discriminate", options=["one"])))

    def test_cloze_helpers(self):
        front = "The deposit is the {{c1::principal}} of the account."
        self.assertEqual(cloze_answer(front), "principal")
        self.assertEqual(cloze_prompt(front), "The deposit is the [...] of the account.")


class Grounding(unittest.TestCase):
    def setUp(self):
        self.index = SourceIndex(SOURCE)

    def test_verbatim_excerpt_is_grounded(self):
        result = check_grounding("The amount you deposit at the start is called the principal", self.index)
        self.assertTrue(result.ok)
        self.assertEqual(result.score, 1.0)

    def test_case_and_punctuation_are_ignored(self):
        self.assertTrue(check_grounding("simple interest is calculated ONLY on the principal!", self.index).ok)

    def test_small_edit_still_passes_fuzzy_match(self):
        self.assertTrue(check_grounding("The amount you deposit at the beginning is called the principal", self.index, 0.5).ok)

    def test_invented_excerpt_fails(self):
        result = check_grounding("Compound interest always doubles money every seven years", self.index)
        self.assertFalse(result.ok)

    def test_empty_or_tiny_excerpt_fails(self):
        self.assertFalse(check_grounding("", self.index).ok)
        self.assertFalse(check_grounding("the principal", self.index).ok)


if __name__ == "__main__":
    unittest.main()
