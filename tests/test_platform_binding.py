"""Platform, dataset catalog and fixed recommendation binding checks."""

import copy
import json
import unittest
from collections import Counter
from pathlib import Path

from contracts import MAX_REQUEST_BYTES, ValidationError, validate_dataset, validate_simulation
from generate_platform_demo_data import SOURCE_PROFILE_FILE, build_xiaohongshu_synthetic
from platform_registry import platform_config, public_platforms
from server import platform_catalog, platform_dataset


ROOT = Path(__file__).resolve().parents[1]


def xiaohongshu_fixture():
    return {
        "schema_version": "1.0",
        "dataset_id": "xhs-platform-binding-fixture",
        "data_version": "v1",
        "provenance": {"kind": "synthetic", "description": "平台绑定测试合成数据"},
        "platform": {"platform_id": "xiaohongshu", "name": "小红书"},
        "event": {"event_id": "event-1", "title": "虚构事件", "fact_anchor": "全部为测试数据"},
        "contents": [{"content_id": "c1", "modality": "text", "title": "测试内容",
                      "text": "测试内容正文", "stance": 0.0}],
        "cohorts": [{"cohort_id": "g1", "name": "测试圈层"}],
        "users": [
            {"user_id": "u1", "display_name": "用户1", "cohort_id": "g1", "role": "media",
             "opinion": 0.0, "profile": {"activity_level": 1.0, "interests": ["测试"]}},
            {"user_id": "u2", "display_name": "用户2", "cohort_id": "g1", "role": "audience",
             "opinion": 0.0, "profile": {"activity_level": 1.0, "interests": ["测试"]}},
        ],
        "relations": [],
    }


def request(dataset):
    return {
        "dataset_id": dataset["dataset_id"],
        "content_id": "c1",
        "publisher_ids": ["u1"],
        "engine": "local_agent_demo",
        "time_parameters": {"step_minutes": 30, "half_life_minutes": 180,
                            "duration_minutes": 60},
    }


