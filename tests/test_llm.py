import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from recall import schemas
from recall.cache import DiskCache
from recall.llm import LLMClient, LLMOutputError, extract_json
from recall.providers.base import ProviderError, RateLimitError
from tests.helpers import ScriptedProvider

GOOD = {"concepts": [{"name": "A", "summary": "s"}]}


def client(replies, cache=None):
    provider = ScriptedProvider(replies)
    sleeps: list[float] = []
    return LLMClient(provider, cache, sleep=sleeps.append), provider, sleeps


class ExtractJson(unittest.TestCase):
    def test_strips_fences_and_prose(self):
        self.assertEqual(extract_json('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(extract_json('```\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(extract_json('Sure! Here you go: {"a": 1} Hope that helps'), {"a": 1})

    def test_garbage_raises(self):
        with self.assertRaises(ValueError):
            extract_json("no json here")


class AskJson(unittest.TestCase):
    def test_valid_reply_is_returned(self):
        c, provider, _ = client([json.dumps(GOOD)])
        self.assertEqual(c.ask_json("PROMPT", schemas.CONCEPTS), GOOD)
        self.assertEqual(len(provider.prompts), 1)

    def test_invalid_json_triggers_repair_prompt(self):
        c, provider, _ = client(["{not json", json.dumps(GOOD)])
        self.assertEqual(c.ask_json("PROMPT", schemas.CONCEPTS), GOOD)
        self.assertEqual(len(provider.prompts), 2)
        self.assertIn("invalid", provider.prompts[1])
        self.assertIn("PROMPT", provider.prompts[1])

    def test_schema_violation_triggers_repair_with_clear_path(self):
        c, provider, _ = client([{"concepts": [{"name": "A"}]}, GOOD])
        c.ask_json("PROMPT", schemas.CONCEPTS)
        self.assertIn("$.concepts[0]", provider.prompts[1])
        self.assertIn("summary", provider.prompts[1])

    def test_gives_up_after_two_repairs(self):
        c, provider, _ = client(["bad", "bad", "bad", GOOD])
        with self.assertRaises(LLMOutputError) as ctx:
            c.ask_json("PROMPT", schemas.CONCEPTS)
        self.assertEqual(len(provider.prompts), 3)
        self.assertIn("repair", str(ctx.exception))

    def test_rate_limit_backs_off_then_succeeds(self):
        c, provider, sleeps = client([RateLimitError("429"), RateLimitError("429", retry_after=7), json.dumps(GOOD)])
        self.assertEqual(c.ask_json("P", schemas.CONCEPTS), GOOD)
        self.assertEqual(sleeps, [2.0, 7])

    def test_rate_limit_eventually_raises_helpful_error(self):
        c, _, sleeps = client([RateLimitError("429")] * 6)
        with self.assertRaises(ProviderError) as ctx:
            c.ask_json("P", schemas.CONCEPTS)
        self.assertEqual(len(sleeps), 5)
        self.assertIn("Wait", str(ctx.exception))

    def test_provider_errors_propagate(self):
        c, _, _ = client([ProviderError("network down")])
        with self.assertRaisesRegex(ProviderError, "network down"):
            c.ask_json("P", schemas.CONCEPTS)

    def test_cache_hit_skips_provider_and_only_valid_output_is_cached(self):
        cache = DiskCache(Path(tempfile.mkdtemp()))
        c, provider, _ = client(["bad", json.dumps(GOOD)], cache)
        c.ask_json("P", schemas.CONCEPTS)
        c2, provider2, _ = client([], cache)
        self.assertEqual(c2.ask_json("P", schemas.CONCEPTS), GOOD)
        self.assertEqual(provider2.prompts, [])

    def test_stale_cache_entry_is_ignored(self):
        cache = DiskCache(Path(tempfile.mkdtemp()))
        c, provider, _ = client([GOOD], cache)
        with mock.patch.object(cache, "get", return_value={"wrong": "shape"}):
            self.assertEqual(c.ask_json("P", schemas.CONCEPTS), GOOD)
        self.assertEqual(len(provider.prompts), 1)


class Schemas(unittest.TestCase):
    def test_error_messages_name_the_path(self):
        bad = {"title": "t", "what_it_is": "w", "why_it_matters": "y",
               "core_ideas": [{"name": "n"}], "relationships": []}
        with self.assertRaisesRegex(schemas.SchemaError, r"\$\.core_ideas\[0\]: missing required field 'one_line'"):
            schemas.validate(schemas.OVERVIEW, bad)

    def test_enum_and_types(self):
        with self.assertRaisesRegex(schemas.SchemaError, "must be one of"):
            schemas.validate(schemas.CONCEPTS, {"concepts": [{"name": "A", "summary": "s", "kind": "weird"}]})
        with self.assertRaisesRegex(schemas.SchemaError, "expected a list"):
            schemas.validate(schemas.CONCEPTS, {"concepts": "x"})
        with self.assertRaisesRegex(schemas.SchemaError, "at least 1"):
            schemas.validate(schemas.CONCEPTS, {"concepts": []})


if __name__ == "__main__":
    unittest.main()
