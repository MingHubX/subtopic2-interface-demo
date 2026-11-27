"""可通过 python3 -m unittest discover -s tests -v 运行。"""

import copy
import json
from pathlib import Path
import unittest

from contracts import MAX_USERS, ValidationError, validate_dataset, validate_simulation
from model import run_simulation

BASE = Path(__file__).resolve().parents[1]


def fixture():
    return {
        "schema_version": "1.0",
        "dataset_id": "fixture",
        "data_version": "v1",
        "provenance": {"kind": "synthetic", "description": "合成测试数据"},
        "platform": {"platform_id": "demo", "name": "测试平台"},
        "event": {"event_id": "news-1", "title": "虚构新闻", "fact_anchor": "仅为测试"},
        "contents": [{"content_id": "c1", "modality": "text", "title": "虚构标题", "text": "虚构内容"}],
        "cohorts": [{"cohort_id": "g1", "name": "第一圈层"}, {"cohort_id": "g2", "name": "第二圈层"}],
        "users": [{"user_id": "u1", "display_name": "一", "cohort_id": "g1", "role": "media"}, {"user_id": "u2", "display_name": "二", "cohort_id": "g1", "role": "audience"}, {"user_id": "u3", "display_name": "三", "cohort_id": "g2", "role": "audience"}],
        "relations": [{"source_user_id": "u1", "target_user_id": "u2", "activation_probability": 1}, {"source_user_id": "u2", "target_user_id": "u3", "activation_probability": 1}],
    }


def request(dataset, **kwargs):
    out = {"dataset_id": dataset["dataset_id"], "content_id": dataset["contents"][0]["content_id"], "publisher_ids": [dataset["users"][0]["user_id"]], "steps": 5, "random_seed": 7, "engine": "ic_demo"}
    out.update(kwargs)
    return out


class ModelTests(unittest.TestCase):
    def test_probability_zero_has_no_propagation(self):
        d = fixture()
        for e in d["relations"]:
            e["activation_probability"] = 0
        r = run_simulation(d, request(d))
        self.assertEqual(r["summary"]["total_activated_users"], 1)
        self.assertEqual(r["summary"]["newly_activated_users"], 0)
        self.assertEqual(r["graph"]["edges"], [])
        self.assertIsNone(r["summary"]["peak_step"])
        self.assertEqual(len(r["timeseries"]["items"]), 6)

    def test_probability_one_synchronous_steps_and_causal_depth(self):
        d = fixture()
        r = run_simulation(d, request(d))
        series = r["timeseries"]["items"]
        self.assertEqual([x["cumulative_activated_users"] for x in series], [1, 2, 3, 3, 3, 3])
        self.assertEqual([x["new_activated_users"] for x in series], [1, 1, 1, 0, 0, 0])
        self.assertEqual([(e["source"], e["target"], e["step"]) for e in r["graph"]["edges"]], [("u1", "u2", 1), ("u2", "u3", 2)])
        self.assertEqual(r["summary"]["max_depth"], 2)
        self.assertEqual(r["summary"]["cross_cohort_transmissions"], 1)
        self.assertEqual(r["summary"]["extinct_step"], 3)

    def test_cyclic_graph_cannot_reactivate_or_make_cycle(self):
        d = fixture()
        d["relations"].append({"source_user_id": "u3", "target_user_id": "u1", "activation_probability": 1})
        r = run_simulation(d, request(d, steps=20))
        self.assertEqual(r["summary"]["total_activated_users"], 3)
        self.assertEqual(len(r["graph"]["edges"]), 2)

    def test_multiple_successful_parents_yield_one_parent_edge(self):
        d = fixture()
        d["relations"] = [{"source_user_id": uid, "target_user_id": "u3", "activation_probability": 1} for uid in ["u1", "u2"]]
        r = run_simulation(d, request(d, publisher_ids=["u2", "u1"]))
        self.assertEqual(r["graph"]["edges"], [{"source": "u1", "target": "u3", "step": 1, "kind": "simulated_activation", "probability": 1.0}])
        self.assertEqual(r["summary"]["newly_activated_users"], 1)

    def test_sample_determinism_and_result_consistency(self):
        d = json.loads((BASE / "data" / "sample_dataset.json").read_text(encoding="utf-8"))
        req = json.loads((BASE / "data" / "sample_simulation.json").read_text(encoding="utf-8"))
        first = run_simulation(d, req)
        other = run_simulation(d, {**req, "random_seed": 123})
        self.assertEqual(first, run_simulation(d, req))
        self.assertNotEqual(first["metadata"]["random_seed"], other["metadata"]["random_seed"])
        count = first["summary"]["total_activated_users"]
        self.assertEqual(first["timeseries"]["items"][-1]["cumulative_activated_users"], count)
        self.assertEqual(sum(x["activated_users"] for x in first["cohorts"]["items"]), count)
        self.assertEqual(sum(x["activated"] for x in first["graph"]["nodes"]), count)
        self.assertEqual(len(first["graph"]["edges"]), count - len(req["publisher_ids"]))
        for n in first["graph"]["nodes"]:
            self.assertNotIn("profile", n)
        self.assertIsNone(first["summary"]["real_exposure_users"])
        self.assertFalse(first["metadata"]["content_effect_modeled"])
        json.dumps(first, allow_nan=False)

    def test_progress_and_short_horizon(self):
        d = fixture()
        progress = []
        r = run_simulation(d, request(d, steps=1), lambda current, total: progress.append((current, total)))
        self.assertEqual(progress, [(0, 1), (1, 1)])
        self.assertEqual(r["summary"]["total_activated_users"], 2)
        self.assertEqual(r["summary"]["finished_reason"], "horizon_reached")

    def test_empty_cohort_rate_is_null(self):
        d = fixture()
        d["cohorts"].append({"cohort_id": "empty", "name": "空圈层"})
        r = run_simulation(d, request(d))
        empty = next(x for x in r["cohorts"]["items"] if x["cohort_id"] == "empty")
        self.assertIsNone(empty["activation_rate"])
        self.assertIsNone(empty["first_activation_step"])

    def test_input_is_not_mutated_and_metadata_is_preserved(self):
        d = fixture()
        d["users"][0]["profile"] = {"interests": ["图书"], "age_group": "未知"}
        d["behavior_rules"] = {"unimplemented": True}
        original = copy.deepcopy(d)
        req = request(d)
        run_simulation(d, req)
        self.assertEqual(d, original)
        normalized = validate_dataset(d)
        self.assertEqual(normalized["users"][0]["profile"], d["users"][0]["profile"])
        self.assertEqual(normalized["behavior_rules"], d["behavior_rules"])


