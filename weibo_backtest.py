#!/usr/bin/env python3
"""Run the local Weibo Agent against single-post snapshots from delivery v1."""

import argparse
import csv
import hashlib
import json
import math
import os
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from statistics import fmean, median
from zipfile import ZipFile

from contracts import AGENT_ENGINE
from model import run_simulation
from platform_registry import WEIBO_RECOMMENDATION_MODE
from server import read_json, write_json


MIN_AGE_MINUTES = 24 * 60
MAX_AGE_MINUTES = 7 * 24 * 60
STEP_MINUTES = 30
HALF_LIFE_MINUTES = 180
OUTCOMES = {"likes": "like", "reposts": "share", "comments": "comment"}
ENGINE_FILES = (
    "weibo_backtest.py", "agent_model.py", "agent_policy.py", "activity_model.py", "contracts.py",
    "model.py", "platform_registry.py", "weibo_engagement.py", "weibo_recommendation.py",
)
_population = None


def read_delivery(archive_path):
    names = {
        "posts": ("作品正文", "/下游多媒体交付包_文本索引_"),
        "comments": ("评论正文", "/下游多媒体交付包_文本索引_"),
        "media": ("媒体索引", "/下游多媒体交付包_文本索引_"),
        "metrics": ("作品指标_每帖最新", "/补充_作品互动指标_"),
        "coverage": ("评论采集覆盖", "/补充_作品互动指标_"),
    }
    tables, sources = {}, {}
    with ZipFile(archive_path) as archive:
        for table, (filename, marker) in names.items():
            member, = (info for info in archive.infolist()
                       if marker in info.filename and info.filename.endswith("/" + filename + ".jsonl"))
            with archive.open(member) as stream:
                tables[table] = [json.loads(line) for line in stream if line.strip()]
            sources[table] = {"member": member.filename, "bytes": member.file_size, "crc32": f"{member.CRC:08x}"}
    return tables, sources


def comment_timing(coverage, observed_comment_count, published, snapshot, comments):
    """Use exact timing only when the captured rows reconcile with the snapshot."""
    if not (
        coverage["claimed_comment_count"] == coverage["captured_comment_rows"]
        == len(comments) == observed_comment_count
    ):
        return "incomplete", None
    if not comments:
        return "no_comment", None
    if any(not published <= created <= snapshot for created in comments):
        return "out_of_window", None
    return "observed_first_comment", (min(comments) - published).total_seconds() / 60


def assign_splits(cases):
    """Keep prior pilot cases separate and reserve the most recent whole days."""
    days = Counter(case["publish_day"] for case in cases if not case["prior_pilot"])
    if len(days) < 2:
        raise ValueError("至少需要两个不同发帖日才能按日期留出。")
    target = math.ceil(sum(days.values()) / 4)
    count = 0
    for cutoff in sorted(days, reverse=True)[:-1]:
        count += days[cutoff]
        if count >= target:
            break
    for case in cases:
        if case["prior_pilot"]:
            case["split"] = "pilot"
        else:
            case["split"] = "holdout" if case["publish_day"] >= cutoff else "development"
    return cutoff


