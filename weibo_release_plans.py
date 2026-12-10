#!/usr/bin/env python3
"""Convert the delivery archive into independently runnable Weibo plans."""

import argparse
from collections import defaultdict
from datetime import datetime
import hashlib
import json
from pathlib import Path

from activity_model import MODE as ACTIVITY_MODE
from contracts import MAX_DURATION_MINUTES, OLLAMA_ENGINE, TIME_DEFAULTS
from platform_registry import WEIBO_RECOMMENDATION_MODE


PLAN_FILE = Path("data/local/weibo/release_plans/weibo-release-plans-v2.json")
POPULATION_FILE = Path("data/synthetic/weibo/populations/weibo-synthetic-55100-20261208.json.gz")
PLAN_DATA_VERSION = "delivery-v1-release-plan-2"
DEFAULT_DURATION_MINUTES = 3 * 1440
SNAPSHOT_FIELDS = ("snapshot_at", "like", "share", "comment", "collect", "play")
COHORT_BY_SUBCATEGORY = {
    ("娱乐八卦", "综艺音乐"): "娱乐明星圈",
    ("娱乐八卦", "影视动态"): "娱乐明星圈",
    ("娱乐八卦", "明星八卦"): "娱乐明星圈",
    ("前沿科技", "硬核前沿"): "科技数码圈",
    ("前沿科技", "人工智能"): "科技数码圈",
    ("前沿科技", "互联网/数码"): "科技数码圈",
    ("生活潮流", "健康养生"): "健康医疗圈",
    ("生活潮流", "房产汽车"): "汽车交通圈",
    ("生活潮流", "文旅出行"): "生活消费圈",
    ("体育赛事", "综合体育"): "体育运动圈",
    ("体育赛事", "球类运动"): "体育运动圈",
    ("体育赛事", "电竞游戏"): "游戏电竞圈",
}


def cohort_bindings(cohorts):
    by_name = {cohort["name"]: cohort["cohort_id"] for cohort in cohorts}
    bindings = {tuple(name.split(" / ", 1)): cohort_id
                for name, cohort_id in by_name.items() if " / " in name}
    for category, name in COHORT_BY_SUBCATEGORY.items():
        if name in by_name:
            bindings.setdefault(category, by_name[name])
    return by_name, bindings


