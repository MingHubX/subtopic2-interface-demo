"""The external API policy and simulation environment with mocked HTTP."""

import copy
import json
import threading
from contextlib import closing
import unittest
from unittest.mock import patch

from agent_model import run_agent_simulation, validate_decision
from api_policy import APIPolicy, APIPolicyError
from test_agent_model import EagerPolicy, ZeroRandom, fixture, request
from test_api_policy import FakeHTTP, KEY, PARAMETERS, context as policy_context, response


def body(data, **changes):
    value = request(data, **changes)
    value.update(engine="ollama_agent_demo", llm_parameters=dict(PARAMETERS))
    return value


class DynamicHTTP(FakeHTTP):
    def __call__(self, path, request_body=None):
        if path != "/api/chat":
            return super().__call__(path, request_body)
        self.requests.append((path, copy.deepcopy(request_body)))
        schema = json.loads(request_body["messages"][1]["content"])["response_schema"]
        memory_id = schema["properties"]["source_memory_id"]["enum"][0]
        actions = schema["properties"]["action"]["enum"]
        action = "endorse" if "endorse" in actions else actions[0]
        return response(action=action, source_memory_id=memory_id, evidence_memory_ids=[memory_id])


class APIModelTests(unittest.TestCase):
    def run_mock(self, dataset, value=None):
        transport = DynamicHTTP()
        progress = []
        policy = APIPolicy(PARAMETERS, KEY, progress_callback=progress.append)
        with patch("agent_model.random.Random", return_value=ZeroRandom()), patch("api_policy.APIPolicy._request_json", side_effect=transport):
            result = run_agent_simulation(dataset, value or body(dataset), decision_callback=progress.append, policy=policy)
        return result, transport, progress

    def test_model_calls_create_real_post_edges_with_no_invented_probabilities(self):
        data = fixture(edges=[(1, 2), (2, 3), (3, 1)])
        result, transport, progress = self.run_mock(data)
        self.assertEqual(result["metadata"]["engine_version"], "ollama-agent-demo-2.0-api")
        self.assertEqual(result["metadata"]["agent_policy"], "compatible_api")
        self.assertTrue(result["metadata"]["llm_used"])
        self.assertTrue(result["metadata"]["text_semantics_modeled"])
        self.assertEqual(result["metadata"]["llm_model"], PARAMETERS["model"])
        self.assertEqual(result["agents"]["policy"], "compatible_api")
        self.assertEqual(result["summary"]["llm_calls"], len(result["llm"]["calls"]))
        self.assertEqual(len(result["llm"]["calls"]), len([path for path, _ in transport.requests if path == "/api/chat"]))
        self.assertEqual(result["llm"]["summary"]["call_count"], progress[-1]["completed_calls"])
        for edge in result["graph"]["edges"]:
            self.assertIsNone(edge["probability"])
            self.assertIsNone(edge["action_probability"])
            self.assertEqual(edge["probability_kind"], "not_estimated")
            self.assertAlmostEqual(edge["contact_probability"], edge["base_contact_probability"] * edge["freshness_factor"])
        posts = {row["post_id"]: row for row in result["propagation"]["posts"]}
        observations = {row["observation_id"]: row for row in result["propagation"]["observations"]}
        for edge in result["propagation"]["edges"]:
            target = posts[edge["target_post_id"]]
            source = posts[edge["source_post_id"]]
            observed = observations[edge["observation_id"]]
            self.assertEqual(observed["post_id"], source["post_id"])
            self.assertEqual(observed["target_user_id"], target["author_id"])
            self.assertLess(source["step"], target["step"])
            self.assertLessEqual(observed["step"], target["step"])
        json.dumps(result, ensure_ascii=False, allow_nan=False)

    def test_parallel_direct_calls_preserve_round_order_and_audit_links(self):
        data = fixture((.8,) * 21, edges=[(1, user) for user in range(2, 22)])
        transport = DynamicHTTP()
        first_wave = threading.Barrier(16)
        lock = threading.Lock()
        progress = []
        requests = 0

        def network(path, payload):
            nonlocal requests
            with lock:
                requests += 1
                wait_for_wave = requests <= 16
            if wait_for_wave:
                first_wave.wait(timeout=5)
            return transport(path, payload)

        with closing(APIPolicy(PARAMETERS, KEY, progress_callback=progress.append,
                               max_concurrent_calls=16)) as policy:
            with patch("agent_model.random.Random", return_value=ZeroRandom()), \
                    patch.object(policy, "_request_json", side_effect=network):
                result = run_agent_simulation(data, body(data, steps=1), policy=policy)

        decisions = result["agents"]["decisions"]
        self.assertEqual(len(decisions), 20)
        self.assertEqual([row["user_id"] for row in decisions], sorted(row["user_id"] for row in decisions))
        calls = result["llm"]["calls"]
        self.assertEqual([row["call_id"] for row in calls], [f"q{i:06d}" for i in range(1, 21)])
        caller = {row["call_id"]: row["user_id"] for row in calls}
        self.assertTrue(all(caller[row["model_call_id"]] == row["user_id"] for row in decisions))
        self.assertEqual([event["completed_calls"] for event in progress if "audit_record" in event],
                         list(range(1, 21)))
        self.assertEqual(result["metadata"]["llm_max_concurrent_calls"], 16)

    def test_parallel_decisions_reserve_the_shared_call_budget(self):
        candidates = {f"u{i}": {**policy_context(), "user_id": f"u{i}"} for i in range(2, 22)}
        with closing(APIPolicy({**PARAMETERS, "max_calls": 3}, KEY, max_concurrent_calls=16)) as policy:
            with patch.object(policy, "_request_json", return_value=response()) as network:
                with self.assertRaises(APIPolicyError) as caught:
                    policy.decide_batch(candidates)
        self.assertEqual(caught.exception.code, "api_call_budget_exceeded")
        self.assertEqual(network.call_count, 3)
        self.assertEqual(len(policy.report()["calls"]), 3)

    def test_cancel_parallel_round_keeps_inflight_audit_and_skips_next_batch(self):
        stop = threading.Event()
        inflight = threading.Barrier(2, action=stop.set)
        candidates = {f"u{i}": {**policy_context(), "user_id": f"u{i}"} for i in range(2, 6)}

        def network(_path, _payload):
            inflight.wait(timeout=5)
            return response()

        with closing(APIPolicy(PARAMETERS, KEY, should_cancel=stop.is_set, max_concurrent_calls=2)) as policy:
            with patch.object(policy, "_request_json", side_effect=network) as call:
                proposals = policy.decide_batch(candidates)
        self.assertEqual(list(proposals), ["u2", "u3"])
        self.assertEqual(call.call_count, 2)
        self.assertEqual(len(policy.report()["calls"]), 2)

    def test_each_real_call_only_contains_its_agent_observed_sources(self):
        data = fixture((.8, -.8, .2, -.2), edges=[(1, 3), (2, 4)])
        value = body(data)
        value["publisher_ids"] = ["u1", "u2"]
        result, _, _ = self.run_mock(data, value)
        observations = {row["memory_id"]: row for row in result["propagation"]["observations"]}
        for call in result["llm"]["calls"]:
            prompt = json.loads(call["request"]["messages"][1]["content"])["context"]
            self.assertEqual(prompt["user_id"], call["user_id"])
            for memory in prompt["received_sources"]:
                observed = observations[memory["memory_id"]]
                self.assertEqual(observed["target_user_id"], call["user_id"])
                self.assertLessEqual(observed["step"], call["step"])
            self.assertNotIn("all_agents", prompt)
            self.assertNotIn("all_posts", prompt)

    def test_each_successful_contact_gets_its_own_source_bound_api_call(self):
        data = fixture((.8, .8, .8, .8), edges=[(1, 3)])
        value = body(data, steps=1, cooldown_steps=1)
        value["publisher_ids"] = ["u1", "u2"]
        value["time_parameters"] = {"step_minutes": 30, "half_life_minutes": 180,
                                    "duration_minutes": 30}
        value["recommendation_parameters"] = {
            "mode": "xiaohongshu_like_v1", "feed_size": 2,
            "max_impressions_per_step": 20,
            "daily_sessions_at_full_activity": 24,
            "exploration_rate": 0.15, "open_probability": 1,
        }
        result, _, _ = self.run_mock(data, value)

        contacts = [row for row in result["propagation"]["observations"]
                    if row["target_user_id"] == "u3"]
        self.assertEqual(len(contacts), 2)
        self.assertEqual({row["delivery_channel"] for row in contacts}, {"share", "recommendation"})
        contact_ids = {row["observation_id"] for row in contacts}

        calls = [row for row in result["llm"]["calls"] if row["user_id"] == "u3"]
        decisions = [row for row in result["agents"]["decisions"] if row["user_id"] == "u3"]
        self.assertEqual(len(calls), len(contacts))
        self.assertEqual(len(decisions), len(contacts))
        self.assertEqual(result["summary"]["api_contact_decisions"],
                         len(result["propagation"]["observations"]))
        self.assertEqual(result["metadata"]["api_decision_trigger_mode"],
                         "per_successful_contact")
        self.assertEqual({row["trigger_observation_id"] for row in decisions}, contact_ids)
        self.assertEqual({row["observation_id"] for row in decisions}, contact_ids)

        for call in calls:
            request_body = json.loads(call["request"]["messages"][1]["content"])
            prompt = request_body["context"]
            trigger_memory = prompt["trigger_memory_id"]
            self.assertEqual(
                request_body["response_schema"]["properties"]["source_memory_id"]["enum"],
                [trigger_memory],
            )
            self.assertIn(trigger_memory, {row["memory_id"] for row in prompt["received_sources"]})

        same_step_posts = [row for row in result["propagation"]["posts"]
                           if row["author_id"] == "u3" and row["step"] == 1]
        self.assertLessEqual(len(same_step_posts), 1)

    def test_plan_execution_needs_no_new_calls_and_authors_can_keep_posting(self):
        data = fixture((.8, .2), edges=[(1, 2), (2, 1)])
        result, _, _ = self.run_mock(data, body(data, steps=21, cooldown_steps=3))
        decisions = result["agents"]["decisions"]
        deferred = next(row for row in decisions if row["scheduled_step"] is not None)
        self.assertEqual(deferred["decision_source"], "api")
        executed = next(row for row in decisions if row["user_id"] == deferred["user_id"] and row["step"] == deferred["scheduled_step"])
        self.assertEqual(executed["decision_source"], "environment")
        self.assertIsNone(executed["model_call_id"])
        self.assertTrue(executed["executed"])
        self.assertEqual(executed["source_post_id"], deferred["source_post_id"])
        environment = [row for row in decisions if row["decision_source"] == "environment"]
        self.assertGreater(len(environment), 0)
        self.assertEqual(result["summary"]["llm_calls"], len([row for row in decisions if row["decision_source"] == "api"]))
        for user in result["agents"]["items"]:
            self.assertGreater(user["post_count"], 5)

    def test_no_contacts_means_configured_model_but_no_claim_of_actual_inference(self):
        data = fixture(edges=[])
        policy = APIPolicy(PARAMETERS, KEY)
        with patch.object(policy, "_request_json") as network:
            result = run_agent_simulation(data, body(data), policy=policy)
        network.assert_not_called()
        self.assertFalse(result["metadata"]["llm_used"])
        self.assertFalse(result["metadata"]["text_semantics_modeled"])
        self.assertEqual(result["metadata"]["agent_policy"], "compatible_api")
        self.assertEqual(result["summary"]["llm_calls"], 0)
        self.assertEqual(result["llm"]["calls"], [])
        self.assertEqual(result["llm"]["model_digest"], "")

    def test_invalid_model_output_skips_only_this_decision_with_failed_audit(self):
        data = fixture()
        progress = []
        invalid = response(source_memory_id="not-seen")
        transport = FakeHTTP([invalid, invalid, invalid])
        policy = APIPolicy(PARAMETERS, KEY, progress_callback=progress.append)
        with patch("agent_model.random.Random", return_value=ZeroRandom()), patch.object(policy, "_request_json", side_effect=transport):
            result = run_agent_simulation(data, body(data), decision_callback=progress.append, policy=policy)
        audits = [event["audit_record"] for event in progress if "audit_record" in event]
        self.assertEqual(len(audits), 3)
        self.assertTrue(all(row["error"]["code"] == "api_decision_invalid" for row in audits))
        skipped = result["agents"]["decisions"][0]
        self.assertTrue(skipped["skipped"])
        self.assertEqual(skipped["decision_source"], "validation_skip")
        self.assertFalse(skipped["executed"])
        self.assertEqual(result["summary"]["llm_skipped_decisions"], 1)
        self.assertEqual(result["summary"]["total_posts"], 1)

    def test_rule_engine_never_imports_or_calls_model_adapter_or_adds_new_output_fields(self):
        data = fixture()
        with patch("api_policy.APIPolicy") as adapter:
            result = run_agent_simulation(data, request(data), policy=EagerPolicy())
        adapter.assert_not_called()
        self.assertNotIn("llm", result)
        self.assertNotIn("llm_calls", result["summary"])
        self.assertEqual(result["metadata"]["agent_policy"], "local_rules")
        self.assertFalse(result["metadata"]["llm_used"])
        self.assertTrue(all("decision_source" not in row and "model_call_id" not in row for row in result["agents"]["decisions"]))
        self.assertTrue(all(isinstance(row["probability"], float) and "probability_kind" not in row for row in result["graph"]["edges"]))

    def test_environment_only_allows_null_publication_probability_in_api_mode(self):
        source = policy_context()
        proposal = {"action": "endorse", "source_post_id": "p1", "observation_id": "o1",
                    "evidence_memory_ids": ["m-o1"], "scheduled_step": None, "reason": "模型选择，非概率估计。",
                    "_publication_probability": None}
        observations = {"o1": {"observation_id": "o1", "memory_id": "m-o1", "post_id": "p1", "target_user_id": "u2", "step": 1}}
        posts = {"p1": {"post_id": "p1", "author_id": "u1", "step": 0}}
        with self.assertRaises(ValueError):
            validate_decision(proposal, source, observations, posts)
        source["decision_mode"] = "api"
        validate_decision(proposal, source, observations, posts)
        for probability in [0, .8, 1, True, float("nan")]:
            with self.subTest(probability=probability), self.assertRaises(ValueError):
                validate_decision({**proposal, "_publication_probability": probability}, source, observations, posts)


if __name__ == "__main__":
    unittest.main()