class PlatformBindingTests(unittest.TestCase):
    def test_first_platform_has_one_fixed_recommendation_mode(self):
        self.assertEqual([item["platform_id"] for item in public_platforms()], ["xiaohongshu"])
        self.assertEqual(platform_config("xiaohongshu")["recommendation_mode"], "xiaohongshu_public_v2")

    def test_xiaohongshu_dataset_requires_bound_algorithm(self):
        dataset = validate_dataset(xiaohongshu_fixture())
        with self.assertRaises(ValidationError) as missing:
            validate_simulation(request(dataset), dataset)
        self.assertEqual(missing.exception.field, "simulation.recommendation_parameters.mode")
        disabled = request(dataset)
        disabled["recommendation_parameters"] = {"mode": "off"}
        with self.assertRaises(ValidationError):
            validate_simulation(disabled, dataset)
        legacy = request(dataset)
        legacy["recommendation_parameters"] = {"mode": "xiaohongshu_like_v1"}
        with self.assertRaises(ValidationError):
            validate_simulation(legacy, dataset)
        valid = request(dataset)
        valid["recommendation_parameters"] = {"mode": "xiaohongshu_public_v2"}
        self.assertEqual(
            validate_simulation(valid, dataset)["recommendation_parameters"]["mode"],
            "xiaohongshu_public_v2",
        )

    def test_xiaohongshu_dataset_rejects_engine_without_bound_feed(self):
        dataset = validate_dataset(xiaohongshu_fixture())
        invalid = request(dataset)
        invalid.update(engine="ic_demo", recommendation_parameters={"mode": "xiaohongshu_public_v2"})
        with self.assertRaises(ValidationError) as caught:
            validate_simulation(invalid, dataset)
        self.assertEqual(caught.exception.field, "simulation.engine")

    def test_catalog_separates_synthetic_and_real_roots(self):
        catalog = platform_catalog()
        self.assertEqual(catalog["errors"], [])
        platform = next(item for item in catalog["items"] if item["platform_id"] == "xiaohongshu")
        self.assertEqual(platform["recommendation_mode"], "xiaohongshu_public_v2")
        self.assertTrue(platform["datasets"])
        self.assertEqual({item["data_kind"] for item in platform["datasets"]}, {"synthetic"})
        mixed_content = next(
            item for item in platform["datasets"]
            if item["event_id"] == "xhs-yunnan-travel-outfit-note-6b017c5b"
        )
        self.assertEqual(mixed_content["data_kind_name"], "真实内容＋合成用户")
        selected = next(item for item in platform["datasets"]
                        if item["event_id"] == "yunnan-zhaotong-wedding-invitation-20261031")
        self.assertIn("-2000-v3-", selected["dataset_id"])
        loaded = platform_dataset("xiaohongshu", selected["dataset_id"])
        loaded_mixed = platform_dataset("xiaohongshu", mixed_content["dataset_id"])
        self.assertEqual(loaded["platform"]["platform_id"], "xiaohongshu")
        self.assertEqual(len(loaded["users"]), selected["stats"]["users"])
        self.assertEqual(selected["stats"]["users"], 2000)
        self.assertEqual(loaded["users"], loaded_mixed["users"])
        self.assertEqual(loaded["metadata"]["public_profile_basis"], loaded_mixed["metadata"]["public_profile_basis"])
        self.assertTrue((ROOT / "data" / "real" / "xiaohongshu" / "README.md").exists())

    def test_public_profile_fixture_matches_generator_and_quotas(self):
        path = ROOT / SOURCE_PROFILE_FILE
        dataset = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(dataset, build_xiaohongshu_synthetic())
        self.assertLessEqual(path.stat().st_size, MAX_REQUEST_BYTES)
        self.assertEqual(len({user['user_id'] for user in dataset['users']}), 2000)
        profiles = [user["profile"] for user in dataset["users"]]
        expected = {
            "gender": {"女性": 1400, "男性": 600},
            "age_group": {"18–24岁": 914, "25–34岁": 760, "35–44岁": 197, "45岁及以上": 129},
            "city_tier": {"二线及以上": 1040, "三线及以下": 960},
        }
        for field, counts in expected.items():
            self.assertEqual(Counter(profile[field] for profile in profiles), counts)
        self.assertEqual(Counter(purpose for profile in profiles for purpose in profile["usage_purposes"]),
                         {"获取信息": 1102, "学习新知": 847, "购物消费": 836})
        for profile in profiles:
            self.assertNotIn("region", profile)
            self.assertNotIn("occupation_context", profile)
            self.assertIn(profile["age_group"], profile["identity_description"])
            self.assertEqual(len(set(profile["interests"])), 3)

    def test_web_exposes_linked_platform_and_dataset_controls(self):
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="platformSelect"', html)
        self.assertIn('id="platformDatasetSelect"', html)
        self.assertIn('id="platformAlgorithmInput"', html)
        self.assertIn("真实内容＋合成用户", html)
        self.assertIn("request.recommendation_parameters={mode:platform.recommendation_mode}", html)

    def test_synthetic_dataset_cannot_claim_a_real_hotness_reference(self):
        data = xiaohongshu_fixture()
        data["evaluation_reference"] = {
            "hotness": {
                "bin_minutes": 30,
                "source_description": "不应伪装为真实数据",
                "points": [
                    {"elapsed_minutes": 0, "original": 1, "repost": 0, "comment": 0},
                    {"elapsed_minutes": 30, "original": 0, "repost": 1, "comment": 0},
                ],
            }
        }
        with self.assertRaises(ValidationError) as caught:
            validate_dataset(data)
        self.assertEqual(caught.exception.field, "dataset.evaluation_reference")

    def test_mixed_dataset_accepts_and_normalizes_hotness_reference(self):
        data = xiaohongshu_fixture()
        data["provenance"]["kind"] = "mixed"
        data["evaluation_reference"] = {
            "hotness": {
                "bin_minutes": 30,
                "source_description": "课题一观测序列",
                "source": "task1://event-1",
                "points": [
                    {"elapsed_minutes": 0, "original": 1, "repost": 0, "comment": 0},
                    {"elapsed_minutes": 30, "original": 0, "repost": 2, "comment": 1},
                ],
            }
        }
        normalized = validate_dataset(data)["evaluation_reference"]["hotness"]
        self.assertEqual(normalized["bin_minutes"], 30)
        self.assertEqual(normalized["points"][1]["repost"], 2)

        bad = copy.deepcopy(data)
        bad["evaluation_reference"]["hotness"]["points"][1]["elapsed_minutes"] = 31
        with self.assertRaises(ValidationError) as caught:
            validate_dataset(bad)
        self.assertEqual(
            caught.exception.field,
            "dataset.evaluation_reference.hotness.points[1].elapsed_minutes",
        )


if __name__ == "__main__":
    unittest.main()