def build_library(archive_path, population):
    from weibo_backtest import comment_timing, read_delivery

    tables, sources = read_delivery(archive_path)
    posts = [row for row in tables["posts"] if row["platform"] == "weibo"]
    ids = {row["doc_uid"] for row in posts}
    joined = {}
    for name in ("metrics", "coverage"):
        rows = [row for row in tables[name] if row["platform"] == "weibo"]
        joined[name] = {row["doc_uid"]: row for row in rows}
        if len(rows) != len(posts) or joined[name].keys() != ids or len(ids) != len(posts):
            raise ValueError(f"微博原帖与 {name} 未能按 doc_uid 一一匹配")

    comments, media = defaultdict(list), defaultdict(set)
    for row in tables["comments"]:
        if row["platform"] == "weibo":
            comments[row["doc_uid"]].append(datetime.fromisoformat(row["created_at"]))
    for row in tables["media"]:
        for uid in row["doc_uids"]:
            media[uid].add(row["type"])

    cohort_names, cohorts = cohort_bindings(population["cohorts"])
    leaders = defaultdict(list)
    for user in population["users"]:
        if user["role"] == "opinion_leader":
            leaders[user["cohort_id"]].append(user)
    publishers = {
        cohort: max(users, key=lambda user: (user["profile"]["activity_level"], user["user_id"]))["user_id"]
        for cohort, users in leaders.items()
    }

    plans = []
    for post in sorted(posts, key=lambda row: (row["publish_time"], row["doc_uid"]), reverse=True):
        uid = post["doc_uid"]
        metrics = joined["metrics"][uid]
        published = datetime.fromisoformat(post["publish_time"])
        snapshot = datetime.fromisoformat(metrics["snapshot_at"])
        observation_minutes = (snapshot - published).total_seconds() / 60
        aligned = 1 <= observation_minutes <= MAX_DURATION_MINUTES
        sampled_tags = post["candidate_labels"]
        match = next(((main, sub, label.removeprefix(f"{main}/{sub}/"), cohort_id)
                      for label in sampled_tags for (main, sub), cohort_id in cohorts.items()
                      if label.startswith(f"{main}/{sub}/")), None)
        if match is None:
            raise ValueError(f"微博 {uid} 的标签无法映射到仿真圈层")
        main, sub, topic, cohort_id = match
        if sub == "房产汽车" and topic in ("各地房价", "买房攻略"):
            cohort_id = cohort_names.get("生活消费圈", cohort_id)
        title, body = (post["title"] or "").strip(), (post["text"] or "").strip()
        if "video" in media[uid] or title.endswith("的微博视频"):
            modality = "short_video"
        elif "image" in media[uid]:
            modality = "image_text"
        else:
            modality = "text"
        timing_status, first_comment = comment_timing(
            joined["coverage"][uid], metrics["comment"], published, snapshot, comments[uid],
        )
        content = {
            "content_id": "wb-" + uid, "modality": modality, "stance": 0.0,
            "title": (title or body)[:300], "text": body or title,
            "metadata": {
                "doc_uid": uid, "native_id": str(post["native_id"]), "source_url": post["url"],
                "publish_time": post["publish_time"], "candidate_labels": sampled_tags,
                "weibo_topics": [main, sub, topic],
                "observed_interaction_snapshot": {key: metrics[key] for key in SNAPSHOT_FIELDS},
                "observed_first_comment_minutes": first_comment, "comment_timing_status": timing_status,
            },
        }
        identity = json.dumps([PLAN_DATA_VERSION, population["dataset_id"], population["data_version"], content],
                              ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        fingerprint = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12]
        request = {
            "dataset_id": f"weibo-delivery-v1-plan-{uid}-{fingerprint}", "content_id": content["content_id"],
            "platform_id": "weibo", "engine": OLLAMA_ENGINE,
            "scenario_name": ("微博历史原帖 · " + content["title"])[:200],
            "publisher_ids": [publishers[cohort_id]],
            "time_parameters": {
                **TIME_DEFAULTS, "duration_minutes": observation_minutes if aligned else DEFAULT_DURATION_MINUTES,
            },
            "activity_parameters": {"mode": ACTIVITY_MODE, "start_hour": published.hour},
            "recommendation_parameters": {"mode": WEIBO_RECOMMENDATION_MODE},
            "llm_parameters": {
                "provider": "deepseek", "model": "deepseek-flash", "decision_architecture": "posim_bdi",
                "max_calls": None, "max_output_tokens": 768,
            },
        }
        plans.append({"content": content, "request": request, "snapshot_window_aligned": aligned})

    return {
        "schema_version": "1.0", "archive": archive_path.name, "source_members": sources,
        "data_version": PLAN_DATA_VERSION,
        "population_dataset_id": population["dataset_id"], "population_data_version": population["data_version"],
        "plans": plans,
    }


def plan_index(library):
    items = []
    for plan in library["plans"]:
        content = plan["content"]
        meta = content["metadata"]
        items.append({
            "content_id": content["content_id"], "title": content["title"],
            "publish_time": meta["publish_time"], "source_url": meta["source_url"],
            "native_id": meta["native_id"],
            "candidate_labels": meta["candidate_labels"],
        })
    return {"items": items}


def plan_dataset(library, population, plan):
    if (population["dataset_id"], population["data_version"]) != (
        library["population_dataset_id"], library["population_data_version"],
    ):
        raise ValueError("微博方案库和仿真人群版本不匹配，请重新生成方案库")
    content = plan["content"]
    return {
        "schema_version": population["schema_version"], "platform": population["platform"],
        "dataset_id": plan["request"]["dataset_id"], "data_version": library.get("data_version", "delivery-v1-release-plan-1"),
        "provenance": {
            "kind": "mixed", "source": library["archive"],
            "description": "微博原帖与互动快照来自课题一交付。初始发布者为匹配圈层的高活跃仿真用户。",
            "metadata": {"real_content": True, "synthetic_users": True, "synthetic_relations": True},
        },
        "event": {
            "event_id": content["content_id"], "title": content["title"],
            "fact_anchor": "使用一条历史微博原帖作为首发内容，观察模拟用户的传播行为。",
        },
        "contents": [content], "cohorts": population["cohorts"],
        "users": population["users"], "relations": population["relations"],
        "metadata": {
            "release_plan": plan["request"], "snapshot_window_aligned": plan["snapshot_window_aligned"],
        },
    }


def main():
    from server import read_json, write_json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--population", type=Path, default=POPULATION_FILE)
    parser.add_argument("--output", type=Path, default=PLAN_FILE)
    args = parser.parse_args()
    library = build_library(args.archive, read_json(args.population))
    write_json(args.output, library)
    aligned = sum(plan["snapshot_window_aligned"] for plan in library["plans"])
    print(f"已生成 {len(library['plans'])} 条微博发布方案，{aligned} 条使用快照观察窗。")


if __name__ == "__main__":
    main()
