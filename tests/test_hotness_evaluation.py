"""POSIM hotness-curve evaluation checks; no model or network calls."""

import copy
import unittest

from hotness_evaluation import build_hotness_evaluation


def result_fixture():
    return {
        "summary": {"simulated_duration_minutes": 60},
        "timeseries": {"step_minutes": 30},
        "metadata": {"time_parameters": {"step_minutes": 30}},
        "propagation": {
            "posts": [
                {"action": "seed", "elapsed_minutes": 0},
                {"action": "endorse", "elapsed_minutes": 30},
                {"action": "criticize", "elapsed_minutes": 30},
                {"action": "comment", "elapsed_minutes": 60},
                {"action": "like", "elapsed_minutes": 60},
            ]
        },
    }


class HotnessEvaluationTests(unittest.TestCase):
    def test_simulation_curve_uses_posim_activity_definition(self):
        dataset = {"provenance": {"kind": "synthetic"}}
        result = result_fixture()
        original_dataset, original_result = copy.deepcopy(dataset), copy.deepcopy(result)

        evaluation = build_hotness_evaluation(dataset, result)

        self.assertEqual(
            evaluation["hotness"]["simulation"]["points"],
            [
                {"elapsed_minutes": 0.0, "original": 1, "repost": 0, "comment": 0, "total": 1},
                {"elapsed_minutes": 30.0, "original": 0, "repost": 2, "comment": 0, "total": 2},
                {"elapsed_minutes": 60.0, "original": 0, "repost": 0, "comment": 1, "total": 1},
            ],
        )
        self.assertEqual(evaluation["hotness"]["simulation"]["stats"]["total_activity"], 4)
        self.assertEqual(evaluation["hotness"]["ignored_actions"], {"like": 1})
        self.assertFalse(evaluation["definition"]["likes_included"])
        self.assertIsNone(evaluation["hotness"]["comparison"]["hotness_correlation_coefficient"])
        self.assertFalse(evaluation["hotness"]["comparison"]["reference_available"])
        self.assertEqual((dataset, result), (original_dataset, original_result))

    def test_real_reference_produces_perfect_pearson_for_matching_curves(self):
        dataset = {
            "provenance": {"kind": "mixed"},
            "evaluation_reference": {
                "hotness": {
                    "bin_minutes": 30,
                    "source_description": "测试用真实观测序列",
                    "source": "task1://fixture",
                    "points": [
                        {"elapsed_minutes": 0, "original": 1, "repost": 0, "comment": 0},
                        {"elapsed_minutes": 30, "original": 0, "repost": 2, "comment": 0},
                        {"elapsed_minutes": 60, "original": 0, "repost": 0, "comment": 1},
                    ],
                }
            },
        }

        evaluation = build_hotness_evaluation(dataset, result_fixture())
        comparison = evaluation["hotness"]["comparison"]

        self.assertTrue(comparison["reference_available"])
        self.assertEqual(comparison["aligned_bins"], 3)
        self.assertAlmostEqual(comparison["hotness_correlation_coefficient"], 1.0)
        self.assertEqual(set(comparison["pearson_by_series"]), {"total", "original", "repost", "comment"})
        for coefficient in comparison["pearson_by_series"].values():
            self.assertAlmostEqual(coefficient, 1.0)

    def test_constant_reference_keeps_undefined_coefficient_null(self):
        dataset = {
            "evaluation_reference": {
                "hotness": {
                    "bin_minutes": 30,
                    "source_description": "常量测试序列",
                    "points": [
                        {"elapsed_minutes": minute, "original": 1, "repost": 0, "comment": 0}
                        for minute in (0, 30, 60)
                    ],
                }
            }
        }
        comparison = build_hotness_evaluation(dataset, result_fixture())["hotness"]["comparison"]
        self.assertIsNone(comparison["hotness_correlation_coefficient"])
        self.assertIn("不可定义", comparison["reason"])

    def test_missing_repost_keeps_total_unknown_and_compares_observed_series_on_overlap(self):
        reference = {
            "bin_minutes": 30,
            "source_description": "观测样本缺少转发时间",
            "points": [
                {"elapsed_minutes": minute, "original": original, "repost": None, "comment": comment}
                for minute, original, comment in ((0, 1, 0), (30, 0, 0), (60, 0, 1), (90, 0, 9))
            ],
        }
        result = build_hotness_evaluation({"evaluation_reference": {"hotness": reference}}, result_fixture())["hotness"]
        self.assertEqual(len(result["simulation"]["points"]), 3)
        self.assertEqual(result["reference"]["available_series"], ["original", "comment"])
        self.assertIsNone(result["reference"]["stats"])
        self.assertTrue(all(point["total"] is None for point in result["reference"]["points"]))
        self.assertEqual(result["comparison"]["aligned_bins"], 3)
        self.assertIsNone(result["comparison"]["hotness_correlation_coefficient"])
        self.assertAlmostEqual(result["comparison"]["pearson_by_series"]["comment"], 1.0)


if __name__ == "__main__":
    unittest.main()