def prepare_cases(tables, population):
    posts = {row["doc_uid"]: row for row in tables["posts"] if row["platform"] == "weibo"}
    metrics = [row for row in tables["metrics"] if row["platform"] == "weibo"]
    if len(metrics) != len(posts) or {row["doc_uid"] for row in metrics} != set(posts):
        raise ValueError("微博作品正文和最新快照未能一一匹配。")
    coverage = {row["doc_uid"]: row for row in tables["coverage"] if row["platform"] == "weibo"}
    comments, media = defaultdict(list), defaultdict(set)
    for row in tables["comments"]:
        if row["platform"] == "weibo":
            comments[row["doc_uid"]].append(datetime.fromisoformat(row["created_at"]))
    for row in tables["media"]:
        for uid in row["doc_uids"]:
            media[uid].add(row["type"])

    cohorts = {tuple(row["name"].split(" / ", 1)): row["cohort_id"] for row in population["cohorts"]}
    leaders = defaultdict(list)
    for user in population["users"]:
        if user["role"] == "opinion_leader":
            leaders[user["cohort_id"]].append(user)
    publisher_ids = {
        cohort_id: max(members, key=lambda user: user["profile"]["activity_level"])["user_id"]
        for cohort_id, members in leaders.items()
    }
    pilot_ids = {item["metadata"]["doc_uid"] for item in population["contents"]}

    cases = []
    for row in metrics:
        uid = row["doc_uid"]
        post = posts[uid]
        published = datetime.fromisoformat(post["publish_time"])
        snapshot = datetime.fromisoformat(row["snapshot_at"])
        minutes = (snapshot - published).total_seconds() / 60
        if not MIN_AGE_MINUTES <= minutes < MAX_AGE_MINUTES:
            continue
        tags = next(((main, sub, label.removeprefix(f"{main}/{sub}/"))
                     for label in post["candidate_labels"] for main, sub in cohorts
                     if label.startswith(f"{main}/{sub}/")), None)
        if tags is None:
            raise ValueError(f"作品 {uid} 的候选标签无法映射到微博圈层。")
        title = (post["title"] or "").strip()
        body = (post["text"] or "").strip()
        if "video" in media[uid] or title.endswith("的微博视频"):
            modality = "short_video"
        elif "image" in media[uid]:
            modality = "image_text"
        else:
            modality = "text"
        timing_status, first_comment = comment_timing(coverage[uid], row["comment"], published, snapshot, comments[uid])
        observed = {key: row[field] for key, field in OUTCOMES.items()}
        if any(type(value) is not int or value < 0 for value in observed.values()):
            raise ValueError(f"作品 {uid} 的观察计数缺失或无效。")
        cases.append({
            "doc_uid": uid, "topic": tags[0], "subtopic": tags[1],
            "published_at": post["publish_time"], "publish_day": published.date().isoformat(),
            "snapshot_at": row["snapshot_at"], "observation_minutes": minutes, "publish_hour": published.hour,
            "publisher_id": publisher_ids[cohorts[tags[:2]]],
            "prior_pilot": uid in pilot_ids, "observed": observed,
            "captured_comments": len(comments[uid]), "comment_timing_status": timing_status,
            "observed_first_comment_minutes": first_comment,
            "content": {
                "content_id": "wb-" + uid, "modality": modality, "stance": 0.0,
                "title": (title or body or tags[0])[:300], "text": (body or title or tags[0])[:20000],
                "metadata": {"doc_uid": uid, "weibo_topics": list(tags)},
            },
        })
    cases.sort(key=lambda case: (case["published_at"], case["doc_uid"]))
    return cases, assign_splits(cases)


def set_population(population):
    global _population
    _population = {
        **population, "dataset_id": "weibo-delivery-v1-backtest",
        "event": {"event_id": "weibo-history-backtest", "title": "微博历史作品批量回测",
                  "fact_anchor": "每次只运行一条历史作品。原帖发布文字与候选标签为输入。"},
    }
    _population.pop("evaluation_reference", None)


def run_case(content, publisher_id, publish_hour, minutes, random_seed):
    dataset = dict(_population, contents=[content])
    request = {
        "dataset_id": dataset["dataset_id"], "platform_id": "weibo", "engine": AGENT_ENGINE,
        "content_id": content["content_id"], "publisher_ids": [publisher_id], "random_seed": random_seed,
        "recommendation_parameters": {"mode": WEIBO_RECOMMENDATION_MODE},
        "activity_parameters": {"mode": "hawkes_circadian_v1", "start_hour": publish_hour},
        "time_parameters": {"step_minutes": STEP_MINUTES, "half_life_minutes": HALF_LIFE_MINUTES,
                            "duration_minutes": minutes},
    }
    result = run_simulation(dataset, request)
    summary = result["summary"]
    assert summary["simulated_duration_minutes"] == minutes and summary["initial_publishers"] == 1
    assert not result["metadata"]["llm_used"]
    posts = result["propagation"]["posts"]
    seed_id, = (row["post_id"] for row in posts if row["action"] == "seed")
    first = min((row["elapsed_minutes"] for row in posts
                 if row["action"] == "comment" and row["parent_post_id"] == seed_id), default=None)
    return {
        "random_seed": random_seed, "engine_version": result["metadata"]["engine_version"],
        "model_parameters": result["metadata"]["opinion_parameters"],
        "seed_interactions": summary["seed_post_interactions"],
        "first_comment_minutes": first,
        "simulated_users": summary["total_activated_users"], "simulated_contacts": summary["simulated_contacts"],
        "simulated_impressions": summary["simulated_impressions"],
    }


def seed_for(doc_uid, index, base_seed):
    digest = hashlib.sha256(f"{base_seed}:{doc_uid}:{index}".encode()).digest()
    return int.from_bytes(digest[:4], "big")


