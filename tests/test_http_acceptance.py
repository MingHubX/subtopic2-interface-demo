#!/usr/bin/env python3
"""针对已启动服务的独立 HTTP 验收；不用网页和第三方依赖。"""

from __future__ import annotations

import argparse
import copy
import json
import math
import sys
import time
import unittest
import urllib.error
import urllib.request
import uuid

BASE_URL = "http://127.0.0.1:8765"
TEST_API_KEY = "sk-http-acceptance-no-external-calls"


def request(path: str, payload=None, *, raw: bytes | None = None, api_key=None):
    headers = {"Accept": "application/json"}
    if api_key is not None:
        headers["X-Model-Api-Key"] = api_key
    data = raw
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE_URL.rstrip("/") + path, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code, json.load(exc)


class HTTPAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # A zero-probability relation exercises the HTTP result flow without sending a paid API call.
        cls.dataset = {
            "schema_version": "1.0", "dataset_id": "http-acceptance-" + uuid.uuid4().hex[:16],
            "data_version": "v1", "provenance": {"kind": "synthetic", "description": "HTTP 验收样例"},
            "platform": {"platform_id": "demo", "name": "验收演示"},
            "event": {"event_id": "e1", "title": "验收事件", "fact_anchor": "合成案例"},
            "contents": [{"content_id": "c1", "modality": "text", "title": "验收帖子",
                          "text": "合成验收用内容", "stance": 0.5}],
            "cohorts": [{"cohort_id": "g1", "name": "验收圈层"}],
            "users": [{"user_id": uid, "display_name": uid, "cohort_id": "g1",
                       "role": "audience", "opinion": 0.0} for uid in ("u1", "u2")],
            "relations": [{"source_user_id": "u1", "target_user_id": "u2", "activation_probability": 0}],
        }
        status, imported = request("/api/v1/datasets", cls.dataset)
        if status != 201:
            raise RuntimeError(f"导入验收数据失败：HTTP {status} {imported}")
        cls.imported = imported
        cls.scenario = {
            "dataset_id": cls.dataset["dataset_id"],
            "content_id": cls.dataset["contents"][0]["content_id"],
            "publisher_ids": [cls.dataset["users"][0]["user_id"]],
            "steps": 12,
            "random_seed": 20261029,
            "engine": "ollama_agent_demo",
            "llm_parameters": {"provider": "deepseek", "model": "deepseek-flash"},
            "scenario_name": "独立 HTTP 验收",
        }

    def submit_and_wait(self, scenario=None):
        code, submitted = request("/api/v1/simulations", scenario or self.scenario, api_key=TEST_API_KEY)
        self.assertEqual(code, 202, submitted)
        self.assertIn(submitted["status"], ("queued", "running", "completed"))
        job_id = submitted["job_id"]
        path = f"/api/v1/simulations/{job_id}"
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            code, status = request(path)
            self.assertEqual(code, 200, status)
            self.assertEqual(status["job_id"], job_id)
            if status["status"] == "completed":
                self.assertIsNone(status.get("error"))
                self.assertEqual(status["progress"]["completed_steps"], self.scenario["steps"])
                return job_id, status
            self.assertNotEqual(status["status"], "failed", status)
            self.assertIn(status["status"], ("queued", "running"))
            time.sleep(0.05)
        self.fail(f"任务 {job_id} 在 20 秒内未完成")

    def assert_error(self, code, result, expected):
        self.assertEqual(code, expected, result)
        self.assertIsInstance(result.get("error"), dict, result)
        self.assertTrue(result["error"].get("code"), result)
        self.assertTrue(result["error"].get("message"), result)

    def test_01_import_and_version(self):
        self.assertEqual(self.imported["dataset_id"], self.dataset["dataset_id"])
        self.assertEqual(self.imported["data_version"], self.dataset["data_version"])
        self.assertEqual(self.imported["data_kind"], "synthetic")
        self.assertEqual(self.imported["stats"]["users"], len(self.dataset["users"]))
        self.assertEqual(self.imported["stats"]["relations"], len(self.dataset["relations"]))
        code, retrieved = request("/api/v1/datasets/" + self.dataset["dataset_id"])
        self.assertEqual(code, 200, retrieved)
        self.assertEqual(retrieved["dataset_id"], self.dataset["dataset_id"])
        self.assertEqual(len(retrieved["users"]), len(self.dataset["users"]))
        code, imported_again = request("/api/v1/datasets", self.dataset)
        self.assertEqual(code, 201, imported_again)
        changed = copy.deepcopy(self.dataset)
        changed["event"]["title"] += " changed"
        code, conflict = request("/api/v1/datasets", changed)
        self.assert_error(code, conflict, 409)
        _, unchanged = request("/api/v1/datasets/" + self.dataset["dataset_id"])
        self.assertEqual(unchanged["event"]["title"], self.dataset["event"]["title"])

    def test_02_complete_contract_and_invariants(self):
        job_id, status = self.submit_and_wait()
        path = f"/api/v1/simulations/{job_id}"
        results = {}
        for name in ("timeseries", "graph", "cohorts", "bundle"):
            code, result = request(path + "/" + name)
            self.assertEqual(code, 200, result)
            self.assertEqual(result["job_id"], job_id)
            results[name] = result
        bundle = results["bundle"]
        summary = bundle["summary"]
        metadata = bundle["metadata"]
        self.assertEqual(summary, status["summary"])
        self.assertEqual(metadata["engine"], "ollama_agent_demo")
        self.assertEqual(metadata["llm_provider"], "deepseek")
        self.assertEqual(bundle["llm"]["summary"]["call_count"], 0)
        self.assertEqual(metadata["data_kind"], "synthetic")
        self.assertEqual(metadata["dataset_id"], self.dataset["dataset_id"])
        self.assertEqual(metadata["data_version"], self.dataset["data_version"])
        self.assertTrue(metadata["content_effect_modeled"])
        self.assertTrue(metadata["limitations"])
        self.assertEqual(metadata["time_unit"], "step")

        series = results["timeseries"]
        self.assertEqual(series["time_unit"], "step")
        items = series["items"]
        self.assertEqual([x["step"] for x in items], list(range(self.scenario["steps"] + 1)))
        cumulative = [x["cumulative_activated_users"] for x in items]
        self.assertEqual(cumulative, sorted(cumulative))
        self.assertEqual(cumulative[0], len(self.scenario["publisher_ids"]))
        self.assertEqual(cumulative[-1], summary["total_activated_users"])
        self.assertEqual(sum(x["new_activated_users"] for x in items), summary["total_activated_users"])
        self.assertLessEqual(cumulative[-1], len(self.dataset["users"]))
        for item in items:
            self.assertTrue(math.isfinite(item["activation_rate"]))
            self.assertAlmostEqual(item["activation_rate"], item["cumulative_activated_users"] / len(self.dataset["users"]))

        graph = results["graph"]
        nodes = {n["id"]: n for n in graph["nodes"]}
        self.assertEqual(set(nodes), {u["user_id"] for u in self.dataset["users"]})
        activated = [n for n in nodes.values() if n["activated"]]
        self.assertEqual(len(activated), summary["total_activated_users"])
        self.assertEqual(len(graph["edges"]), len(activated) - len(self.scenario["publisher_ids"]))
        targets = []
        for edge in graph["edges"]:
            self.assertEqual(edge["kind"], "simulated_activation")
            parent, child = nodes[edge["source"]], nodes[edge["target"]]
            self.assertTrue(parent["activated"])
            self.assertTrue(child["activated"])
            self.assertEqual(child["parent_user_id"], parent["id"])
            self.assertEqual(child["activated_at_step"], edge["step"])
            self.assertEqual(child["depth"], parent["depth"] + 1)
            self.assertEqual(child["activated_at_step"], parent["activated_at_step"] + 1)
            targets.append(edge["target"])
        self.assertEqual(len(targets), len(set(targets)))

        cohorts = results["cohorts"]
        self.assertEqual(cohorts["population_scope"], "imported_users")
        self.assertEqual(sum(c["population_users"] for c in cohorts["items"]), len(nodes))
        self.assertEqual(sum(c["activated_users"] for c in cohorts["items"]), len(activated))
        self.assertEqual(sum(c["seed_users"] for c in cohorts["items"]), len(self.scenario["publisher_ids"]))
        for item in cohorts["items"]:
            if item["population_users"]:
                self.assertAlmostEqual(item["activation_rate"], item["activated_users"] / item["population_users"])
            else:
                self.assertIsNone(item["activation_rate"])

        for name in ("timeseries", "graph", "cohorts"):
            self.assertEqual(results[name]["metadata"], bundle["metadata"])
            direct = {k: v for k, v in results[name].items() if k not in ("job_id", "metadata")}
            self.assertEqual(bundle[name], direct)

    def test_03_determinism_and_job_isolation(self):
        one_id, _ = self.submit_and_wait()
        two_id, _ = self.submit_and_wait()
        self.assertNotEqual(one_id, two_id)
        _, first = request(f"/api/v1/simulations/{one_id}/bundle")
        _, second = request(f"/api/v1/simulations/{two_id}/bundle")
        for name in ("summary", "timeseries", "graph", "cohorts"):
            self.assertEqual(first[name], second[name], name)

    def test_04_invalid_simulation_inputs(self):
        cases = (
            {"steps": True},
            {"steps": 0},
            {"random_seed": -1},
            {"engine": "ndlib"},
            {"content_id": "missing-content"},
            {"publisher_ids": []},
            {"publisher_ids": ["missing-user"]},
            {"publisher_ids": self.scenario["publisher_ids"] * 2},
        )
        for change in cases:
            with self.subTest(change=change):
                payload = dict(self.scenario, **change)
                code, result = request("/api/v1/simulations", payload)
                self.assert_error(code, result, 422)

    def test_05_invalid_dataset_and_json(self):
        bad = copy.deepcopy(self.dataset)
        bad["dataset_id"] = "bad-duplicate-" + uuid.uuid4().hex[:10]
        bad["users"].append(copy.deepcopy(bad["users"][0]))
        code, result = request("/api/v1/datasets", bad)
        self.assert_error(code, result, 422)
        bad = copy.deepcopy(self.dataset)
        bad["dataset_id"] = "bad-relation-" + uuid.uuid4().hex[:10]
        bad["relations"][0]["target_user_id"] = "missing-user"
        code, result = request("/api/v1/datasets", bad)
        self.assert_error(code, result, 422)
        code, result = request("/api/v1/datasets", raw=b'{"broken":')
        self.assert_error(code, result, 400)
        code, result = request("/api/v1/datasets", raw=b'{"probability":NaN}')
        self.assert_error(code, result, 400)

    def test_06_missing_task_or_dataset(self):
        missing_job = str(uuid.uuid4())
        for suffix in ("", "/timeseries", "/graph", "/cohorts", "/bundle"):
            code, result = request(f"/api/v1/simulations/{missing_job}{suffix}")
            self.assert_error(code, result, 404)
        code, result = request("/api/v1/datasets/missing-" + uuid.uuid4().hex[:12])
        self.assert_error(code, result, 404)

    def test_07_agent_hotness_evaluation_endpoint(self):
        job_id, state = self.submit_and_wait()
        self.assertIn("evaluation", state["outputs"])
        code, evaluation = request(f"/api/v1/simulations/{job_id}/evaluation")
        self.assertEqual(code, 200, evaluation)
        self.assertEqual(evaluation["model"], "posim_hotness_calibration_v1")
        self.assertFalse(evaluation["hotness"]["comparison"]["reference_available"])
        self.assertIsNone(evaluation["hotness"]["comparison"]["hotness_correlation_coefficient"])
        self.assertEqual(
            evaluation["hotness"]["simulation"]["stats"]["total_activity"],
            state["summary"]["total_posts"],
        )

    def test_08_submission_requires_deepseek_and_key(self):
        path = "/api/v1/simulations"
        code, result = request(path, self.scenario)
        self.assert_error(code, result, 422)
        self.assertEqual(result["error"]["code"], "api_key_required")

        local = dict(self.scenario, engine="local_agent_demo")
        local.pop("llm_parameters")
        code, result = request(path, local, api_key=TEST_API_KEY)
        self.assert_error(code, result, 422)
        self.assertEqual(result["error"]["code"], "deepseek_required")

        for provider in ("openai", "qwen"):
            with self.subTest(provider=provider):
                payload = dict(self.scenario, llm_parameters={"provider": provider, "model": "other-model"})
                code, result = request(path, payload, api_key=TEST_API_KEY)
                self.assert_error(code, result, 422)
                self.assertEqual(result["error"]["code"], "deepseek_required")


def main():
    global BASE_URL
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=BASE_URL)
    args, remaining = parser.parse_known_args()
    BASE_URL = args.base_url
    unittest.main(argv=[sys.argv[0], *remaining], verbosity=2)


if __name__ == "__main__":
    main()
