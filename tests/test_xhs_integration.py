"""Contract-to-agent checks for the optional Xiaohongshu-inspired feed."""

import copy
import unittest
from unittest.mock import patch

from agent_model import run_agent_simulation
from contracts import ValidationError, validate_dataset, validate_simulation


class ZeroRandom:
    def random(self):
        return 0.0


class PublishObservedPolicy:
    """Publish only from a source present in the agent's own observation ledger."""

    def decide(self, context, rng):
        source = context["memories"][0]
        can_publish = (context["post_count"] < context["agent_parameters"]["max_posts_per_agent"]
                       and context["step"] >= context["next_allowed_step"])
        return {"action": "endorse" if can_publish else "read",
                "source_post_id": source["post_id"],
                "observation_id": source["observation_id"],
                "evidence_memory_ids": [source["memory_id"]],
                "scheduled_step": None, "reason": "仅引用本人实际打开的模拟帖子",
                "_publication_probability": 1.0 if can_publish else 0.0}


class PublishObservedLlmPolicy(PublishObservedPolicy):
    def decide(self, context, rng):
        decision = super().decide(context, rng)
        decision["_publication_probability"] = None
        return decision


def dataset(user_count=2, relations=None):
    return {
        "schema_version": "1.0", "dataset_id": "xhs-integration", "data_version": "v1",
        "provenance": {"kind": "synthetic", "description": "小红书式推荐集成测试的虚构用户和图文"},
        "platform": {"platform_id": "synthetic-rednote", "name": "合成图文信息流"},
        "event": {"event_id": "synthetic-travel", "title": "虚构旅行体验",
                  "fact_anchor": "全部为虚构测试数据"},
        "contents": [{"content_id": "c1", "modality": "image_text", "title": "云南旅游笔记",
                      "text": "虚构的云南出行体验。", "stance": 0.7,
                      "metadata": {"recommendation_topics": ["云南旅游"],
                                   "visual_tags": ["山景"]}}],
        "cohorts": [{"cohort_id": "g1", "name": "虚构测试圈"}],
        "users": [{"user_id": "u" + str(i), "display_name": "虚构用户" + str(i),
                   "cohort_id": "g1", "role": "audience", "opinion": 0.2,
                   "profile": {"activity_level": 1, "interests": ["云南旅游"]}}
                  for i in range(1, user_count + 1)],
        "relations": relations if relations is not None else [],
    }


def request(data, *, mode="xiaohongshu_like_v1", duration=30, step=30,
            half_life=30, open_probability=1, seed=17):
    body = {"dataset_id": data["dataset_id"], "content_id": "c1",
            "publisher_ids": ["u1"], "engine": "local_agent_demo", "random_seed": seed,
            "time_parameters": {"step_minutes": step, "half_life_minutes": half_life,
                                "duration_minutes": duration}}
    if mode is not None:
        body["recommendation_parameters"] = {
            "mode": mode, "feed_size": 1, "max_impressions_per_step": 20,
            "daily_sessions_at_full_activity": 24, "exploration_rate": 0,
            "open_probability": open_probability}
    return body


def run(data, body, *, zero_random=False, policy=None):
    validated_data = validate_dataset(copy.deepcopy(data))
    validated_request = validate_simulation(copy.deepcopy(body), validated_data)
    if zero_random:
        with patch("agent_model.random.Random", return_value=ZeroRandom()):
            return run_agent_simulation(validated_data, validated_request,
                                        policy=policy or PublishObservedPolicy())
    return run_agent_simulation(validated_data, validated_request,
                                policy=policy or PublishObservedPolicy())


