"""The Qwen policy and simulation environment integrated with mocked Ollama."""

import copy
import json
import unittest
from unittest.mock import patch

from agent_model import run_agent_simulation, validate_decision
from ollama_policy import MODEL, OllamaPolicyError
from test_agent_model import EagerPolicy, ZeroRandom, fixture, request
from test_ollama_policy import FakeHTTP, PARAMETERS, context as policy_context, response


def body(data, **changes):
    value = request(data, **changes)
    value.update(engine="ollama_agent_demo", llm_parameters=dict(PARAMETERS))
    return value


class DynamicHTTP(FakeHTTP):
    def __call__(self, path, request_body=None):
        if path != "/api/chat":
            return super().__call__(path, request_body)
        self.requests.append((path, copy.deepcopy(request_body)))
        memory_id = request_body["format"]["properties"]["source_memory_id"]["enum"][0]
        return response(source_memory_id=memory_id, evidence_memory_ids=[memory_id])


class OllamaModelTests(unittest.TestCase):
    def run_mock(self, dataset, value=None):
        transport = DynamicHTTP()
        progress = []
        with patch("agent_model.random.Random", return_value=ZeroRandom()), patch("ollama_policy.OllamaPolicy._request_json", side_effect=transport):
            result = run_agent_simulation(dataset, value or body(dataset), decision_callback=progress.append)
        return result, transport, progress

    def test_model_calls_create_real_post_edges_with_no_invented_probabilities(self):
        data = fixture(edges=[(1, 2), (2, 3), (3, 1)])
        result, transport, progress = self.run_mock(data)
        self.assertEqual(result["metadata"]["engine_version"], "ollama-agent-demo-1.2")
        self.assertEqual(result["metadata"]["agent_policy"], "ollama_qwen25")
        self.assertTrue(result["metadata"]["llm_used"])
        self.assertTrue(result["metadata"]["text_semantics_modeled"])
        self.assertEqual(result["metadata"]["llm_model"], MODEL)
        self.assertEqual(result["agents"]["policy"], "ollama_qwen25")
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

    def test_plans_and_publication_caps_are_environment_decisions_without_new_calls(self):
        data = fixture((.8, .2), edges=[(1, 2), (2, 1)])
        result, _, _ = self.run_mock(data, body(data, steps=15, cooldown_steps=3))
        decisions = result["agents"]["decisions"]
        deferred = next(row for row in decisions if row["scheduled_step"] is not None)
        self.assertEqual(deferred["decision_source"], "ollama")
        executed = next(row for row in decisions if row["user_id"] == deferred["user_id"] and row["step"] == deferred["scheduled_step"])
        self.assertEqual(executed["decision_source"], "environment")
        self.assertIsNone(executed["model_call_id"])
        self.assertTrue(executed["executed"])
        self.assertEqual(executed["source_post_id"], deferred["source_post_id"])
        environment = [row for row in decisions if row["decision_source"] == "environment"]
        self.assertGreater(len(environment), 0)
        self.assertEqual(result["summary"]["llm_calls"], len([row for row in decisions if row["decision_source"] == "ollama"]))
        for user in result["agents"]["items"]:
            self.assertLessEqual(user["post_count"], 3)

    def test_no_contacts_means_configured_model_but_no_claim_of_actual_inference(self):
        data = fixture(edges=[])
        with patch("ollama_policy.OllamaPolicy._request_json") as network:
            result = run_agent_simulation(data, body(data))
        network.assert_not_called()
        self.assertFalse(result["metadata"]["llm_used"])
        self.assertFalse(result["metadata"]["text_semantics_modeled"])
        self.assertEqual(result["metadata"]["agent_policy"], "ollama_qwen25")
        self.assertEqual(result["summary"]["llm_calls"], 0)
        self.assertEqual(result["llm"]["calls"], [])
        self.assertEqual(result["llm"]["model_digest"], "")

    def test_invalid_model_output_skips_only_this_decision_with_failed_audit(self):
        data = fixture()
        progress = []
        invalid = response(source_memory_id="not-seen")
        transport = FakeHTTP([invalid, invalid, invalid])
        with patch("agent_model.random.Random", return_value=ZeroRandom()), patch("ollama_policy.OllamaPolicy._request_json", side_effect=transport):
            result = run_agent_simulation(data, body(data), decision_callback=progress.append)
        audits = [event["audit_record"] for event in progress if "audit_record" in event]
        self.assertEqual(len(audits), 3)
        self.assertTrue(all(row["error"]["code"] == "ollama_decision_invalid" for row in audits))
        skipped = result["agents"]["decisions"][0]
        self.assertTrue(skipped["skipped"])
        self.assertEqual(skipped["decision_source"], "validation_skip")
        self.assertFalse(skipped["executed"])
        self.assertEqual(result["summary"]["llm_skipped_decisions"], 1)
        self.assertEqual(result["summary"]["total_posts"], 1)

    def test_rule_engine_never_imports_or_calls_model_adapter_or_adds_new_output_fields(self):
        data = fixture()
        with patch("ollama_policy.OllamaPolicy") as adapter:
            result = run_agent_simulation(data, request(data), policy=EagerPolicy())
        adapter.assert_not_called()
        self.assertNotIn("llm", result)
        self.assertNotIn("llm_calls", result["summary"])
        self.assertEqual(result["metadata"]["agent_policy"], "local_rules")
        self.assertFalse(result["metadata"]["llm_used"])
        self.assertTrue(all("decision_source" not in row and "model_call_id" not in row for row in result["agents"]["decisions"]))
        self.assertTrue(all(isinstance(row["probability"], float) and "probability_kind" not in row for row in result["graph"]["edges"]))

    def test_environment_only_allows_null_publication_probability_in_ollama_mode(self):
        source = policy_context()
        proposal = {"action": "endorse", "source_post_id": "p1", "observation_id": "o1",
                    "evidence_memory_ids": ["m-o1"], "scheduled_step": None, "reason": "模型选择，非概率估计。",
                    "_publication_probability": None}
        observations = {"o1": {"observation_id": "o1", "memory_id": "m-o1", "post_id": "p1", "target_user_id": "u2", "step": 1}}
        posts = {"p1": {"post_id": "p1", "author_id": "u1", "step": 0}}
        with self.assertRaises(ValueError):
            validate_decision(proposal, source, observations, posts)
        source["decision_mode"] = "ollama"
        validate_decision(proposal, source, observations, posts)
        for probability in [0, .8, 1, True, float("nan")]:
            with self.subTest(probability=probability), self.assertRaises(ValueError):
                validate_decision({**proposal, "_publication_probability": probability}, source, observations, posts)


if __name__ == "__main__":
    unittest.main()