class ContractTests(unittest.TestCase):
    def assert_invalid(self, data, fragment):
        with self.assertRaises(ValidationError) as cm:
            validate_dataset(data)
        self.assertIn(fragment, cm.exception.field + " " + cm.exception.message)
        self.assertEqual(set(cm.exception.as_dict()), {"field", "message"})

    def test_unknown_user_and_cohort_references(self):
        d = fixture()
        d["relations"][0]["target_user_id"] = "missing"
        self.assert_invalid(d, "用户不存在")
        d = fixture()
        d["users"][0]["cohort_id"] = "missing"
        self.assert_invalid(d, "圈层不存在")

    def test_duplicate_users_edges_and_self_links(self):
        d = fixture()
        d["users"].append(copy.deepcopy(d["users"][0]))
        self.assert_invalid(d, "用户编号重复")
        d = fixture()
        d["relations"].append(copy.deepcopy(d["relations"][0]))
        self.assert_invalid(d, "关系重复")
        d = fixture()
        d["relations"][0]["target_user_id"] = "u1"
        self.assert_invalid(d, "自身")

    def test_probability_rejects_bool_nan_infinity_and_out_of_range(self):
        for bad in [True, False, float("nan"), float("inf"), -0.01, 1.01, "0.4", 10**400]:
            with self.subTest(bad=str(bad)[:25]):
                d = fixture()
                d["relations"][0]["activation_probability"] = bad
                self.assert_invalid(d, "activation_probability")

    def test_request_rejects_invalid_publisher_engine_and_steps(self):
        d = fixture()
        for update in [{"publisher_ids": []}, {"publisher_ids": ["u1", "u1"]}, {"publisher_ids": ["missing"]}, {"engine": "ndlib"}, {"steps": True}, {"steps": 101}, {"random_seed": False}, {"random_seed": -1}, {"content_id": "missing"}, {"dataset_id": "missing"}]:
            with self.subTest(update=update), self.assertRaises(ValidationError):
                validate_simulation(request(d, **update), d)

    def test_structure_ids_size_and_metadata_errors(self):
        d = fixture()
        del d["event"]["fact_anchor"]
        self.assert_invalid(d, "fact_anchor")
        d = fixture()
        d["users"][0]["user_id"] = "../u1"
        self.assert_invalid(d, "user_id")
        d = fixture()
        d["users"] = [d["users"][0]] * (MAX_USERS + 1)
        self.assert_invalid(d, str(MAX_USERS))
        d = fixture()
        d["metadata"] = {"bad": float("inf")}
        self.assert_invalid(d, "Infinity")
        d = fixture()
        d["metadata"] = {"bad": 10**400}
        self.assert_invalid(d, "64")
        d = fixture()
        d["surprise"] = "unrecognized"
        self.assert_invalid(d, "不支持的字段")


if __name__ == "__main__":
    unittest.main()