class XiaohongshuIntegrationTests(unittest.TestCase):
    def test_public_v2_runs_through_agent_environment_with_audit_fields(self):
        data = dataset(user_count=3)
        result = run(data, request(data, mode="xiaohongshu_public_v2"), zero_random=True)
        impression = result["propagation"]["impressions"][0]
        self.assertEqual(result["metadata"]["recommendation_mode"], "xiaohongshu_public_v2")
        self.assertEqual(impression["algorithm_version"], "xiaohongshu-public-mechanism-2.1-feedback")
        self.assertTrue(impression["recall_sources"])
        self.assertIn("position_bias", impression)
        self.assertIn("diversity_penalty", impression)
        self.assertIn("feedback_adjustment", impression)
        feedback = result["propagation"]["feedback_events"][0]
        self.assertEqual(feedback["impression_id"], impression["impression_id"])
        self.assertEqual(impression["feedback_event_id"], feedback["feedback_event_id"])
        self.assertEqual(feedback["feedback_source"], "synthetic_rules")
        self.assertFalse(feedback["calibrated"])
        self.assertEqual(result["summary"]["simulated_not_interested"],
                         len(result["propagation"]["feedback_events"]))
        profile = result["agents"]["items"][1]["recommendation_feedback"]
        self.assertEqual(profile["feedback_events"], 1)
        self.assertFalse(profile["calibrated"])

    def test_request_is_opt_in_and_rejects_unsupported_combinations(self):
        data = dataset()
        old = request(data, mode=None)
        normalized = validate_simulation(old, validate_dataset(data))
        self.assertNotIn("recommendation_parameters", normalized)
        old_result = run(data, old, zero_random=True)
        self.assertNotIn("impressions", old_result["propagation"])
        self.assertFalse(old_result["metadata"].get("platform_recommendation_modeled", False))

        invalid = request(data)
        invalid["engine"] = "ic_demo"
        with self.assertRaises(ValidationError):
            validate_simulation(invalid, validate_dataset(data))
        invalid = request(data)
        del invalid["time_parameters"]["duration_minutes"]
        with self.assertRaises(ValidationError):
            validate_simulation(invalid, validate_dataset(data))
        invalid = request(data)
        invalid["recommendation_parameters"]["feed_size"] = 0
        with self.assertRaises(ValidationError):
            validate_simulation(invalid, validate_dataset(data))

    def test_non_relation_display_opens_then_enters_evidence_and_graph(self):
        result = run(dataset(), request(dataset()), zero_random=True)
        impressions = result["propagation"]["impressions"]
        observations = result["propagation"]["observations"]
        self.assertEqual(len(impressions), 1)
        self.assertEqual(len(observations), 1)
        impression, observation = impressions[0], observations[0]
        self.assertEqual(impression["channel"], "recommendation")
        self.assertTrue(impression["opened"])
        self.assertEqual(observation["impression_id"], impression["impression_id"])
        self.assertEqual(observation["delivery_channel"], "recommendation")
        self.assertEqual(observation["target_user_id"], "u2")
        self.assertEqual(result["summary"]["total_activated_users"], 2)
        self.assertEqual(result["summary"]["recommended_impressions"], 1)
        self.assertEqual(result["graph"]["edges"][0]["impression_id"], impression["impression_id"])
        self.assertEqual(result["propagation"]["edges"][0]["observation_id"], observation["observation_id"])
        self.assertEqual(result["propagation"]["edges"][0]["delivery_channel"], "recommendation")
        self.assertEqual(result["agents"]["items"][1]["seen_posts"], [impression["post_id"]])

    def test_short_video_note_can_be_recommended_from_supplied_metadata(self):
        data = dataset()
        data["contents"][0].update(modality="short_video", text="")
        result = run(data, request(data), zero_random=True)
        self.assertEqual(result["metadata"]["content_modality"], "short_video")
        self.assertEqual(result["summary"]["simulated_impressions"], 1)
        self.assertEqual(result["propagation"]["impressions"][0]["score_components"]["interest_match"], 1.0)

    def test_api_engine_feed_preserves_unestimated_action_probability(self):
        data = dataset()
        body = request(data)
        body["engine"] = "ollama_agent_demo"
        body["llm_parameters"] = {"provider": "deepseek", "model": "deepseek-flash",
                                  "max_calls": 80, "timeout_seconds": 60,
                                  "temperature": 0.2, "max_output_tokens": 384}
        result = run(data, body, zero_random=True, policy=PublishObservedLlmPolicy())
        self.assertEqual(result["metadata"]["recommendation_mode"], "xiaohongshu_like_v1")
        self.assertEqual(result["summary"]["simulated_opens"], 1)
        self.assertIn("llm", result)
        self.assertFalse(result["metadata"]["llm_used"])
        edge = result["graph"]["edges"][0]
        self.assertEqual(edge["probability_kind"], "conditional_on_display_not_marginal")
        self.assertIsNone(edge["probability"])
        self.assertIsNone(edge["action_probability"])

    def test_display_without_open_does_not_become_contact_or_memory(self):
        data = dataset()
        result = run(data, request(data, open_probability=0), zero_random=True)
        impressions = result["propagation"]["impressions"]
        self.assertEqual(len(impressions), 1)
        self.assertFalse(impressions[0]["opened"])
        self.assertEqual(result["propagation"]["observations"], [])
        self.assertEqual(result["propagation"]["edges"], [])
        self.assertEqual(result["summary"]["simulated_opens"], 0)
        self.assertEqual(result["summary"]["agent_decisions"], 0)
        target = next(row for row in result["agents"]["items"] if row["user_id"] == "u2")
        self.assertEqual(target["shown_posts"], [impressions[0]["post_id"]])
        self.assertEqual(target["seen_posts"], [])
        self.assertEqual(target["memory_count"], 0)

    def test_duration_and_original_topic_half_life_survive_recommendation(self):
        data = dataset()
        result = run(data, request(data, duration=75, step=30, half_life=30,
                                   open_probability=0.5), zero_random=True)
        items = result["timeseries"]["items"]
        self.assertEqual([row["elapsed_minutes"] for row in items], [0, 30, 60, 75])
        self.assertEqual(result["summary"]["finished_reason"], "horizon_reached")
        self.assertEqual(result["summary"]["requested_duration_minutes"], 75)
        self.assertAlmostEqual(result["summary"]["final_freshness_factor"], 2 ** (-75 / 30))
        impressions = result["propagation"]["impressions"]
        self.assertEqual(len({(row["target_user_id"], row["post_id"]) for row in impressions}),
                         len(impressions))
        for row in impressions:
            self.assertAlmostEqual(row["contact_probability"],
                                   row["base_contact_probability"] *
                                   2 ** (-row["elapsed_minutes"] / 30))

    def test_same_seed_reproduces_full_feed_and_actions(self):
        data = dataset(user_count=5)
        body = request(data, duration=120, step=30, half_life=43200,
                       open_probability=0.7, seed=398)
        first = run(data, body)
        second = run(data, body)
        self.assertEqual(first["summary"], second["summary"])
        self.assertEqual(first["propagation"], second["propagation"])
        self.assertEqual(first["agents"]["decisions"], second["agents"]["decisions"])
        for post in first["propagation"]["posts"]:
            if post["action"] == "seed":
                continue
            observation = next(row for row in first["propagation"]["observations"]
                               if row["observation_id"] == post["source_observation_id"])
            self.assertLess(observation["step"], post["step"] + 1)
            self.assertEqual(observation["target_user_id"], post["author_id"])


if __name__ == "__main__":
    unittest.main()
