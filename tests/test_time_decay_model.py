"""Hand-calculated time decay, contact, and backward-compatibility cases."""

import copy
import hashlib
import json
import math
import unittest
from unittest.mock import patch

from contracts import OPINION_ENGINE, validate_dataset, validate_simulation
from opinion_model import run_opinion_simulation


def fixture(values=(0.0, 0.2, -1.0), stance=0.6):
    return {
        "schema_version": "1.0", "dataset_id": "time-fixture", "data_version": "v1",
        "provenance": {"kind": "synthetic", "description": "人工合成的时间衰减测试，不对应真实用户"},
        "platform": {"platform_id": "demo", "name": "测试平台"},
        "event": {"event_id": "news", "title": "虚构议题", "fact_anchor": "仅为测试"},
        "contents": [{"content_id": "c1", "modality": "text", "title": "测试内容", "text": "测试", "stance": stance}],
        "cohorts": [{"cohort_id": "g1", "name": "测试圈层"}],
        "users": [{"user_id": f"u{i+1}", "display_name": f"用户{i+1}", "cohort_id": "g1",
                   "role": "audience", "opinion": value} for i, value in enumerate(values)],
        "relations": [{"source_user_id": f"u{i+1}", "target_user_id": f"u{i+2}", "activation_probability": 1}
                      for i in range(len(values) - 1)],
    }


def inputs(data, *, step_minutes=30.0, half_life_minutes=180.0, with_time=True,
           steps=5, random_seed=7, **parameters):
    """Normalize the old contract, then exercise the model's time boundary.

    Request validation and HTTP persistence are covered by separate tests.
    """
    data = validate_dataset(data)
    req = validate_simulation({
        "dataset_id": data["dataset_id"], "content_id": "c1", "publisher_ids": ["u1"],
        "engine": OPINION_ENGINE, "steps": steps, "random_seed": random_seed,
        "opinion_parameters": {"confidence_threshold": 0.5, "convergence_rate": 0.25,
                               "endorse_probability": 0.6, "criticize_probability": 0.2, **parameters},
    }, data)
    if with_time:
        req["time_parameters"] = {"step_minutes": step_minutes, "half_life_minutes": half_life_minutes}
    return data, req


def simulate(data, **options):
    return run_opinion_simulation(*inputs(data, **options))


def user(result, uid):
    return next(item for item in result["opinions"]["items"] if item["user_id"] == uid)


def node(result, uid):
    return next(item for item in result["graph"]["nodes"] if item["id"] == uid)


