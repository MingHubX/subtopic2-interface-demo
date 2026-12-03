#!/usr/bin/env python3
"""生成包含同一事件本地观测曲线的微博仿真输入。"""

import argparse
import csv
import json
import random
from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from contracts import validate_dataset
from generate_qwen_demo_data import WEDDING_CONTENT, WEDDING_EVENT
from platform_registry import WEIBO_RECOMMENDATION_MODE


ROOT = Path(__file__).resolve().parent
DEFAULT_SEED = 20261203
POPULATION = 5000
DATA_DIRECTORY = ROOT / "data/synthetic/weibo"
SOURCE_TABLE = DATA_DIRECTORY / "weibo_profile_sources.csv"
COHORTS = {
    "wb-wedding": ("婚礼与祝福", "情感颜值"),
    "wb-mutual-aid": ("到场与互助", "社会热点"),
    "wb-customs": ("餐食与礼俗", "社会热点"),
    "wb-travel": ("婚车与出行", "汽车数码"),
    "wb-verification": ("真实性与流量", "科技财经"),
    "wb-organization": ("婚礼组织与现场", "社会热点"),
}
INTERESTS = (
    "娱乐明星", "社会热点", "幽默搞笑", "影视剧综", "体育赛事",
    "游戏动漫", "情感颜值", "时尚美妆", "科技财经", "汽车数码",
)
PROFILE_FIELDS = ("gender", "age_group", "education_level", "occupation")


def profile_quotas():
    """Match published marginal weights with largest-remainder rounding."""
    groups = defaultdict(list)
    with SOURCE_TABLE.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            groups[row["profile_field"]].append(row)
    if set(groups) != set(PROFILE_FIELDS):
        raise ValueError("微博画像来源表的字段不完整")
    quotas, sources = {}, {}
    for field, rows in groups.items():
        source = rows[0]
        denominator = int(source["denominator"])
        categories = [item["category"] for item in rows]
        weights = [int(item["weight"]) for item in rows]
        if (len(set(categories)) != len(rows) or any(weight <= 0 for weight in weights)
                or sum(weights) != denominator
                or any(item["denominator"] != source["denominator"] or item["source_url"] != source["source_url"]
                       for item in rows)):
            raise ValueError(f"微博画像来源表的 {field} 配额无效")
        shares = [divmod(POPULATION * weight, denominator) for weight in weights]
        counts = [whole for whole, _ in shares]
        order = sorted(range(len(rows)), key=lambda index: (-shares[index][1], index))
        for index in order[:POPULATION - sum(counts)]:
            counts[index] += 1
        quotas[field] = dict(zip(categories, counts))
        sources[field] = {key: source[key] for key in ("source_year", "source_url")}
    return quotas, sources


def shuffled_values(counts, rng):
    values = [category for category, count in counts.items() for _ in range(count)]
    rng.shuffle(values)
    return values


def make_users(quotas, rng):
    demographics = {
        field: shuffled_values(quotas[field], rng)
        for field in ("gender", "age_group", "occupation")
    }
    education = quotas["education_level"].copy()
    postgraduates = education.pop("硕士及以上")
    older_slots = [index for index, age in enumerate(demographics["age_group"]) if age != "22岁及以下"]
    graduate_slots = set(rng.sample(older_slots, postgraduates))
    remaining_education = iter(shuffled_values(education, rng))
    count, remainder = divmod(POPULATION, len(COHORTS))
    memberships = list(COHORTS) * count + list(COHORTS)[:remainder]
    rng.shuffle(memberships)
    users = []
    for index, cohort_id in enumerate(memberships):
        topic, public_interest = COHORTS[cohort_id]
        gender, age, occupation = (demographics[key][index] for key in ("gender", "age_group", "occupation"))
        degree = "硕士及以上" if index in graduate_slots else next(remaining_education)
        activity = round(rng.betavariate(2, 3), 3)
        interests = [topic, public_interest, rng.choice([label for label in INTERESTS if label != public_interest])]
        users.append({
            "user_id": f"wb5000-u{index + 1:04d}",
            "display_name": f"微博仿真用户{index + 1:04d}",
            "cohort_id": cohort_id,
            "role": rng.choices(("audience", "opinion_leader", "media"), weights=(94, 5, 1))[0],
            "opinion": round(rng.uniform(-0.8, 0.8), 3),
            "profile": {
                "gender": gender, "age_group": age, "education_level": degree,
                "occupation": occupation, "occupation_context": occupation,
                "interests": interests, "activity_level": activity,
                "identity_description": f"仿真画像。{age}，{gender}，{degree}，工作或在读类别为{occupation}。主要讨论{topic}。",
            },
        })
    return users


def make_relations(users, rng):
    in_cohort = defaultdict(list)
    for user in users:
        in_cohort[user["cohort_id"]].append(user["user_id"])
    outside = {
        cohort: [user["user_id"] for user in users if user["cohort_id"] != cohort]
        for cohort in in_cohort
    }
    relations = []
    for user in users:
        target = user["user_id"]
        cohort = user["cohort_id"]
        same_group = [source for source in rng.sample(in_cohort[cohort], 5) if source != target][:4]
        for source in same_group + rng.sample(outside[cohort], 2):
            relations.append({
                "source_user_id": source,
                "target_user_id": target,
                "activation_probability": round(rng.uniform(0.20, 0.65), 3),
            })
    return relations


