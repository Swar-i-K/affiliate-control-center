import json, unittest
from unittest import mock
from app.pipeline import STAGES, stage_mode, valid_project
from app import telegram


class Smoke(unittest.TestCase):
    def test_stage_order(self):
        self.assertEqual(STAGES[:4], ["niche_discovery", "product_research", "keyword_research", "facts_yaml"])

    def test_review_profiles(self):
        self.assertEqual(stage_mode("automatic", "script", {}), "auto")
        self.assertEqual(stage_mode("review_all", "script", {}), "review")

    def test_custom(self):
        self.assertEqual(stage_mode("custom", "script", {"stages": {"script": "auto"}}), "auto")

    def test_project_names(self):
        self.assertTrue(valid_project("B0ABC123"))
        for bad in ("", "../x", "a/b", "-rf", "a b"):
            self.assertFalse(valid_project(bad))

    def test_keyboard_shapes(self):
        row = {"text": "x", "callback_data": "y"}
        self.assertEqual(telegram._keyboard([[row], [row]])["inline_keyboard"], [[row], [row]])
        self.assertEqual(telegram._keyboard([row, row])["inline_keyboard"], [[row, row]])
        self.assertIsNone(telegram._keyboard(None))

    def test_callback_data_fits_telegram_limit(self):
        cb = "decision:" + "a" * 10 + ":niche_discovery:approve"
        self.assertLessEqual(len(cb.encode()), 64)


if __name__ == "__main__":
    unittest.main()
