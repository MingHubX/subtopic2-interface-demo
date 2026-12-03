"""POSIM-style activity hotness curve and correlation evaluation.

The maintained Demo has no dependency on POSIM or SciPy.  This module adapts
the public evaluation definition: fixed-width bins of original posts, reposts
and comments; likes are excluded; Pearson correlation compares simulated and
observed total activity on aligned bins.
"""

import math


MODEL = "posim_hotness_calibration_v1"
VERSION = "posim-hotness-evaluation-1.0"
SERIES = ("total", "original", "repost", "comment")


def _pearson(left, right):
    if len(left) != len(right) or len(left) < 2:
        return None
    mean_left = sum(left) / len(left)
    mean_right = sum(right) / len(right)
    centered_left = [value - mean_left for value in left]
    centered_right = [value - mean_right for value in right]
    denominator = math.sqrt(
        sum(value * value for value in centered_left)
        * sum(value * value for value in centered_right)
    )
    if denominator <= 0:
        return None
    value = sum(a * b for a, b in zip(centered_left, centered_right)) / denominator
    return max(-1.0, min(1.0, value))


def _point(elapsed_minutes):
    return {
        "elapsed_minutes": elapsed_minutes,
        "original": 0,
        "repost": 0,
        "comment": 0,
        "total": 0,
    }


def _stats(points):
    values = [point["total"] for point in points]
    peak = max(values, default=0)
    peak_index = values.index(peak) if peak > 0 else None
    return {
        "total_activity": sum(values),
        "peak_activity": peak,
        "peak_elapsed_minutes": points[peak_index]["elapsed_minutes"] if peak_index is not None else None,
    }


def build_hotness_evaluation(dataset, result):
    """Build a JSON-safe evaluation block without mutating either input."""
    propagation = result.get("propagation") or {}
    posts = propagation.get("posts")
    if not isinstance(posts, list):
        return None

    reference = (dataset.get("evaluation_reference") or {}).get("hotness")
    time_parameters = result.get("metadata", {}).get("time_parameters") or {}
    timeseries = result.get("timeseries") or {}
    bin_minutes = reference.get("bin_minutes") if reference else (
        timeseries.get("step_minutes") or time_parameters.get("step_minutes") or 1.0
    )
    bin_minutes = float(bin_minutes)
    duration = result.get("summary", {}).get("simulated_duration_minutes")
    if not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration < 0:
        elapsed_values = [post.get("elapsed_minutes", 0) for post in posts]
        duration = max((value for value in elapsed_values if isinstance(value, (int, float))), default=0)
    bins = max(1, int(math.floor((float(duration) + 1e-9) / bin_minutes)) + 1)
    simulated = [_point(index * bin_minutes) for index in range(bins)]

    action_bucket = {
        "seed": "original",
        "endorse": "repost",
        "criticize": "repost",
        "comment": "comment",
    }
    ignored_actions = {}
    for post in posts:
        action = post.get("action")
        bucket = action_bucket.get(action)
        if bucket is None:
            ignored_actions[action or "missing"] = ignored_actions.get(action or "missing", 0) + 1
            continue
        elapsed = post.get("elapsed_minutes", 0)
        if not isinstance(elapsed, (int, float)) or not math.isfinite(elapsed) or elapsed < 0:
            continue
        index = int(math.floor((float(elapsed) + 1e-9) / bin_minutes))
        if index >= len(simulated):
            simulated.extend(_point(i * bin_minutes) for i in range(len(simulated), index + 1))
        simulated[index][bucket] += 1
        simulated[index]["total"] += 1

    comparison = {
        "reference_available": reference is not None,
        "metric": "pearson_correlation_on_aligned_activity_counts",
        "aligned_bins": 0,
        "hotness_correlation_coefficient": None,
        "pearson_by_series": {name: None for name in SERIES},
        "reason": "数据集未提供真实热度时间序列；已生成模拟热度图，相关系数待课题一观测数据。",
    }
    reference_output = None
    if reference is not None:
        available = [key for key in SERIES[1:] if reference["points"][0][key] is not None]
        has_total = len(available) == len(SERIES) - 1
        comparable = set(available) | ({"total"} if has_total else set())
        reference_points = [
            {
                "elapsed_minutes": point["elapsed_minutes"],
                **{key: point[key] for key in SERIES[1:]},
                "total": sum(point[key] for key in available) if has_total else None,
            }
            for point in reference["points"]
        ]
        aligned = min(len(reference_points), len(simulated))
        coefficients = {
            name: _pearson(
                [point[name] for point in simulated[:aligned]],
                [point[name] for point in reference_points[:aligned]],
            ) if name in comparable else None
            for name in SERIES
        }
        total = coefficients["total"]
        comparison.update(
            aligned_bins=aligned,
            hotness_correlation_coefficient=total,
            pearson_by_series=coefficients,
            reason=(None if total is not None else
                    "观测缺少部分行为，只比较可用分项，未计算总热度相关系数。" if not has_total else
                    "已提供真实热度序列，但总热度曲线长度不足或至少一条曲线没有波动，Pearson 系数不可定义。"),
        )
        reference_output = {
            "source_description": reference["source_description"],
            "source": reference.get("source"),
            "points": reference_points,
            "stats": _stats(reference_points) if has_total else None,
            "available_series": [name for name in SERIES if name in comparable],
        }
        reference_output.update({key: reference[key] for key in ("platform_id", "event_id") if key in reference})

    return {
        "model": MODEL,
        "version": VERSION,
        "definition": {
            "bin_minutes": bin_minutes,
            "total_formula": "original + repost + comment",
            "original_actions": ["seed"],
            "repost_actions": ["endorse", "criticize"],
            "comment_actions": ["comment"],
            "likes_included": False,
            "seed_posts_included": True,
            "scope": "simulated_publications_not_exposure_or_views",
        },
        "hotness": {
            "simulation": {"points": simulated, "stats": _stats(simulated)},
            "reference": reference_output,
            "comparison": comparison,
            "ignored_actions": ignored_actions,
        },
    }