class TimeDecayModelTests(unittest.TestCase):
    def test_half_lives_and_elapsed_minutes_continue_after_extinction(self):
        data = fixture((0.8, -0.4, 0.1))
        data["relations"] = []
        result = simulate(data, steps=4, step_minutes=45, half_life_minutes=90)
        expected_times = [0, 45, 90, 135, 180]
        expected_factors = [1, math.sqrt(0.5), 0.5, math.sqrt(0.125), 0.25]
        for series in (result["timeseries"]["items"], result["opinions"]["timeseries"]):
            self.assertEqual([point["elapsed_minutes"] for point in series], expected_times)
            for point, expected in zip(series, expected_factors):
                self.assertAlmostEqual(point["freshness_factor"], expected)
        self.assertEqual(result["timeseries"]["time_unit"], "step")
        self.assertEqual(result["timeseries"]["elapsed_time_unit"], "minute")
        self.assertEqual(result["timeseries"]["step_minutes"], 45)
        self.assertEqual(result["summary"]["simulated_duration_minutes"], 180)
        self.assertEqual(result["summary"]["extinct_time_minutes"], 45)
        self.assertIsNone(result["summary"]["peak_time_minutes"])
        self.assertEqual(result["summary"]["final_freshness_factor"], 0.25)
        self.assertTrue(result["metadata"]["time_decay_modeled"])
        self.assertEqual(result["metadata"]["time_parameters"], {"step_minutes": 45, "half_life_minutes": 90})
        self.assertEqual(result["metadata"]["elapsed_time_unit"], "minute")
        self.assertEqual(node(result, "u1")["activated_at_minutes"], 0)
        self.assertIsNone(node(result, "u2")["activated_at_minutes"])

    def test_passive_age_does_not_change_initial_opinions_or_move_them_to_zero(self):
        data = fixture((0.8, -0.4, 0.1))
        data["relations"] = []
        result = simulate(data, steps=4, step_minutes=45, half_life_minutes=90)
        self.assertEqual([item["initial_opinion"] for item in result["opinions"]["items"]], [0.8, -0.4, 0.1])
        self.assertEqual([item["final_opinion"] for item in result["opinions"]["items"]], [0.8, -0.4, 0.1])
        self.assertEqual(result["summary"]["opinion_changed_users"], 0)
        self.assertEqual(result["opinions"]["events"], [])
        self.assertEqual(len({point["mean_opinion"] for point in result["opinions"]["timeseries"]}), 1)

    def test_reposting_does_not_reset_the_original_information_age(self):
        with patch("opinion_model.random.Random") as random_factory:
            random_factory.return_value.random.return_value = 0
            result = simulate(fixture((1.0, 1.0, 1.0), stance=1.0),
                              step_minutes=30, half_life_minutes=30,
                              endorse_probability=1, criticize_probability=0)
        edges = result["graph"]["edges"]
        self.assertEqual([edge["elapsed_minutes"] for edge in edges], [30, 60])
        self.assertEqual([edge["freshness_factor"] for edge in edges], [0.5, 0.25])
        self.assertEqual([edge["contact_probability"] for edge in edges], [0.5, 0.25])
        self.assertEqual([node(result, uid)["activated_at_minutes"] for uid in ("u1", "u2", "u3")], [0, 30, 60])
        self.assertEqual(result["summary"]["peak_time_minutes"], 30)
        self.assertEqual(result["summary"]["extinct_time_minutes"], 90)
        self.assertEqual([event["elapsed_minutes"] for event in result["opinions"]["events"]], [30, 60])

    def test_criticism_changes_message_stance_but_does_not_reset_topic_age(self):
        with patch("opinion_model.random.Random") as random_factory:
            random_factory.return_value.random.return_value = 0
            result = simulate(fixture((1.0, -1.0, -1.0), stance=1.0),
                              step_minutes=30, half_life_minutes=30, confidence_threshold=0,
                              endorse_probability=1, criticize_probability=1)
        self.assertEqual([edge["action"] for edge in result["graph"]["edges"]], ["criticize", "endorse"])
        self.assertEqual(node(result, "u2")["message_stance"], -1)
        self.assertEqual(result["graph"]["edges"][1]["message_stance"], -1)
        self.assertEqual(result["graph"]["edges"][1]["freshness_factor"], 0.25)

    def test_successful_contact_keeps_the_full_opinion_update_rate(self):
        with patch("opinion_model.random.Random") as random_factory:
            random_factory.return_value.random.return_value = 0
            result = simulate(fixture((0.0, 0.2), stance=0.6),
                              step_minutes=30, half_life_minutes=30,
                              endorse_probability=0, criticize_probability=0)
        # .2 + .25*(.6-.2) = .3. Applying freshness to mu as well would give .25.
        self.assertAlmostEqual(user(result, "u2")["final_opinion"], 0.3)
        self.assertEqual(user(result, "u2")["contact_count"], 1)
        self.assertFalse(node(result, "u2")["activated"])
        event = result["opinions"]["events"][0]
        self.assertEqual(event["freshness_factor"], 0.5)
        self.assertEqual(event["elapsed_minutes"], 30)
        self.assertEqual(result["opinions"]["timeseries"][-1]["changed_users"], 1)

    def test_contact_draw_uses_decayed_probability_with_strict_boundary(self):
        for draw, expected_contacts in [(0.499, 1), (0.5, 0), (0.75, 0)]:
            with self.subTest(draw=draw), patch("opinion_model.random.Random") as random_factory:
                random_factory.return_value.random.return_value = draw
                result = simulate(fixture((1.0, 1.0), stance=1.0),
                                  step_minutes=30, half_life_minutes=30,
                                  endorse_probability=0, criticize_probability=0)
                self.assertEqual(result["summary"]["simulated_contacts"], expected_contacts)

    def test_logged_probabilities_include_freshness_once_and_action_probability(self):
        data = fixture((0.0, 0.2), stance=0.6)
        data["relations"][0]["activation_probability"] = 0.8
        with patch("opinion_model.random.Random") as random_factory:
            random_factory.return_value.random.side_effect = [0.1, 0.1]
            result = simulate(data, step_minutes=30, half_life_minutes=30)
        edge = result["graph"]["edges"][0]
        # Alignment .8: endorse .6*.8=.48; criticize .2*.2=.04; sum=.52.
        self.assertEqual(edge["base_contact_probability"], 0.8)
        self.assertEqual(edge["freshness_factor"], 0.5)
        self.assertEqual(edge["contact_probability"], 0.4)
        self.assertAlmostEqual(edge["action_probability"], 0.52)
        self.assertAlmostEqual(edge["probability"], 0.208)
        self.assertEqual(edge["action"], "endorse")

    def test_later_contacts_still_update_an_already_active_user_without_republishing(self):
        data = fixture((-0.5, 1.0, 1.0), stance=1.0)
        data["relations"] += [
            {"source_user_id": "u2", "target_user_id": "u1", "activation_probability": 1},
            {"source_user_id": "u3", "target_user_id": "u1", "activation_probability": 1},
        ]
        with patch("opinion_model.random.Random") as random_factory:
            random_factory.return_value.random.return_value = 0
            result = simulate(data, step_minutes=30, half_life_minutes=30,
                              confidence_threshold=2, convergence_rate=0.5,
                              endorse_probability=1, criticize_probability=1)
        self.assertEqual(user(result, "u1")["final_opinion"], 0.625)
        self.assertEqual(user(result, "u1")["update_count"], 2)
        self.assertEqual(node(result, "u1")["activated_at_minutes"], 0)
        self.assertIsNone(node(result, "u1")["parent_user_id"])
        seed_events = [event for event in result["opinions"]["events"] if event["target"] == "u1"]
        self.assertEqual([event["elapsed_minutes"] for event in seed_events], [60, 90])
        self.assertEqual([event["freshness_factor"] for event in seed_events], [0.25, 0.125])
        self.assertEqual(result["summary"]["simulated_contacts"], 4)
        self.assertEqual(len(result["graph"]["edges"]), 2)

    def test_extreme_valid_ages_underflow_safely_to_zero(self):
        with patch("opinion_model.random.Random") as random_factory:
            random_factory.return_value.random.return_value = 0
            result = simulate(fixture(), step_minutes=1440, half_life_minutes=1, steps=100)
        self.assertEqual(result["timeseries"]["items"][1]["freshness_factor"], 0)
        self.assertEqual(result["summary"]["final_freshness_factor"], 0)
        self.assertEqual(result["summary"]["simulated_duration_minutes"], 144000)
        self.assertEqual(result["summary"]["simulated_contacts"], 0)
        self.assertEqual(result["graph"]["edges"], [])
        json.dumps(result, allow_nan=False)

    def test_zero_base_probability_never_contacts_even_with_a_zero_random_draw(self):
        data = fixture()
        for edge in data["relations"]:
            edge["activation_probability"] = 0
        with patch("opinion_model.random.Random") as random_factory:
            random_factory.return_value.random.return_value = 0
            result = simulate(data, step_minutes=30, half_life_minutes=30)
        self.assertEqual(result["summary"]["simulated_contacts"], 0)
        self.assertEqual(result["summary"]["total_activated_users"], 1)
        self.assertEqual(result["summary"]["opinion_changed_users"], 0)

    def test_time_parameters_and_inputs_are_not_mutated_and_seed_is_reproducible(self):
        data, req = inputs(fixture((1.0, -0.6, 0.3, 0.7), stance=0.8), confidence_threshold=2)
        original = copy.deepcopy((data, req))
        first = run_opinion_simulation(data, req)
        self.assertEqual(first, run_opinion_simulation(data, req))
        self.assertEqual((data, req), original)
        first["metadata"]["time_parameters"]["step_minutes"] = 99
        self.assertEqual(req["time_parameters"]["step_minutes"], 30)

    def test_no_time_request_matches_saved_full_pre_time_results(self):
        # SHA-256 of complete fa640f1 results, excluding only engine_version.
        # These snapshots require no Git checkout or external test dependency.
        expected = {
            0: "ad47cc19741c16b56763fd874d9a16bd1260a2ced20e1ed83d33c293a01b63a9",
            3: "0cbc0f2583418e1f33c780356b7801f92e2c557adddb44d3c1768b817f032ba9",
            7: "b9934075804af418bcf828c112b6ae04b146ac3ba9001d6d98b8339b30cc10a1",
            19: "2f388f23008bfc7cbfa336a27c9e854ae100f33ef284d02352122b14ed2f5800",
            42: "a839830323379df6ce71a0c4aa9385d2d8b11aaf19486ab46403c7f38d37f7eb",
        }
        data = fixture((1.0, -0.6, 0.3, 0.7), stance=0.8)
        data["relations"] += [
            {"source_user_id": "u1", "target_user_id": "u3", "activation_probability": 0.7},
            {"source_user_id": "u2", "target_user_id": "u1", "activation_probability": 0.6},
            {"source_user_id": "u3", "target_user_id": "u1", "activation_probability": 0.9},
        ]
        for seed, digest in expected.items():
            with self.subTest(seed=seed):
                result = simulate(data, with_time=False, confidence_threshold=2, random_seed=seed)
                result["metadata"].pop("engine_version")
                canonical = json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
                self.assertEqual(hashlib.sha256(canonical.encode("utf-8")).hexdigest(), digest)
                self.assertNotIn("time_parameters", result["metadata"])
                self.assertNotIn("time_decay_modeled", result["metadata"])
                self.assertNotIn("elapsed_time_unit", result["timeseries"])
                self.assertNotIn("elapsed_minutes", result["timeseries"]["items"][0])
                self.assertNotIn("activated_at_minutes", result["graph"]["nodes"][0])


if __name__ == "__main__":
    unittest.main()
