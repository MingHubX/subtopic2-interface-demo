"""Three real stage invocations over a fake transport, never a paid API."""

import copy
import json
import random
import threading
from contextlib import closing
import unittest
from unittest.mock import patch

from api_policy import APIPolicy, APIPolicyError, model_api_concurrency
from bdi_policy import BDI_PROMPT_VERSION, EMOTIONS
from contracts import ValidationError, validate_dataset, validate_simulation
from agent_model import run_agent_simulation
from test_api_policy import PARAMETERS, KEY, context, response
from test_agent_model import fixture, request, ZeroRandom


PARAMS = {**PARAMETERS, "decision_architecture": "posim_bdi", "max_calls": 80}


def json_response(value):
    return {**response(), "message": {"role": "assistant", "content": json.dumps(value, ensure_ascii=False)}}


class BDITransport:
    def __init__(self, bad_stage=None):
        self.payloads = []
        self.bad_stage = bad_stage

    def __call__(self, path, body):
        payload = json.loads(body["messages"][1]["content"])
        self.payloads.append(copy.deepcopy(payload))
        stage = payload["stage"]
        if stage == self.bad_stage:
            return json_response({"invented": "foreign evidence"})
        sources = payload["context"]["received_sources"]
        memory_id = sources[0]["memory_id"]
        if stage == "belief":
            return json_response({"event_opinions": ["先核对消息再评价旅游服务。"],
                                  "emotions": {key: 0.2 for key in EMOTIONS},
                                  "evidence_memory_ids": [memory_id]})
        if stage == "desire":
            return json_response({"desires": [{"goal": "核对旅行信息并表达看法。", "intensity": .4,
                                               "evidence_memory_ids": [memory_id]}]})
        return response(source_memory_id=memory_id, evidence_memory_ids=[memory_id])


