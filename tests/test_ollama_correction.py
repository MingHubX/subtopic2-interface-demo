"""Replay output failures and verify corrections without a model or HTTP service."""

import copy
import json
import random
import threading
import unittest
from unittest.mock import patch

from ollama_policy import MODEL, OllamaPolicy, OllamaPolicyError
from test_ollama_policy import FakeHTTP, PARAMETERS, context, response


def two_source_context():
    value = context()
    value.update(user_id="u043", role="opinion_leader", step=2)
    first = value["memories"][0]
    first.update(memory_id="m-o0000072", post_id="p000012", observation_id="o0000072")
    second = {**first, "memory_id": "m-o0000041", "post_id": "p000007", "observation_id": "o0000041"}
    value["memories"] = [first, second]
    value["observed_posts"] = [{**value["observed_posts"][0], "post_id": item["post_id"]} for item in value["memories"]]
    return value


def failed_run_response():
    # The exact invalid decision from both failed runs, stripped of runtime data.
    return response(source_memory_id="m-o0000072", evidence_memory_ids=["m-o0000041"],
                    reason="作为意见领袖，我认同并支持这些正面观点。")


class OllamaCorrectionTests(unittest.TestCase):
    def run_mock(self, replies, source=None, parameters=None):
        progress = []
        policy = OllamaPolicy(parameters or PARAMETERS, progress_callback=progress.append)
        transport = FakeHTTP(replies)
        with patch.object(policy, "_request_json", side_effect=transport):
            decision = policy.decide(source or context(), random.Random(1))
        return decision, policy.report(), progress, transport

    def test_replay_both_failed_runs_repairs_only_missing_known_source(self):
        raw = failed_run_response()
        original = copy.deepcopy(raw)
        decision, report, progress, transport = self.run_mock([raw], two_source_context())
        self.assertEqual(decision["action"], "endorse")
        self.assertEqual(decision["source_post_id"], "p000012")
        self.assertEqual(decision["reason"], json.loads(raw["message"]["content"])["reason"])
        self.assertEqual(decision["evidence_memory_ids"], ["m-o0000041", "m-o0000072"])
        self.assertTrue(decision["validation_repaired"])
        self.assertEqual(decision["decision_source"], "ollama")
        self.assertIsNone(decision["_publication_probability"])
        call = report["calls"][0]
        self.assertEqual(raw, original)
        self.assertEqual(call["response"], original)
        self.assertEqual(call["validation_issues"][0]["code"], "source_missing_in_evidence")
        self.assertEqual(call["repairs"][0]["added_memory_id"], "m-o0000072")
        self.assertEqual(call["repairs"][0]["before"], ["m-o0000041"])
        self.assertIsNone(call["error"])
        self.assertFalse(call["skipped"])
        self.assertEqual(report["summary"]["corrected_decisions"], 1)
        self.assertEqual(report["summary"]["retried_calls"], 0)
        self.assertEqual(report["summary"]["skipped_decisions"], 0)
        self.assertEqual(report["summary"]["invalid_calls"], 0)
        self.assertEqual(progress[-1]["corrected_decisions"], 1)
        self.assertEqual(len([row for row in transport.requests if row[0] == "/api/chat"]), 1)

    def test_legal_decision_needs_no_correction_and_keeps_shape(self):
        decision, report, _, _ = self.run_mock([response()])
        self.assertNotIn("validation_repaired", decision)
        self.assertNotIn("_decision_skipped", decision)
        self.assertEqual(report["calls"][0]["validation_issues"], [])
        self.assertEqual(report["calls"][0]["repairs"], [])
        self.assertEqual(report["calls"][0]["attempt"], 1)

    def test_unknown_or_future_sources_and_foreign_evidence_are_never_repaired(self):
        cases = [response(source_memory_id="m-unseen"), response(source_memory_id="m-future"),
                 response(evidence_memory_ids=["m-other-agent"])]
        for bad in cases:
            with self.subTest(output=bad):
                decision, report, _, _ = self.run_mock([bad] * 3)
                self.assertTrue(decision["_decision_skipped"])
                self.assertTrue(all(not row["repairs"] for row in report["calls"]))
                self.assertTrue(all(row["decision"] is None for row in report["calls"]))
                self.assertEqual(report["summary"]["corrected_decisions"], 0)

    def test_future_observation_or_post_is_excluded_even_if_present_in_context(self):
        for future_kind in ("observation", "post"):
            source = two_source_context()
            if future_kind == "observation":
                source["memories"][0]["step"] = 3
            else:
                source["observed_posts"][0]["step"] = 2
            with self.subTest(future_kind=future_kind):
                decision, report, _, _ = self.run_mock([failed_run_response()] * 3, source)
                self.assertTrue(decision["_decision_skipped"])
                self.assertEqual(decision["source_post_id"], "p000007")
                self.assertEqual(decision["evidence_memory_ids"], ["m-o0000041"])
                self.assertTrue(all(not row["repairs"] for row in report["calls"]))
                schema = report["calls"][0]["request"]["format"]
                self.assertNotIn("m-o0000072", schema["properties"]["source_memory_id"]["enum"])
                payload = json.loads(report["calls"][0]["request"]["messages"][1]["content"])
                self.assertEqual([item["memory_id"] for item in payload["context"]["received_sources"]], ["m-o0000041"])

    def test_mechanical_repair_preserves_cooldown_and_model_publication_intent(self):
        source = two_source_context()
        source["next_allowed_step"] = 4
        decision, report, _, _ = self.run_mock([failed_run_response()], source)
        self.assertTrue(decision["validation_repaired"])
        self.assertEqual(decision["action"], "read")
        self.assertEqual(decision["_planned_action"], "endorse")
        self.assertEqual(decision["scheduled_step"], 4)
        self.assertEqual(report["summary"]["corrected_decisions"], 1)
        self.assertEqual(report["summary"]["call_count"], 1)

    def test_missing_source_is_not_repaired_when_any_other_field_is_invalid(self):
        bad_outputs = []
        for change in ({"reason": ""}, {"action": "invent"}, {"probability": .8},
                       {"evidence_memory_ids": ["m-o0000041", "m-o0000041"]}):
            output = json.loads(failed_run_response()["message"]["content"])
            output.update(change)
            value = failed_run_response()
            value["message"]["content"] = json.dumps(output, ensure_ascii=False)
            bad_outputs.append(value)
        for bad in bad_outputs:
            with self.subTest(output=bad):
                decision, report, _, _ = self.run_mock([bad] * 3, two_source_context())
                self.assertTrue(decision["_decision_skipped"])
                self.assertTrue(all(row["repairs"] == [] for row in report["calls"]))

    def test_retry_contains_precise_error_previous_output_and_only_own_context(self):
        source = context()
        source["all_agents"] = {"other": "PRIVATE_OTHER_AGENT"}
        bad = response(source_memory_id="m-never-seen")
        decision, report, progress, _ = self.run_mock([bad, response("comment")], source)
        self.assertEqual(decision["action"], "comment")
        request = report["calls"][1]["request"]
        body = json.loads(request["messages"][1]["content"])
        feedback = body["correction_feedback"]
        issue = next(item for item in feedback["issues"] if item["field"] == "source_memory_id")
        self.assertEqual(issue["code"], "source_not_available")
        self.assertEqual(issue["allowed"], ["m-o1"])
        self.assertEqual(feedback["previous_response"], bad["message"]["content"])
        self.assertNotIn("PRIVATE_OTHER_AGENT", json.dumps(request, ensure_ascii=False))
        self.assertEqual(report["summary"]["retried_calls"], 1)
        self.assertEqual(report["summary"]["invalid_calls"], 1)
        self.assertIn("correcting", [row["status"] for row in progress])

    def test_third_invalid_attempt_is_marked_skipped_and_next_agent_can_continue(self):
        bad = response(source_memory_id="m-never-seen")
        progress = []
        policy = OllamaPolicy(PARAMETERS, progress_callback=progress.append)
        transport = FakeHTTP([bad] * 3 + [response("ignore")])
        with patch.object(policy, "_request_json", side_effect=transport):
            skipped = policy.decide(context(), random.Random(1))
            next_decision = policy.decide(context(), random.Random(2))
        self.assertTrue(skipped["_decision_skipped"])
        self.assertEqual(skipped["decision_source"], "validation_skip")
        self.assertEqual(skipped["model_call_id"], "q000003")
        self.assertEqual(skipped["evidence_memory_ids"], ["m-o1"])
        self.assertIsNone(skipped["scheduled_step"])
        self.assertEqual(skipped["validation_error"]["code"], "ollama_decision_invalid")
        self.assertTrue(skipped["validation_error"]["issues"])
        self.assertEqual(next_decision["action"], "ignore")
        report = policy.report()
        self.assertEqual([row["attempt"] for row in report["calls"]], [1, 2, 3, 1])
        self.assertEqual(report["summary"]["skipped_decisions"], 1)
        self.assertEqual(report["summary"]["retried_calls"], 2)
        self.assertEqual(report["summary"]["invalid_calls"], 3)
        self.assertEqual([row["skipped"] for row in report["calls"]], [False, False, True, False])
        self.assertTrue(all(row["decision"] is None for row in report["calls"][:3]))
        self.assertIn("skipped", [row["status"] for row in progress])

    def test_truncated_and_malformed_output_can_recover_on_third_attempt(self):
        truncated = response()
        truncated["done_reason"] = "length"
        malformed = response()
        malformed["message"]["content"] = '{"action":'
        decision, report, _, _ = self.run_mock([truncated, malformed, response("read")])
        self.assertEqual(decision["action"], "read")
        self.assertEqual(report["summary"]["call_count"], 3)
        self.assertEqual(report["summary"]["invalid_calls"], 2)
        self.assertEqual(report["summary"]["skipped_decisions"], 0)

    def test_budget_counts_retry_attempts_without_calling_or_skipping_after_limit(self):
        policy = OllamaPolicy({**PARAMETERS, "max_calls": 2})
        bad = response(source_memory_id="m-never-seen")
        transport = FakeHTTP([bad] * 3)
        with patch.object(policy, "_request_json", side_effect=transport), self.assertRaises(OllamaPolicyError) as caught:
            policy.decide(context(), random.Random(1))
        self.assertEqual(caught.exception.code, "ollama_call_budget_exceeded")
        self.assertEqual(policy.report()["summary"]["call_count"], 2)
        self.assertEqual(policy.report()["summary"]["skipped_decisions"], 0)

    def test_cancellation_after_any_invalid_attempt_prevents_retry_and_skip(self):
        for stop_at in (1, 2, 3):
            stopped = threading.Event()
            policy = OllamaPolicy(PARAMETERS, should_cancel=stopped.is_set)
            transport = FakeHTTP([response(source_memory_id="m-never-seen")] * 3)
            chats = []
            def network(path, body=None):
                value = transport(path, body)
                if path == "/api/chat":
                    chats.append(body)
                    if len(chats) == stop_at:
                        stopped.set()
                return value
            with self.subTest(stop_at=stop_at), patch.object(policy, "_request_json", side_effect=network), self.assertRaises(OllamaPolicyError) as caught:
                policy.decide(context(), random.Random(1))
            self.assertEqual(caught.exception.code, "ollama_cancelled")
            self.assertEqual(len(chats), stop_at)
            self.assertEqual(policy.report()["summary"]["skipped_decisions"], 0)

    def test_cancel_while_waiting_for_retry_lock_does_not_add_a_call(self):
        stopped = threading.Event()
        policy = OllamaPolicy(PARAMETERS, should_cancel=stopped.is_set)
        entries = []
        class Lock:
            def __enter__(self):
                entries.append(True)
                if len(entries) == 2:
                    stopped.set()
            def __exit__(self, *args):
                return False
        transport = FakeHTTP([response(source_memory_id="m-never-seen"), response()])
        with patch("ollama_policy._INFERENCE_LOCK", Lock()), patch.object(policy, "_request_json", side_effect=transport), self.assertRaises(OllamaPolicyError) as caught:
            policy.decide(context(), random.Random(1))
        self.assertEqual(caught.exception.code, "ollama_cancelled")
        self.assertEqual(policy.report()["summary"]["call_count"], 1)
        self.assertEqual(policy.report()["summary"]["retried_calls"], 0)

    def test_infrastructure_failure_remains_an_error_not_a_skip(self):
        for code in ("ollama_timeout", "ollama_connection_lost", "ollama_unavailable", "ollama_model_missing"):
            policy = OllamaPolicy(PARAMETERS)
            transport = FakeHTTP([OllamaPolicyError(code, "模拟基础服务故障")])
            with self.subTest(code=code), patch.object(policy, "_request_json", side_effect=transport), self.assertRaises(OllamaPolicyError) as caught:
                policy.decide(context(), random.Random(1))
            self.assertEqual(caught.exception.code, code)
            self.assertEqual(policy.report()["summary"]["call_count"], 1)
            self.assertEqual(policy.report()["summary"]["skipped_decisions"], 0)

    def test_feedback_bounds_previous_output_and_sanitizes_invalid_unicode(self):
        bad = response(reason="\ud800" + "字" * 6000)
        _, report, _, _ = self.run_mock([bad, response()])
        feedback = json.loads(report["calls"][1]["request"]["messages"][1]["content"])["correction_feedback"]
        self.assertLessEqual(len(feedback["previous_response"]), 2048)
        feedback["previous_response"].encode("utf-8")


if __name__ == "__main__":
    unittest.main()
