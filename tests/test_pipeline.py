import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.uniqueness_guard import UniquenessGuard
from src.optimizer import _bandit_hours
from src import trend_scout


class PipelineTests(unittest.TestCase):
    def test_seed_files_are_arrays(self):
        root = Path(__file__).resolve().parents[1]
        for name in ("data/queue.json", "data/history.json"):
            value = json.loads((root / name).read_text())
            self.assertIsInstance(value, list, name)

    def test_uniqueness_guard_jaccard_threshold(self):
        guard = UniquenessGuard([{
            "premise": "A bride discovers her fiance has a secret family",
            "hook": "I found a second family before my wedding",
            "used_assets": {},
        }])
        self.assertFalse(guard.premise_ok(
            "A bride discovers that her fiance has a secret second family",
            "I found a secret family before my wedding",
        ))
        self.assertTrue(guard.premise_ok(
            "A lighthouse keeper receives a message from the moon",
            "The moon left a letter in the lighthouse",
        ))

    def test_fallback_ideas_shape(self):
        ideas = trend_scout.fallback_ideas(3, None)
        self.assertEqual(len(ideas), 3)
        for idea in ideas:
            self.assertEqual(len(idea["script_3_lines"]), 3)
            self.assertGreaterEqual(len(idea["visual_keywords"]), 1)

    @patch("src.trend_scout.fetch_reddit", return_value=[])
    @patch("src.trend_scout.fetch_google_trends", return_value=["Test trend"])
    @patch("src.trend_scout.call_gemini")
    def test_generate_normalizes_valid_gemini_json(self, call_gemini, _trends, _reddit):
        call_gemini.return_value = json.dumps([{
            "premise": "A detective finds an old photograph",
            "hook": "The photograph was taken tomorrow",
            "category": "Mystery/Cliffhanger",
            "script_3_lines": ["Line one", "Line two", "Line three"],
            "visual_keywords": ["photo", "detective"],
            "is_trend_based": False,
        }])
        ideas = trend_scout.generate_ideas(1)
        self.assertEqual(ideas[0]["premise"], "A detective finds an old photograph")

    def test_bandit_never_exceeds_daily_count(self):
        result = _bandit_hours([], 3)
        self.assertEqual(len(set(result)), 3)
        self.assertLessEqual(len(result), 3)


if __name__ == "__main__":
    unittest.main()
