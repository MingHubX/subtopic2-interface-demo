"""Platform, dataset catalog and fixed recommendation binding checks."""

import copy
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from contracts import MAX_REQUEST_BYTES, ValidationError, validate_dataset, validate_simulation
from generate_platform_demo_data import SOURCE_PROFILE_FILE, build_xiaohongshu_synthetic
from generate_weibo_demo_data import build_weibo_profile_dataset
from platform_registry import platform_config, public_platforms
from server import APIError, Store, platform_catalog, platform_dataset, write_json
from weibo_engagement import count_engagement, sample_engagement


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
    def test_weibo_engagement_counts_once_per_user_and_post_and_plays_video_only(self):
        posts = [
            {'post_id': 'p1', 'action': 'seed', 'parent_post_id': None},
            {'post_id': 'p2', 'action': 'endorse', 'parent_post_id': 'p1'},
            {'post_id': 'p3', 'action': 'comment', 'parent_post_id': 'p1'},
            {'post_id': 'p4', 'action': 'endorse', 'parent_post_id': 'p3'},
        ]
        observations = [
            dict(observation_id=f'o{i}', post_id=post_id, target_user_id='u1', step=i, elapsed_minutes=i * 30,
                 delivery_channel='recommendation' if i < 3 else 'share')
            for i, post_id in enumerate(('p1', 'p1', 'p2', 'p3', 'p4'), 1)
        ]
        profiles = {'u1': {'interests': ['科技'], 'activity_level': 0.6}}
        content = {'modality': 'short_video', 'metadata': {'weibo_topics': ['科技']}}
        rng = SimpleNamespace(random=lambda: 0.0)
        events = sample_engagement(content, posts, observations, profiles, rng)
        self.assertEqual([event['observation_id'] for event in events], ['o1', 'o3', 'o4', 'o5'])
        self.assertEqual([event['played'] for event in events], [True, True, False, False])
        self.assertEqual(count_engagement(events), {'likes': 4, 'collections': 4, 'plays': 2})
        content['modality'] = 'text'
        self.assertEqual(count_engagement(sample_engagement(content, posts, observations, profiles, rng)),
                         {'likes': 4, 'collections': 4, 'plays': 0})

    def test_each_platform_has_one_fixed_recommendation_mode(self):
        self.assertEqual([item["platform_id"] for item in public_platforms()], ["xiaohongshu", "weibo"])
        self.assertEqual(platform_config("xiaohongshu")["recommendation_mode"], "xiaohongshu_public_v2")
        self.assertEqual(platform_config("weibo")["recommendation_mode"], "weibo_public_v1")

    def test_weibo_catalog_lists_observed_wedding_version_only(self):
        catalog = platform_catalog()
        weibo = next(item for item in catalog["items"] if item["platform_id"] == "weibo")
        dataset = build_weibo_profile_dataset()
        wedding_samples = [item for item in weibo["datasets"] if item["event_id"] == dataset["event"]["event_id"]]
        # The real observation package is local and optional in a fresh checkout.
        for item in wedding_samples:
            published = platform_dataset("weibo", item["dataset_id"])
            self.assertIn("hotness", published["evaluation_reference"])
            self.assertEqual(published["users"], dataset["users"])
        with self.assertRaises(APIError) as retired:
            platform_dataset("weibo", dataset["dataset_id"])
        self.assertEqual(retired.exception.status, 404)
        self.assertEqual(len(dataset["users"]), 5000)
        self.assertEqual(len(dataset["relations"]), 30000)
        self.assertTrue(all(user["user_id"].startswith("wb5000-") for user in dataset["users"]))
        self.assertTrue(all(item["stats"]["users"] != 500 for item in weibo["datasets"]))
        quotas = dataset["metadata"]["public_profile_basis"]["target_counts"]
        for field, expected in quotas.items():
            self.assertEqual(Counter(user["profile"][field] for user in dataset["users"]), expected)
        with self.assertRaises(APIError):
            platform_dataset("xiaohongshu", dataset["dataset_id"])

    def test_same_dataset_id_keeps_platform_imports_and_job_history_isolated(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = Path(directory)
            store = Store(runtime)
            self.addCleanup(store.executor.shutdown)
            xhs = xiaohongshu_fixture()
            weibo = copy.deepcopy(xhs)
            weibo["platform"] = {"platform_id": "weibo", "name": "微博"}
            weibo["users"][0]["display_name"] = "微博首发用户"
            weibo["provenance"]["kind"] = "mixed"
            weibo["evaluation_reference"] = {"hotness": {
                "platform_id": "weibo", "event_id": "event-1", "bin_minutes": 30,
                "source_description": "测试用观测曲线",
                "points": [
                    {"elapsed_minutes": 0, "original": 1, "repost": None, "comment": 0},
                    {"elapsed_minutes": 30, "original": 0, "repost": None, "comment": 1},
                ],
            }}
            dataset_id = xhs["dataset_id"]
            # Before platform namespacing all imported files were stored here.
            write_json(runtime / "datasets" / (dataset_id + ".json"), validate_dataset(xhs))
            store.import_dataset(weibo)
            self.assertTrue((runtime / "datasets" / "weibo" / (dataset_id + ".json")).is_file())
            self.assertEqual(store.dataset(dataset_id, "xiaohongshu"), validate_dataset(xhs))
            self.assertEqual(store.dataset(dataset_id, "weibo"), validate_dataset(weibo))
            with self.assertRaises(APIError) as ambiguous:
                store.dataset(dataset_id)
            self.assertEqual(ambiguous.exception.code, "dataset_platform_required")
            invalid = dict(request(weibo), platform_id="xiaohongshu",
                           recommendation_parameters={"mode": "weibo_public_v1"})
            with self.assertRaises(ValidationError):
                store.submit(invalid)
            with self.assertRaises(ValidationError):
                validate_simulation(invalid, weibo)
            wrong_reference = copy.deepcopy(weibo)
            wrong_reference["evaluation_reference"]["hotness"]["platform_id"] = "xiaohongshu"
            with self.assertRaises(ValidationError):
                validate_dataset(wrong_reference)
            requests = {
                "weibo": dict(invalid, platform_id="weibo",
                              recommendation_parameters={"mode": "weibo_public_v1",
                                                         "daily_sessions_at_full_activity": 24}),
                "xiaohongshu": dict(request(xhs), platform_id="xiaohongshu",
                                   recommendation_parameters={"mode": "xiaohongshu_public_v2"}),
            }
            jobs = {platform: store.submit(plan)["job_id"] for platform, plan in requests.items()}
            store.executor.shutdown()
            for platform, job_id in jobs.items():
                history = store.history(platform)
                self.assertEqual([row["job_id"] for row in history["items"]], [job_id])
                self.assertEqual(store.job_dataset(job_id)["platform"]["platform_id"], platform)
            result = store.result(jobs["weibo"])
            self.assertEqual(result["metadata"]["recommendation_mode"], "weibo_public_v1")
            self.assertTrue(result["propagation"]["impressions"])
            self.assertNotIn("feedback_events", result["propagation"])
            engagement = result["propagation"]["engagement_events"]
            self.assertEqual({event['observation_id'] for event in engagement},
                             {row['observation_id'] for row in result['propagation']['observations']})
            for metric, count in count_engagement(engagement).items():
                self.assertEqual(result['summary']['simulated_' + metric], count)
                self.assertEqual(sum(row['new_' + metric] for row in result['timeseries']['items']), count)
            self.assertEqual(result['summary']['simulated_plays'], 0)
            self.assertEqual(result['summary']['seed_post_interactions']['plays'], 0)
            reference = result["evaluation"]["hotness"]["reference"]
            self.assertEqual(reference["available_series"], ["original", "comment"])
            self.assertIsNone(reference["points"][0]["total"])
            self.assertFalse(store.result(jobs["xiaohongshu"])["evaluation"]["hotness"]["comparison"]["reference_available"])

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

    def test_large_datasets_are_accepted_across_platforms(self):
        xhs = xiaohongshu_fixture()
        user_count = 55_100
        xhs["users"] = [dict(xhs["users"][0], user_id=f"u{i}") for i in range(1, user_count + 1)]
        self.assertEqual(len(validate_dataset(xhs)["users"]), user_count)
        weibo = dict(xhs, platform={"platform_id": "weibo", "name": "微博"})
        dataset = validate_dataset(weibo)
        self.assertEqual(len(dataset["users"]), user_count)
        plan = dict(request(dataset), platform_id="weibo",
                    publisher_ids=[user["user_id"] for user in dataset["users"]],
                    recommendation_parameters={"mode": "weibo_public_v1"})
        normalized = validate_simulation(plan, dataset)
        self.assertEqual(len(normalized["publisher_ids"]), user_count)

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
        self.assertIn("-2000-v4-", selected["dataset_id"])
        loaded = platform_dataset("xiaohongshu", selected["dataset_id"])
        loaded_mixed = platform_dataset("xiaohongshu", mixed_content["dataset_id"])
        self.assertEqual(loaded["platform"]["platform_id"], "xiaohongshu")
        self.assertEqual(len(loaded["users"]), selected["stats"]["users"])
        self.assertEqual(selected["stats"]["users"], 2000)
        self.assertEqual(loaded["users"], loaded_mixed["users"])
        self.assertEqual(loaded["metadata"]["public_profile_basis"], loaded_mixed["metadata"]["public_profile_basis"])
        self.assertTrue((ROOT / "data" / "real" / "xiaohongshu" / "README.md").exists())

    def test_catalog_wedding_import_coexists_with_previous_version(self):
        current = json.loads((ROOT / SOURCE_PROFILE_FILE).read_text(encoding="utf-8"))
        previous_id = "synthetic-xiaohongshu-zhaotong-wedding-2000-v3-20261031"
        previous = copy.deepcopy(current)
        previous.update(dataset_id=previous_id, data_version="xiaohongshu-synthetic-profile-v3-2000-seed-20261031")
        previous["metadata"]["scenario_assumptions"] = [
            "不设置传播层数和总轮数上限；个人发表上限和冷却仍是行为约束，手动停止保留部分结果。",
        ]
        platform_id = "xiaohongshu"
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory))
            self.addCleanup(store.executor.shutdown)
            write_json(store.dataset_path(previous_id), previous)
            write_json(store.dataset_path(previous_id, platform_id), previous)

            dataset = platform_dataset(platform_id, current["dataset_id"])
            receipt = store.import_dataset(dataset)
            self.assertEqual(receipt, store.import_dataset(dataset))
            self.assertEqual(receipt["stats"]["users"], 2000)
            self.assertEqual(store.dataset(receipt["dataset_id"], platform_id), current)
            self.assertEqual(store.dataset(previous_id, platform_id), previous)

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
        self.assertIn("datasetSourceLabel(isInput?data.provenance.kind:item.provenance_kind)", html)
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
