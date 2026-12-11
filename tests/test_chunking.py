import unittest

from recall.chunking import Chunk, chunk_text, select_relevant


def paragraphs(n, size=200):
    return "\n\n".join(f"P{i} " + ("word " * (size // 5)).strip() for i in range(n))


class Chunking(unittest.TestCase):
    def test_short_text_is_one_chunk(self):
        chunks = chunk_text("Hello world.\n\nSecond paragraph.", max_chars=1000)
        self.assertEqual(len(chunks), 1)
        self.assertIn("Second paragraph.", chunks[0].text)

    def test_long_text_respects_max_size_and_loses_nothing(self):
        text = paragraphs(40)
        chunks = chunk_text(text, max_chars=1000, overlap=200)
        self.assertGreater(len(chunks), 3)
        self.assertTrue(all(len(c.text) <= 1000 for c in chunks))
        joined = "\n".join(c.text for c in chunks)
        for i in range(40):
            self.assertIn(f"P{i} ", joined)
        self.assertEqual([c.index for c in chunks], list(range(len(chunks))))

    def test_consecutive_chunks_overlap(self):
        chunks = chunk_text(paragraphs(30), max_chars=1000, overlap=250)
        last_para_of_first = chunks[0].text.split("\n\n")[-1]
        self.assertIn(last_para_of_first, chunks[1].text)

    def test_oversize_paragraph_is_split_by_sentence_then_hard(self):
        sentences = " ".join(f"Sentence number {i} is here." for i in range(100))
        self.assertGreater(len(chunk_text(sentences, max_chars=500, overlap=50)), 1)
        blob = "x" * 5000
        chunks = chunk_text(blob, max_chars=500, overlap=50)
        self.assertTrue(all(len(c.text) <= 500 for c in chunks))

    def test_blank_input(self):
        self.assertEqual(chunk_text("  \n\n "), [])

    def test_invalid_arguments(self):
        with self.assertRaises(ValueError):
            chunk_text("x", max_chars=10)
        with self.assertRaises(ValueError):
            chunk_text("x" * 500, max_chars=200, overlap=150)

    def test_select_relevant_returns_best_chunks_in_order(self):
        chunks = [Chunk(0, "cats and dogs"), Chunk(1, "quantum computing qubits"), Chunk(2, "qubits superposition quantum")]
        picked = select_relevant(chunks, "quantum qubits superposition", k=2)
        self.assertEqual([c.index for c in picked], [1, 2])


if __name__ == "__main__":
    unittest.main()