def build_weibo_profile_dataset(seed=DEFAULT_SEED):
    rng = random.Random(seed)
    quotas, sources = profile_quotas()
    users = make_users(quotas, rng)
    content = deepcopy(WEDDING_CONTENT)
    topic_cohorts = ("wb-wedding", "wb-mutual-aid", "wb-verification", "wb-organization")
    content["metadata"]["weibo_topics"] = [COHORTS[key][0] for key in topic_cohorts]
    dataset = {
        "schema_version": "1.0",
        "dataset_id": f"weibo-zhaotong-wedding-5000-{seed}",
        "data_version": f"weibo-public-profile-v1-{seed}",
        "platform": {"platform_id": "weibo", "name": "微博"},
        "event": deepcopy(WEDDING_EVENT),
        "contents": [content],
        "provenance": {
            "kind": "mixed",
            "description": (
                "5,000 名仿真用户的年龄与性别参考微博公开统计，学历参考 2024 年发表的 206 份问卷，"
                "职业类别参考 2016 年发表的 250 份问卷，仅作情景参考。"
                "个体属性、关系与行为参数由仿真规则生成。"
            ),
            "source": "微博平台统计、微博用户问卷与事件公开报道",
            "metadata": {"real_content": True, "synthetic_users": True, "synthetic_relations": True},
        },
        "cohorts": [{"cohort_id": key, "name": topic + "讨论圈"} for key, (topic, _) in COHORTS.items()],
        "users": users,
        "relations": make_relations(users, rng),
        "metadata": {
            "generator_version": "weibo-public-profile-v1",
            "generation_seed": seed,
            "platform_binding": {"platform_id": "weibo", "recommendation_mode": WEIBO_RECOMMENDATION_MODE},
            "public_profile_basis": {
                "source_table": SOURCE_TABLE.name,
                "sources": sources,
                "target_counts": quotas,
                "joint_distribution_observed": False,
                "interest_taxonomy_source": "https://data.weibo.com/report/reportDetail?id=473",
            },
            "scenario_assumptions": [
                "年龄、性别、学历和职业按各自的公开边际配额分配，22 岁及以下组不分配硕士及以上学历。",
                "每位用户有 4 条同圈层和 2 条跨圈层的模拟接收关系。",
                "兴趣标签分配、态度及活跃度为仿真设定，观察活动只用于结果对照。",
            ],
        },
    }
    return validate_dataset(dataset)


def attach_weibo_observation(dataset, directory):
    with (directory / "coverage.json").open(encoding="utf-8") as stream:
        coverage = json.load(stream)
    posts = coverage["posts"]
    if (dataset["platform"]["platform_id"] != "weibo"
            or dataset["event"]["event_id"] != WEDDING_EVENT["event_id"]
            or coverage["event"] != "云南昭通小小徐婚礼"
            or not posts
            or any(urlsplit(post["url"]).hostname not in {"weibo.com", "m.weibo.cn", "www.weibo.com"}
                   for post in posts)):
        raise ValueError("观测来源须为同一昭通婚礼事件的微博数据")
    start, end = (datetime.fromisoformat(value) for value in coverage["reference_window"])
    interval = timedelta(minutes=10)
    first_bin = None
    points = []
    with (directory / "activity_10min.csv").open(encoding="utf-8-sig", newline="") as stream:
        for index, row in enumerate(csv.DictReader(stream)):
            left = start + index * interval
            if (datetime.fromisoformat(row["time"]) != left
                    or datetime.fromisoformat(row["end_time"]) != left + interval
                    or row["repost"] != ""):
                raise ValueError("观测文件须使用连续的 10 分钟窗口，缺失的转发列须为空")
            original, comment = int(row["original"]), int(row["comment"])
            if original and first_bin is None:
                first_bin = left
            if first_bin is None:
                if comment:
                    raise ValueError("观测起点之前有评论，无法按首发时间对齐")
                continue
            points.append(dict(elapsed_minutes=len(points) * 10, original=original, repost=None, comment=comment))
    if (first_bin is None or first_bin + len(points) * interval != end
            or sum(point["original"] for point in points) != len(posts)
            or sum(point["comment"] for point in points) != coverage["visible_comments_in_reference_window"]):
        raise ValueError("曲线窗口或活动合计与覆盖报告不一致")

    result = deepcopy(dataset)
    observed_version = datetime.fromisoformat(coverage["captured_at_range"][0]).strftime("%Y%m%d%H%M%S")
    result["dataset_id"] = f"{dataset['dataset_id']}-obs-{observed_version}"
    result["data_version"] = f"{dataset['data_version']}-obs-{observed_version}"
    result["provenance"]["description"] += (
        "本地微博样本仅提供观测曲线，用于同时窗的发帖和评论比较。"
    )
    result["evaluation_reference"] = {"hotness": {
        "platform_id": "weibo",
        "event_id": result["event"]["event_id"],
        "bin_minutes": 10,
        "source": "local:weibo/" + directory.name + "/activity_10min.csv",
        "source_description": "昭通婚礼微博个人帖样本。时间轴以第一条样本原帖所在的时间格起算，转发时间缺失。",
        "points": points,
        "metadata": {
            "observed_start": first_bin.isoformat(), "observed_end_exclusive": end.isoformat(),
            "original_posts": len(posts), "visible_comments": coverage["visible_comments_in_reference_window"],
        },
    }}
    return validate_dataset(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--observed-directory", type=Path, required=True, help="包含观测覆盖报告和活动曲线的目录")
    args = parser.parse_args()
    from server import write_json

    if not 0 <= args.seed <= 2**32 - 1:
        parser.error("--seed 必须在 0 到 4294967295 之间")
    dataset = attach_weibo_observation(build_weibo_profile_dataset(args.seed), args.observed_directory)
    target = ROOT / "data/local/weibo" / (dataset["dataset_id"] + ".json")
    write_json(target, dataset)
    print(target)


if __name__ == "__main__":
    main()