class BDIPolicyTests(unittest.TestCase):
    def test_three_calls_are_sequential_and_receive_upstream_outputs(self):
        policy = APIPolicy(PARAMS, KEY)
        transport = BDITransport()
        source = context()
        source["memories"][0]["perceived_stance"] = -0.3
        source["profile_used"].update(identity_description="合成旅行爱好者",
                                      psychological_traits=["表达前先核查"],
                                      initial_event_opinions=["先观望"])
        source["all_agents"] = {"private": "NEVER_OTHER_PRIVATE_MEMORY"}
        with patch.object(policy, "_request_json", side_effect=transport):
            decision = policy.decide(source, random.Random(1))
        self.assertEqual([v["stage"] for v in transport.payloads], ["belief", "desire", "intention"])
        for payload in transport.payloads:
            source_seen = payload["context"]["received_sources"][0]
            self.assertEqual(source_seen["stance"], source["memories"][0]["stance"])
            self.assertEqual(source_seen["perceived_stance"], -0.3)
        self.assertIsNone(transport.payloads[0]["updated_beliefs"])
        self.assertEqual(transport.payloads[1]["updated_beliefs"]["event_opinions"], ["先核对消息再评价旅游服务。"])
        self.assertEqual(transport.payloads[2]["current_desires"]["desires"][0]["intensity"], .4)
        self.assertNotIn("NEVER_OTHER_PRIVATE_MEMORY", json.dumps(transport.payloads))
        self.assertEqual(decision["bdi"]["model_call_ids"], ["q000001", "q000002", "q000003"])
        self.assertEqual(policy.cognitive_state("u2")["identity"], "合成旅行爱好者")
        report = policy.report()
        self.assertEqual(report["prompt_version"], BDI_PROMPT_VERSION)
        self.assertIsNone(report["calls"][0]["decision"])
        self.assertIsNotNone(report["calls"][0]["stage_output"])
        self.assertEqual(report["calls"][2]["decision"]["action"], decision["action"])
        self.assertNotIn(KEY, json.dumps(report))

    def test_posim_batch_parallelizes_users_with_a_barrier_between_stages(self):
        contexts = {"u2": context(), "u3": {**context(), "user_id": "u3"}}
        belief_wave = threading.Barrier(2)
        lock = threading.Lock()
        completed_beliefs = 0
        transport = BDITransport()

        def network(path, body):
            nonlocal completed_beliefs
            payload = json.loads(body["messages"][1]["content"])
            if payload["stage"] == "belief":
                belief_wave.wait(timeout=5)
                result = transport(path, body)
                with lock:
                    completed_beliefs += 1
                return result
            with lock:
                self.assertEqual(completed_beliefs, 2)
            return transport(path, body)

        with closing(APIPolicy(PARAMS, KEY, max_concurrent_calls=2)) as policy:
            with patch.object(policy, "_request_json", side_effect=network):
                decisions = policy.decide_batch(contexts)
            calls = policy.report()["calls"]

        self.assertEqual(list(decisions), ["u2", "u3"])
        self.assertEqual([row["stage"] for row in calls],
                         ["belief", "belief", "desire", "desire", "intention", "intention"])
        self.assertTrue(all(len(value["bdi"]["model_call_ids"]) == 3
                            for value in decisions.values()))
        self.assertEqual(model_api_concurrency("weibo", PARAMS), 16)

    def test_state_persists_privately_and_time_decay_is_applied(self):
        policy = APIPolicy(PARAMS, KEY)
        transport = BDITransport()
        with patch.object(policy, "_request_json", side_effect=transport):
            policy.decide(context(), random.Random(1))
            updated = context()
            updated.update(step=2, elapsed_minutes=210)
            policy.decide(updated, random.Random(1))
            other = context()
            other["user_id"] = "u3"
            policy.decide(other, random.Random(1))
        self.assertEqual(transport.payloads[3]["previous_beliefs"]["emotions"]["anger"], .1)
        self.assertEqual(transport.payloads[6]["previous_beliefs"]["event_opinions"], [])
        state = policy.cognitive_state("u2")
        state["identity"] = "CORRUPTED"
        self.assertNotEqual(policy.cognitive_state("u2")["identity"], "CORRUPTED")

    def test_partial_invalid_stage_never_commits_state_or_runs_intention(self):
        policy = APIPolicy(PARAMS, KEY)
        transport = BDITransport()
        with patch.object(policy, "_request_json", side_effect=transport):
            policy.decide(context(), random.Random(1))
            previous = policy.cognitive_state("u2")
            transport.bad_stage = "desire"
            decision = policy.decide(context(), random.Random(1))
        self.assertTrue(decision["_decision_skipped"])
        self.assertEqual(decision["bdi_failed_stage"], "desire")
        self.assertEqual(policy.cognitive_state("u2"), previous)
        self.assertEqual([v["stage"] for v in transport.payloads[-4:]], ["belief", "desire", "desire", "desire"])

    def test_foreign_evidence_and_nonfinite_emotions_are_rejected(self):
        for bad in ({"evidence_memory_ids": ["m-foreign"]}, {"emotions": {key: True for key in EMOTIONS}},
                    {"event_opinions": ["\ud800"]}):
            policy = APIPolicy(PARAMS, KEY)
            valid = {"event_opinions": ["观望"], "emotions": {key: .2 for key in EMOTIONS},
                     "evidence_memory_ids": ["m-o1"]}
            # ensure_ascii handles a deliberately invalid escaped surrogate.
            value = {**valid, **bad}
            reply = {**response(), "message": {"content": json.dumps(value)}}
            with patch.object(policy, "_request_json", return_value=reply):
                decision = policy.decide(context(), random.Random(1))
            self.assertTrue(decision["_decision_skipped"])
            self.assertIsNone(policy.cognitive_state("u2"))

    def test_cancellation_after_belief_preserves_audit_without_state(self):
        stop = [False]
        policy = APIPolicy(PARAMS, KEY, should_cancel=lambda: stop[0])
        transport = BDITransport()
        def call(path, body):
            value = transport(path, body)
            stop[0] = True
            return value
        with patch.object(policy, "_request_json", side_effect=call), self.assertRaises(APIPolicyError) as caught:
            policy.decide(context(), random.Random(1))
        self.assertEqual(caught.exception.code, "api_cancelled")
        self.assertEqual(len(policy.report()["calls"]), 1)
        self.assertIsNone(policy.cognitive_state("u2"))

    def test_insufficient_budget_blocks_stages_after_prior_publications(self):
        policy = APIPolicy({**PARAMS, "max_calls": 2}, KEY)
        source = context()
        source["post_count"] = 6
        with patch.object(policy, "_request_json") as network, self.assertRaises(APIPolicyError) as caught:
            policy.decide(source, random.Random(1))
        network.assert_not_called()
        self.assertEqual(caught.exception.code, "api_call_budget_exceeded")

    def test_profiles_and_architecture_are_validated_at_input_boundary(self):
        data = fixture()
        for changes in ({"identity_description": "x" * 601}, {"psychological_traits": [True]},
                        {"initial_event_opinions": [""]}, {"initial_emotions": {"anger": 2}},
                        {"initial_emotions": {"not_an_emotion": .5}}):
            bad = copy.deepcopy(data)
            bad["users"][0]["profile"].update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                validate_dataset(bad)
        data = validate_dataset(data)
        value = request(data)
        value.update(engine="ollama_agent_demo", llm_parameters=PARAMS)
        self.assertEqual(validate_simulation(value, data)["llm_parameters"]["decision_architecture"], "posim_bdi")
        value["llm_parameters"] = {**PARAMS, "decision_architecture": "invented"}
        with self.assertRaises(ValidationError):
            validate_simulation(value, data)

    def test_full_environment_preserves_bdi_state_decisions_and_source_edges(self):
        data = fixture(values=(.8, .8, .8))
        data["users"][1]["profile"]["identity_description"] = "只属于u2的合成身份"
        data["users"][1]["profile"]["opinion_parameters"] = {"endorse_probability": 0.4}
        value = request(data, steps=3)
        value.update(engine="ollama_agent_demo", llm_parameters=PARAMS)
        policy = APIPolicy(PARAMS, KEY)
        transport = BDITransport()
        with patch("agent_model.random.Random", return_value=ZeroRandom()), patch.object(policy, "_request_json", side_effect=transport):
            result = run_agent_simulation(data, value, policy=policy)
        self.assertEqual(result["metadata"]["cognitive_architecture"], "posim_bdi")
        self.assertEqual(result["metadata"]["llm_prompt_version"], BDI_PROMPT_VERSION)
        u2 = next(u for u in result["agents"]["items"] if u["user_id"] == "u2")
        self.assertEqual(u2["bdi_state"]["identity"], "只属于u2的合成身份")
        preferences = {payload["context"]["user_id"]: payload["context"]["behavior_preferences"]
                       for payload in transport.payloads}
        self.assertEqual(preferences["u2"]["endorse_probability"], 0.4)
        self.assertEqual(preferences["u2"]["criticize_probability"], 1)
        self.assertEqual(preferences["u3"]["endorse_probability"], 1)
        decisions = [d for d in result["agents"]["decisions"] if d.get("bdi")]
        self.assertTrue(decisions)
        self.assertTrue(all(len(d["bdi"]["model_call_ids"]) == 3 for d in decisions))
        self.assertTrue(result["propagation"]["edges"])
        self.assertNotIn(KEY, json.dumps(result, ensure_ascii=False))

    def test_same_step_exposures_share_one_posim_three_stage_cycle(self):
        data = fixture(values=(.8, .8, .8, .8), edges=[(1, 3)])
        value = request(data, steps=1)
        value.update(engine="ollama_agent_demo", llm_parameters=PARAMS,
                     publisher_ids=["u1", "u2"])
        value["time_parameters"] = {"step_minutes": 30, "half_life_minutes": 180,
                                    "duration_minutes": 30}
        value["recommendation_parameters"] = {
            "mode": "xiaohongshu_like_v1", "feed_size": 2,
            "max_impressions_per_step": 20,
            "daily_sessions_at_full_activity": 24,
            "exploration_rate": 0.15, "open_probability": 1,
        }
        policy = APIPolicy(PARAMS, KEY)
        transport = BDITransport()
        with patch("agent_model.random.Random", return_value=ZeroRandom()), \
                patch.object(policy, "_request_json", side_effect=transport):
            result = run_agent_simulation(data, value, policy=policy)

        contacts = [row for row in result["propagation"]["observations"]
                    if row["target_user_id"] == "u3"]
        self.assertEqual(len(contacts), 2)
        calls = [row for row in result["llm"]["calls"] if row["user_id"] == "u3"]
        self.assertEqual([row["stage"] for row in calls], ["belief", "desire", "intention"])
        decision, = [row for row in result["agents"]["decisions"] if row["user_id"] == "u3"]
        self.assertEqual(set(decision["trigger_observation_ids"]),
                         {row["observation_id"] for row in contacts})
        self.assertIn(decision["observation_id"], decision["trigger_observation_ids"])
        self.assertEqual(result["metadata"]["api_decision_trigger_mode"],
                         "per_active_user_step_exposure_batch")
        self.assertEqual(result["summary"]["api_exposures_processed"],
                         len(result["propagation"]["observations"]))
        self.assertEqual(result["summary"]["llm_calls"],
                         result["summary"]["api_decision_cycles"] * 3)

        u3_payloads = [payload for payload in transport.payloads
                       if payload["context"]["user_id"] == "u3"]
        self.assertEqual(len(u3_payloads), 3)
        self.assertTrue(all(len(payload["context"]["trigger_memory_ids"]) == 2
                            for payload in u3_payloads))


if __name__ == "__main__":
    unittest.main()
