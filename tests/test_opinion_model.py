"""Hand-calculated opinion and publication cases, independent of the web UI."""

import copy
import json
import math
from pathlib import Path
import unittest

from contracts import OPINION_ENGINE, ValidationError, validate_dataset
from model import run_simulation
from opinion_scale import PERSONAL_SCALE

ROOT = Path(__file__).resolve().parents[1]


def fixture(values=(0.0, 0.2, -1.0), stance=0.6):
    return {
        "schema_version": "1.0", "dataset_id": "opinion-fixture", "data_version": "v1",
        "provenance": {"kind": "synthetic", "description": "人工合成的态度机制测试，不对应真实用户"},
        "platform": {"platform_id": "demo", "name": "测试平台"},
        "event": {"event_id": "news", "title": "虚构政策", "fact_anchor": "仅为测试"},
        "contents": [{"content_id": "c1", "modality": "text", "title": "支持政策", "text": "测试内容", "stance": stance}],
        "cohorts": [{"cohort_id": "g1", "name": "测试圈层"}],
        "users": [{"user_id": f"u{i+1}", "display_name": f"用户{i+1}", "cohort_id": "g1", "role": "audience", "opinion": value}
                  for i, value in enumerate(values)],
        "relations": [{"source_user_id": f"u{i+1}", "target_user_id": f"u{i+2}", "activation_probability": 1}
                      for i in range(len(values) - 1)],
    }


def request(data, **parameters):
    return {
        "dataset_id": data["dataset_id"], "content_id": "c1", "publisher_ids": ["u1"],
        "engine": OPINION_ENGINE, "steps": 5, "random_seed": 7,
        "opinion_parameters": {"confidence_threshold": 0.5, "convergence_rate": 0.25,
                               "endorse_probability": 0.6, "criticize_probability": 0.2, **parameters},
    }


def user(result, uid):
    return next(item for item in result["opinions"]["items"] if item["user_id"] == uid)


def node(result, uid):
    return next(item for item in result["graph"]["nodes"] if item["id"] == uid)


