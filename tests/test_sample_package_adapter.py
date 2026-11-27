import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from generate_sample_package_demo_data import SOURCE_PROFILE_FILE, build_dataset


class SamplePackageAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = __import__("json").loads(
            (ROOT / SOURCE_PROFILE_FILE).read_text(encoding="utf-8")
        )
        cls.dataset = build_dataset(ROOT)

    def test_reuses_existing_synthetic_population_without_behavior_logs(self):
        self.assertEqual(self.source["users"], self.dataset["users"])
        self.assertEqual(self.source["relations"], self.dataset["relations"])
        self.assertEqual(self.source["cohorts"], self.dataset["cohorts"])
        self.assertNotIn("behavior_rules", self.dataset)
        self.assertFalse(self.dataset["provenance"]["metadata"]["behavior_logs_supplied"])

    def test_uses_xiaohongshu_sample_content_and_preserves_missing_comment_count(self):
        content = self.dataset["contents"][0]
        self.assertEqual("d26409ad1945", content["content_id"])
        self.assertEqual("short_video", content["modality"])
        self.assertEqual(30.08, content["metadata"]["duration_seconds"])
        self.assertEqual(394, content["metadata"]["observed_engagement"]["liked_count"])
        self.assertIsNone(content["metadata"]["observed_engagement"]["comment_count"])
        self.assertTrue(content["metadata"]["observed_engagement"]["comment_count_missing"])

    def test_keeps_platform_binding_and_mixed_provenance_explicit(self):
        self.assertEqual("xiaohongshu", self.dataset["platform"]["platform_id"])
        self.assertEqual("mixed", self.dataset["provenance"]["kind"])
        self.assertTrue(self.dataset["provenance"]["metadata"]["real_content"])
        self.assertTrue(self.dataset["provenance"]["metadata"]["synthetic_users"])


if __name__ == "__main__":
    unittest.main()
