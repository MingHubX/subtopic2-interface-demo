"""Check that the displayed user's policy controls Weibo opening and contact."""

import json
import unittest
from contextlib import closing
from unittest.mock import patch

from agent_model import run_agent_simulation
from api_policy import APIPolicy
from contracts import validate_dataset, validate_simulation
from test_agent_model import EagerPolicy, ZeroRandom, fixture, request
from test_api_policy import KEY, PARAMETERS, response


def opening_case():
    data = fixture(values=(0.5,) * 4, edges=[])
    data["platform"] = {"platform_id": "weibo", "name": "微博"}
    data["contents"][0].update(title="温泉旅行", text="温泉景点简介。" + "仅正文可见" * 60)
    data["users"][2]["profile"]["interests"] = ["温泉"]
    data["users"][3]["profile"]["interests"] = ["篮球"]
    body = request(data, steps=1)
    body["publisher_ids"] = ["u1", "u2"]
    body["time_parameters"]["duration_minutes"] = 1
    body["recommendation_parameters"] = {"mode": "weibo_public_v1", "exploration_rate": 0,
                                         "open_probability": 0}
    return validate_dataset(data), body


class WeiboOpeningTests(unittest.TestCase):
    def test_same_display_score_can_yield_different_personal_actions_without_a_seed(self):
        data, body = opening_case()
        del body["random_seed"]
        body = validate_simulation(body, data)
        self.assertNotIn("open_probability", body["recommendation_parameters"])
        self.assertNotIn("random_seed", body)

        with patch("agent_model.random.SystemRandom", return_value=ZeroRandom()):
            with patch("agent_model.random.Random", side_effect=AssertionError("seeded random stream")):
                result = run_agent_simulation(data, body, policy=EagerPolicy(publish=False))
        self.assertNotIn("random_seed", result["metadata"])
        propagation = result["propagation"]
        relevant = [row for row in propagation["impressions"] if row["target_user_id"] in ("u3", "u4")]
        self.assertEqual(len(relevant), 4)
        self.assertEqual(len({row["ranking_score"] for row in relevant}), 1)
        self.assertTrue(all(row["opened"] == (row["target_user_id"] == "u3") for row in relevant))
        self.assertEqual({row["target_user_id"] for row in propagation["observations"]}, {"u3"})
        self.assertTrue(all(row["open_decision"]["source"] == "local_rules" for row in relevant))
        self.assertTrue(all(row["contact_probability"] is None for row in relevant))

    def test_api_batches_only_own_previews_and_keeps_only_valid_opened_contacts(self):
        data, body = opening_case()
        body.update(engine="ollama_agent_demo", llm_parameters=dict(PARAMETERS))
        body = validate_simulation(body, data)

        def simulate_transport(path, body):
            payload = json.loads(body["messages"][1]["content"])
            context, schema = payload["context"], payload["response_schema"]
            if "previews" not in context:
                source = schema["properties"]["source_memory_id"]["enum"][0]
                return response(action="read", source_memory_id=source, evidence_memory_ids=[source])
            previews = context["previews"]
            self.assertNotIn("ranking_score", previews[0])
            self.assertLessEqual(len(previews[0]["excerpt"]), 180)
            interests = context["profile"]["interests"]
            if interests == ["篮球"]:
                choices = {"other-post": {"action": "open", "reason": "不是本人的预览"}}
            else:
                action = "open" if interests == ["温泉"] else "skip"
                choices = {post["post_id"]: {"action": action, "reason": "依照本人兴趣"} for post in previews}
            return {"done": True, "message": {"content": json.dumps(choices)}}

        with closing(APIPolicy(PARAMETERS, KEY, max_concurrent_calls=2)) as policy:
            with patch("agent_model.random.Random", return_value=ZeroRandom()), patch.object(
                    policy, "_request_json", side_effect=simulate_transport):
                result = run_agent_simulation(data, body, policy=policy)
        exposed = result["propagation"]["impressions"]
        opened = [row for row in exposed if row["opened"]]
        self.assertEqual(len(opened), 2)
        self.assertTrue(all(row["target_user_id"] == "u3" for row in opened))
        self.assertTrue(all(row["contact_probability"] is None for row in exposed))
        self.assertEqual({row["impression_id"] for row in result["propagation"]["observations"]},
                         {row["impression_id"] for row in opened})
        self.assertEqual(len({row["open_decision"]["model_call_id"] for row in opened}), 1)
        invalid = [row for row in exposed if row["target_user_id"] == "u4"]
        self.assertTrue(all(row["open_decision"]["action"] == "undecided" for row in invalid))
        opening_calls = [row for row in result["llm"]["calls"] if row.get("stage") == "recommendation_open"]
        self.assertEqual(sum(row["user_id"] == "u3" for row in opening_calls), 1)
        self.assertEqual(sum(row["user_id"] == "u4" for row in opening_calls), 3)