class OpinionModelTests(unittest.TestCase):
    def test_profile_parameters_apply_to_each_receiver_and_missing_fields_use_defaults(self):
        data = fixture((0, 0.2, 0.2, -1, 0.2), stance=0.6)
        for relation in data["relations"]:
            relation["source_user_id"] = "u1"
        first = {"confidence_threshold": 0.5, "convergence_rate": 0.5, "endorse_probability": 1}
        data["users"][1]["profile"] = {"opinion_parameters": first}
        data["users"][2]["profile"] = {"opinion_parameters": {"confidence_threshold": 0.3}}
        data["users"][3]["profile"] = {"opinion_parameters": {"criticize_probability": 1}}
        result = run_simulation(data, request(data, endorse_probability=0, criticize_probability=0))

        self.assertAlmostEqual(user(result, "u2")["final_opinion"], 0.4)
        self.assertEqual(user(result, "u3")["final_opinion"], 0.2)
        self.assertAlmostEqual(user(result, "u5")["final_opinion"], 0.3)
        self.assertEqual(node(result, "u2")["propagation_action"], "endorse")
        self.assertEqual(node(result, "u4")["propagation_action"], "criticize")
        self.assertFalse(node(result, "u5")["activated"])
        self.assertEqual(user(result, "u2")["opinion_parameter_overrides"], first)
        self.assertNotIn("opinion_parameter_overrides", user(result, "u5"))
        self.assertEqual(result["opinions"]["parameters"]["endorse_probability"], 0)
        self.assertTrue(result["metadata"]["profile_effect_modeled"])

    def test_profile_parameters_are_validated_without_filling_missing_values(self):
        data = fixture()
        for invalid in (None, [], {"unknown": 0}, {"convergence_rate": True},
                        {"confidence_threshold": 2.1}, {"criticize_probability": -0.1}):
            with self.subTest(invalid=invalid):
                data["users"][0]["profile"] = {"opinion_parameters": invalid}
                with self.assertRaisesRegex(ValidationError, r"profile\.opinion_parameters"):
                    validate_dataset(data)
        data["users"][0]["profile"] = {"opinion_parameters": {"criticize_probability": 0}}
        self.assertEqual(validate_dataset(data)["users"][0]["profile"]["opinion_parameters"],
                         {"criticize_probability": 0})

    def test_personal_scale_changes_bounded_confidence_on_the_same_message(self):
        data = fixture((0.0, 0.2, 0.2), stance=0.2)
        data["relations"][1]["source_user_id"] = "u1"
        for person, neutral in zip(data["users"], (0.0, -0.2, 0.5)):
            person["profile"] = {"opinion_neutral_point": neutral}
        body = request(data, confidence_threshold=0.25, endorse_probability=0, criticize_probability=0)
        result = run_simulation(data, {**body, "stance_perception": PERSONAL_SCALE})
        self.assertAlmostEqual(user(result, "u2")["final_opinion"], 7 / 30)
        self.assertEqual(user(result, "u3")["final_opinion"], 0.2)
        self.assertEqual([row["accepted_message_count"] for row in result["opinions"]["events"]], [1, 0])
        legacy = run_simulation(data, body)
        self.assertEqual(user(legacy, "u2")["final_opinion"], 0.2)
        self.assertNotIn("stance_perception", legacy["opinions"])

    def test_personal_neutral_point_must_leave_room_on_both_sides(self):
        for invalid in (-1, 1, True, None):
            with self.subTest(invalid=invalid):
                data = fixture()
                data["users"][0]["profile"] = {"opinion_neutral_point": invalid}
                with self.assertRaisesRegex(ValidationError, r"profile\.opinion_neutral_point"):
                    validate_dataset(data)

    def test_reading_changes_opinion_without_publication_and_then_stops(self):
        data = fixture()
        result = run_simulation(data, request(data, endorse_probability=0, criticize_probability=0))
        # One contact: 0.2 + 0.25 * (0.6 - 0.2) = 0.3, even without a repost.
        self.assertAlmostEqual(user(result, "u2")["final_opinion"], 0.3)
        self.assertFalse(node(result, "u2")["activated"])
        self.assertEqual(result["summary"]["opinion_changed_users"], 1)
        self.assertEqual(result["summary"]["simulated_contacts"], 1)
        self.assertEqual(result["summary"]["total_activated_users"], 1)
        self.assertEqual(result["summary"]["extinct_step"], 1)
        self.assertEqual([point["contact_count"] for point in result["opinions"]["timeseries"]], [0, 1, 0, 0, 0, 0])
        self.assertAlmostEqual(result["opinions"]["timeseries"][-1]["mean_opinion"], (0 + 0.3 - 1) / 3)

    def test_confidence_boundary_is_inclusive_and_outside_messages_are_ignored(self):
        data = fixture((0.0, 0.0), stance=0.5)
        for epsilon, expected, accepted in [(0.5, 0.5, 1), (0.49, 0.0, 0)]:
            with self.subTest(epsilon=epsilon):
                result = run_simulation(data, request(data, confidence_threshold=epsilon, convergence_rate=1,
                                                      endorse_probability=0, criticize_probability=0))
                self.assertEqual(user(result, "u2")["final_opinion"], expected)
                event = result["opinions"]["events"][0]
                self.assertEqual(event["accepted_message_count"], accepted)
                self.assertEqual(event["accepted_mean_stance"], 0.5 if accepted else None)

    def test_decimal_confidence_boundary_tolerates_roundoff_but_not_a_real_gap(self):
        data = fixture((0.0, 0.2), stance=0.8)
        # Binary floating point gives abs(.8 - .2) == .6000000000000001.
        for epsilon, accepted, expected in [(0.6, 1, 0.35), (0.6 - 1e-8, 0, 0.2)]:
            with self.subTest(epsilon=epsilon):
                result = run_simulation(data, request(data, confidence_threshold=epsilon,
                                                      endorse_probability=0, criticize_probability=0))
                self.assertEqual(result["opinions"]["events"][0]["accepted_message_count"], accepted)
                self.assertAlmostEqual(user(result, "u2")["final_opinion"], expected, delta=1e-14)

    def test_zero_and_full_convergence_have_their_expected_effect(self):
        data = fixture((0.0, 0.2), stance=0.6)
        for mu, expected, updates in [(0, 0.2, 0), (1, 0.6, 1)]:
            with self.subTest(mu=mu):
                result = run_simulation(data, request(data, confidence_threshold=2, convergence_rate=mu,
                                                      endorse_probability=0, criticize_probability=0))
                self.assertAlmostEqual(user(result, "u2")["final_opinion"], expected)
                self.assertEqual(user(result, "u2")["update_count"], updates)

    def test_equal_opinions_are_accepted_at_zero_threshold_but_do_not_count_as_change(self):
        data = fixture((0.0, 0.5), stance=0.5)
        result = run_simulation(data, request(data, confidence_threshold=0, convergence_rate=1,
                                              endorse_probability=0, criticize_probability=0))
        self.assertEqual(result["opinions"]["events"][0]["accepted_message_count"], 1)
        self.assertEqual(user(result, "u2")["update_count"], 0)
        self.assertEqual(result["summary"]["opinion_changed_users"], 0)

    def test_criticism_can_spread_without_accepting_the_incoming_opinion(self):
        data = fixture((1.0, -1.0, -1.0), stance=1.0)
        result = run_simulation(data, request(data, confidence_threshold=0,
                                              endorse_probability=1, criticize_probability=1))
        self.assertEqual(result["summary"]["total_activated_users"], 3)
        self.assertEqual(node(result, "u2")["propagation_action"], "criticize")
        self.assertEqual(node(result, "u2")["message_stance"], -1)
        self.assertEqual(node(result, "u3")["propagation_action"], "endorse")
        self.assertEqual(node(result, "u3")["message_stance"], -1)
        self.assertEqual(result["summary"]["criticize_transmissions"], 1)
        self.assertEqual(result["summary"]["endorse_transmissions"], 1)
        self.assertEqual(user(result, "u2")["final_opinion"], -1)
        self.assertEqual(result["summary"]["opinion_changed_users"], 0)
        self.assertEqual(result["graph"]["edges"][1]["message_stance"], -1)

    def test_multiple_incoming_messages_are_averaged_using_round_start_opinion(self):
        data = fixture((1.0, -1.0, 1.0, 0.2), stance=1.0)
        data["relations"] = [
            {"source_user_id": source, "target_user_id": target, "activation_probability": 1}
            for source, target in [("u1", "u2"), ("u1", "u3"), ("u2", "u4"), ("u3", "u4")]
        ]
        result = run_simulation(data, request(data, confidence_threshold=2, convergence_rate=0.5,
                                              endorse_probability=1, criticize_probability=1))
        # u2 creates a -1 post before moving from -1 to 0 in round 1.
        self.assertEqual(node(result, "u2")["message_stance"], -1)
        self.assertEqual(user(result, "u2")["final_opinion"], 0)
        # Round 2 sees frozen messages -1 and +1, mean 0; 0.2 + .5*(0-.2) = .1.
        self.assertAlmostEqual(user(result, "u4")["final_opinion"], 0.1)
        event = next(item for item in result["opinions"]["events"] if item["target"] == "u4")
        self.assertEqual(event["contact_count"], 2)
        self.assertEqual(event["accepted_message_count"], 2)
        self.assertEqual(event["accepted_mean_stance"], 0)
        self.assertEqual(user(result, "u4")["update_count"], 1)
        self.assertEqual(len([edge for edge in result["graph"]["edges"] if edge["target"] == "u4"]), 1)

    def test_already_active_user_can_change_opinion_twice_without_republication(self):
        data = fixture((-0.5, 1.0, 1.0), stance=1.0)
        data["relations"] += [
            {"source_user_id": "u2", "target_user_id": "u1", "activation_probability": 1},
            {"source_user_id": "u3", "target_user_id": "u1", "activation_probability": 1},
        ]
        result = run_simulation(data, request(data, confidence_threshold=2, convergence_rate=0.5,
                                              endorse_probability=1, criticize_probability=1))
        # Seed u1 receives +1 in rounds 2 and 3: -.5 -> .25 -> .625.
        self.assertEqual(user(result, "u1")["final_opinion"], 0.625)
        self.assertEqual(user(result, "u1")["contact_count"], 2)
        self.assertEqual(user(result, "u1")["update_count"], 2)
        self.assertEqual(node(result, "u1")["activated_at_step"], 0)
        self.assertIsNone(node(result, "u1")["parent_user_id"])
        self.assertEqual(len(result["graph"]["edges"]), 2)
        self.assertEqual(result["summary"]["simulated_contacts"], 4)

    def test_stance_alignment_affects_publication_probability(self):
        same = fixture((1.0, 1.0), stance=1.0)
        opposite = fixture((1.0, -1.0), stance=1.0)
        params = {"endorse_probability": 1, "criticize_probability": 0, "convergence_rate": 0}
        accepted = run_simulation(same, request(same, **params))
        refused = run_simulation(opposite, request(opposite, **params))
        self.assertEqual(accepted["summary"]["total_activated_users"], 2)
        self.assertEqual(refused["summary"]["total_activated_users"], 1)

    def test_zero_contact_probability_and_empty_graph_never_change_attitudes(self):
        for remove_edges in [False, True]:
            with self.subTest(remove_edges=remove_edges):
                data = fixture()
                if remove_edges:
                    data["relations"] = []
                else:
                    for edge in data["relations"]:
                        edge["activation_probability"] = 0
                result = run_simulation(data, request(data))
                self.assertEqual(result["summary"]["simulated_contacts"], 0)
                self.assertEqual(result["opinions"]["events"], [])
                self.assertEqual(result["summary"]["opinion_changed_users"], 0)
                self.assertEqual(result["summary"]["extinct_step"], 1)

    def test_seed_reproducibility_input_immutability_and_array_order(self):
        data = fixture((1.0, -0.6, 0.3, 0.7), stance=0.8)
        data["relations"].append({"source_user_id": "u1", "target_user_id": "u3", "activation_probability": 0.7})
        req = request(data, confidence_threshold=2)
        original_data, original_req = copy.deepcopy(data), copy.deepcopy(req)
        result = run_simulation(data, req)
        self.assertEqual(result, run_simulation(data, req))
        self.assertEqual(data, original_data)
        self.assertEqual(req, original_req)
        reordered = copy.deepcopy(data)
        for key in ("users", "relations", "cohorts", "contents"):
            reordered[key].reverse()
        other = run_simulation(reordered, req)
        for section in ("summary", "timeseries", "graph", "cohorts", "opinions"):
            self.assertEqual(result[section], other[section], section)
        self.assertEqual(len(result["opinions"]["timeseries"]), req["steps"] + 1)
        json.dumps(result, allow_nan=False)

    def test_extreme_values_remain_in_range_and_aggregate_counts_reconcile(self):
        data = fixture((-1.0, 1.0, -1.0, 1.0), stance=1.0)
        result = run_simulation(data, request(data, confidence_threshold=2, convergence_rate=1,
                                              endorse_probability=1, criticize_probability=1))
        for item in result["opinions"]["items"]:
            self.assertTrue(-1 <= item["final_opinion"] <= 1)
            self.assertTrue(math.isfinite(item["final_opinion"]))
        self.assertEqual(sum(item["contact_count"] for item in result["opinions"]["items"]), result["summary"]["simulated_contacts"])
        self.assertEqual(sum(item["contact_count"] for item in result["opinions"]["events"]), result["summary"]["simulated_contacts"])
        self.assertEqual(result["summary"]["endorse_transmissions"] + result["summary"]["criticize_transmissions"], result["summary"]["newly_activated_users"])
        self.assertAlmostEqual(result["summary"]["final_mean_opinion"],
                               sum(item["final_opinion"] for item in result["opinions"]["items"]) / len(data["users"]))
        for edge in result["graph"]["edges"]:
            self.assertAlmostEqual(edge["probability"], edge["contact_probability"] * edge["action_probability"])

    def test_progress_callbacks_cover_all_rounds(self):
        data = fixture()
        req = request(data)
        progress = []
        run_simulation(data, req, lambda step, total: progress.append((step, total)))
        self.assertEqual(progress, [(step, 5) for step in range(6)])

    def test_legacy_ic_ignores_opinion_fields_and_keeps_its_saved_result(self):
        data = json.loads((ROOT / "data/sample_dataset.json").read_text())
        req = json.loads((ROOT / "data/sample_simulation.json").read_text())
        first = run_simulation(data, req)
        with_opinions = copy.deepcopy(data)
        for person in with_opinions["users"]:
            person["opinion"] = -1
        with_opinions["contents"][0]["stance"] = 1
        second = run_simulation(with_opinions, req)
        for section in ("summary", "timeseries", "graph", "cohorts"):
            self.assertEqual(first[section], second[section])
        self.assertNotIn("opinions", first)
        self.assertEqual(first["metadata"]["engine_version"], "ic-demo-1.0")
        self.assertEqual(first["summary"]["total_activated_users"], 19)


if __name__ == "__main__":
    unittest.main()