def collect_runs(cases, population, repeats, seed, workers, output):
    checkpoints = output / "checkpoints"
    checkpoints.mkdir(exist_ok=True)
    by_post, remaining = defaultdict(dict), []
    total = len(cases) * repeats
    for case_index, case in enumerate(cases):
        for index in range(1, repeats + 1):
            path = checkpoints / f"{case_index:04d}-{index:02d}.json"
            random_seed = seed_for(case["doc_uid"], index, seed)
            if path.is_file():
                row = read_json(path)
                if row["doc_uid"] != case["doc_uid"] or row["random_seed"] != random_seed:
                    raise ValueError(f"检查点与本次样本或种子不一致：{path}")
                by_post[case["doc_uid"]][index] = row
            else:
                remaining.append((case, index, path, random_seed))

    done = total - len(remaining)
    print(f"任务 {total} 次，已有 {done} 次，需运行 {len(remaining)} 次。", flush=True)
    if remaining:
        with ProcessPoolExecutor(max_workers=workers, initializer=set_population, initargs=(population,)) as pool:
            pending = {}
            for case, index, path, random_seed in remaining:
                future = pool.submit(run_case, case["content"], case["publisher_id"], case["publish_hour"],
                                     case["observation_minutes"], random_seed)
                pending[future] = (case["doc_uid"], index, path)
            for future in as_completed(pending):
                uid, index, path = pending.pop(future)
                row = {"doc_uid": uid, "replicate": index, **future.result()}
                write_json(path, row)
                by_post[uid][index] = row
                done += 1
                if done % 36 == 0 or done == total:
                    print(f"已完成 {done}/{total} 次仿真。", flush=True)
    return {uid: [row for _, row in sorted(rows.items())] for uid, rows in by_post.items()}


def distribution(values):
    positive = [value for value in values if value > 0]
    return {
        "n": len(values), "zero_n": len(values) - len(positive), "zero_rate": 1 - len(positive) / len(values),
        "mean": fmean(values), "median": median(values),
        "positive_n": len(positive), "positive_median": median(positive) if positive else None,
    }


def count_comparison(cases, runs, outcome):
    observed = [case["observed"][outcome] for case in cases]
    samples = [[run["seed_interactions"][outcome] for run in runs[case["doc_uid"]]] for case in cases]
    predicted = [fmean(values) for values in samples]
    absolute_errors = [abs(a - b) for a, b in zip(observed, predicted)]
    positive_errors = [e for a, e in zip(observed, absolute_errors) if a > 0]
    zero_by_replicate = [sum(value == 0 for value in values) / len(cases) for values in zip(*samples)]
    actual = distribution(observed)
    simulated = distribution([x for values in samples for x in values])
    return {
        "observed": actual, "simulated": simulated, "zero_rate_delta": simulated["zero_rate"] - actual["zero_rate"],
        "simulated_zero_rate_by_seed_index": zero_by_replicate,
        "signed_mean_error": fmean(b - a for a, b in zip(observed, predicted)),
        "mean_absolute_error": fmean(absolute_errors),
        "zero_forecast_mean_absolute_error": fmean(observed),
        "observed_positive_mean_absolute_error": fmean(positive_errors) if positive_errors else None,
    }


def timing_comparison(cases, runs):
    eligible = [case for case in cases if case["observed_first_comment_minutes"] is not None]
    simulated, observed, errors = [], [], []
    all_missed = 0
    for case in eligible:
        actual = case["observed_first_comment_minutes"]
        observed.append(actual)
        times = [run["first_comment_minutes"] for run in runs[case["doc_uid"]]]
        valid_times = [value for value in times if value is not None]
        all_missed += not valid_times
        simulated.extend(valid_times)
        errors.extend(value - actual for value in valid_times)
    return {
        "coverage_status": dict(Counter(case["comment_timing_status"] for case in cases)),
        "eligible_posts": len(eligible),
        "candidate_pairs": sum(len(runs[case["doc_uid"]]) for case in eligible),
        "matched_pairs": len(errors), "posts_without_simulated_comment_in_any_seed": all_missed,
        "observed_median_minutes": median(observed) if observed else None,
        "observed_within_first_simulation_step": sum(value < STEP_MINUTES for value in observed),
        "simulated_median_minutes_when_present": median(simulated) if simulated else None,
        "paired_median_signed_error_minutes": median(errors) if errors else None,
        "paired_mean_absolute_error_minutes": fmean(abs(error) for error in errors) if errors else None,
    }


def summarize(cases, runs):
    buckets = defaultdict(list)
    for case in cases:
        buckets["all"].append(case)
        buckets[case["split"]].append(case)
        buckets[case["split"] + " / " + case["topic"]].append(case)
    return {
        label: {
            "posts": len(rows),
            "simulations": sum(len(runs[case["doc_uid"]]) for case in rows),
            "counts": {outcome: count_comparison(rows, runs, outcome) for outcome in OUTCOMES},
            "first_comment_time": timing_comparison(rows, runs),
        } for label, rows in buckets.items()
    }


def write_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def export_rows(cases, runs, output):
    posts, rows = [], []
    for case in cases:
        shared = {key: case[key] for key in (
            "doc_uid", "split", "topic", "subtopic", "published_at", "snapshot_at", "observation_minutes",
            "publisher_id", "captured_comments", "comment_timing_status", "observed_first_comment_minutes",
        )}
        shared.update(modality=case["content"]["modality"],
                      **{"observed_" + key: value for key, value in case["observed"].items()})
        replicates = runs[case["doc_uid"]]
        per_post = dict(shared)
        for outcome in OUTCOMES:
            values = [run["seed_interactions"][outcome] for run in replicates]
            per_post.update({
                f"simulated_{outcome}_mean": fmean(values), f"simulated_{outcome}_min": min(values),
                f"simulated_{outcome}_max": max(values), f"simulated_{outcome}_zero_runs": values.count(0),
            })
        per_post["simulations_with_first_comment"] = sum(run["first_comment_minutes"] is not None for run in replicates)
        posts.append(per_post)
        for run in replicates:
            rows.append({
                **shared, **{key: run[key] for key in ("replicate", "random_seed", "simulated_users",
                                                        "simulated_contacts", "simulated_impressions")},
                **{"simulated_" + key: value for key, value in run["seed_interactions"].items()},
                "simulated_first_comment_minutes": run["first_comment_minutes"],
            })
    write_csv(output / "posts.csv", posts)
    write_csv(output / "runs.csv", rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--population", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=min(6, os.cpu_count() or 1))
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seed", type=int, default=20261206)
    args = parser.parse_args()
    if min(args.workers, args.repeats) < 1:
        parser.error("--workers 和 --repeats 至少为 1。")

    tables, sources = read_delivery(args.archive)
    population = read_json(args.population)
    cases, cutoff = prepare_cases(tables, population)
    metadata = {
        "archive": args.archive.name, "members": sources,
        "population": population["dataset_id"], "population_sha256": hashlib.sha256(args.population.read_bytes()).hexdigest(),
        "population_users": len(population["users"]), "base_seed": args.seed, "repeats": args.repeats,
        "snapshot_age_minutes": [MIN_AGE_MINUTES, MAX_AGE_MINUTES], "upper_bound_inclusive": False,
        "step_minutes": STEP_MINUTES, "half_life_minutes": HALF_LIFE_MINUTES, "holdout_start_date": cutoff,
        "engine": AGENT_ENGINE, "recommendation": WEIBO_RECOMMENDATION_MODE,
        "code_sha256": {name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in ENGINE_FILES},
        "splits": {case["doc_uid"]: case["split"] for case in cases},
    }
    args.output.mkdir(parents=True, exist_ok=True)
    manifest = args.output / "manifest.json"
    if manifest.exists() and read_json(manifest) != metadata:
        parser.error("输出目录属于不同输入或代码版本，请使用新目录。")
    write_json(manifest, metadata)
    print(f"入选 {len(cases)} 条作品，按 {cutoff} 留出：{dict(Counter(case['split'] for case in cases))}", flush=True)
    runs = collect_runs(cases, population, args.repeats, args.seed, args.workers, args.output)
    export_rows(cases, runs, args.output)
    summary = {
        "metadata": metadata,
        "comparisons": summarize(cases, runs),
        "interpretation": {
            "observed": "每条原帖在记录时间的微博平台累计值。播放和收藏在本批微博作品中缺观测。",
            "simulation": "每条原帖由本主题固定合成意见领袖首发。比较直接关联首发帖的互动，各轮随真实快照时长截止。",
            "mae": "每帖先对不同随机种子的模拟计数取均值，再与该帖快照比较。",
            "zero_rate": "观测以不同帖子为单位，仿真以帖子和随机种子的组合为单位。",
            "comment_timing": "仅使用评论行数和时间范围均与观测相符的样本。未出现模拟首评的复跑单独计数。",
            "holdout": "留出按发帖日期预先确定，当前未做参数拟合。合成人群兴趣来源于同批交付数据。",
        },
    }
    write_json(args.output / "summary.json", summary)
    print(args.output / "summary.json")


if __name__ == "__main__":
    main()
