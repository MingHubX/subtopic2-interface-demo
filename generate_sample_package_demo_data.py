#!/usr/bin/env python3
"""Adapt the delivered Xiaohongshu content sample to the maintained demo.

The source package does not contain users, relations, cohorts or behavior logs.
This adapter therefore keeps the existing synthetic Xiaohongshu
network unchanged and replaces only the event/content side of the dataset.
"""

import argparse
import json
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from contracts import validate_dataset
from generate_platform_demo_data import DEMO_POPULATION, SOURCE_PROFILE_FILE


PACKAGE_NAME = "课题二_01_02_07_三平台样本包_v1"
DEFAULT_OUTPUT = SOURCE_PROFILE_FILE.with_name(f"yunnan_travel_outfit_mixed_{DEMO_POPULATION}.json")


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _count(value):
    if value in (None, ""):
        return None
    return int(value)


def _published_at(raw_record):
    value = raw_record.get("time")
    if not isinstance(value, (int, float)):
        return None
    return datetime.fromtimestamp(value / 1000.0, ZoneInfo("Asia/Shanghai")).isoformat()


def build_dataset(root):
    package_root = root / PACKAGE_NAME
    package = _load(package_root / "input.json")
    source_profiles = validate_dataset(_load(root / SOURCE_PROFILE_FILE))
    source_profile_id = source_profiles["dataset_id"]
    profile_revision = source_profiles["data_version"].removeprefix("xiaohongshu-synthetic-profile-")

    source_content = next(item for item in package["contents"] if item["platform_id"] == "xhs")
    provenance_id = source_content["provenance_ids"][0]
    source_provenance = next(item for item in package["provenance"] if item["provenance_id"] == provenance_id)
    raw_record = _load(package_root / source_provenance["source_record"])

    dataset = deepcopy(source_profiles)
    package_version = package["dataset"]["data_version"]
    dataset["dataset_id"] = f"mixed-xiaohongshu-yunnan-outfit-sample-{profile_revision}"
    dataset["data_version"] = f"real-content-synthetic-users-{package_version}-{profile_revision}"
    dataset["provenance"] = {
        "kind": "mixed",
        "source": PACKAGE_NAME + "/input.json + " + str(SOURCE_PROFILE_FILE),
        "description": (
            "作品正文、公开视频和采集时点公开互动总量来自课题二三平台样本包中的小红书记录；"
            "用户画像、圈层、关系、初始态度及传播概率来自同版本小红书合成样例。"
            "样本包没有提供逐用户行为日志、真实用户画像或真实关系网络。"
        ),
        "metadata": {
            "source_package_dataset_id": package["dataset"]["dataset_id"],
            "source_package_data_version": package_version,
            "source_content_id": source_content["content_id"],
            "source_profile_dataset_id": source_profile_id,
            "real_content": True,
            "synthetic_users": True,
            "synthetic_relations": True,
            "behavior_logs_supplied": False,
            "empirically_calibrated": False,
            "catalog_data_kind": "synthetic",
        },
    }
    dataset["event"] = {
        "event_id": "xhs-yunnan-travel-outfit-note-6b017c5b",
        "title": "小红书云南旅行穿搭店铺推荐内容传播实验",
        "fact_anchor": (
            "【真实内容样本、非事实核验】样本包收录一条题为《一般人不告诉的9家云南旅行穿搭》的"
            "小红书公开视频作品，主题涉及云南旅行、穿搭和店铺分享。样本包记录了采集时点的公开"
            "点赞、收藏与分享总量，但未提供曝光、逐用户互动、评论明细、用户画像或关系网络。"
            "本实验统一态度轴为对该类旅行穿搭推荐内容的接受与推荐意愿：-1表示排斥或不感兴趣，"
            "0表示中性，+1表示接受或愿意推荐；该轴及用户初始值均为工程设定。"
        ),
        "metadata": {
            "source_content_id": source_content["content_id"],
            "native_id": source_content["native_id"],
            "source_platform_id": "xhs",
            "sample_is_representative": False,
            "semantic_fields_supplied_by_package": False,
        },
    }
    dataset["contents"] = [{
        "content_id": source_content["content_id"],
        "modality": "short_video",
        "title": source_content["title"],
        "text": source_content["text"],
        "stance": 0.6,
        "metadata": {
            "source_platform_id": "xhs",
            "native_id": source_content["native_id"],
            "source_url": source_provenance["source_url"].split("?", 1)[0],
            "source_content_id": source_content["content_id"],
            "published_at": _published_at(raw_record),
            "observed_range": package["governance"]["observed_range"],
            "masked_author": {
                "creator_hash": raw_record.get("creator_hash"),
                "nickname": raw_record.get("nickname"),
            },
            "observed_engagement": {
                "liked_count": _count(raw_record.get("liked_count")),
                "collected_count": _count(raw_record.get("collected_count")),
                "comment_count": _count(raw_record.get("comment_count")),
                "share_count": _count(raw_record.get("share_count")),
                "comment_count_missing": raw_record.get("comment_count") in (None, ""),
            },
            "duration_seconds": source_content["processing"]["video_duration_sec"],
            "recommendation_topics": ["云南旅行", "旅行穿搭", "女装", "店铺分享", "购物分享"],
            "visual_tags": ["服装店铺", "女装榜单", "购物页面"],
            "tag_derivation": "人工整理标题话题并参考未经人工校正的OCR，仅供仿真检索",
            "stance_assignment": "根据推荐型正文人工设为+0.6，仅用于实验态度轴，不是源数据标签",
            "asr_status": source_content["processing"]["asr"]["status"],
            "ocr_reviewed": False,
            "asset_paths": [item["path"] for item in source_content["assets"]],
        },
    }]
    dataset["metadata"] = {
        "adapter_version": "sample-package-xhs-adapter-2.0",
        "source_profile_dataset_id": source_profile_id,
        "users_relations_and_cohorts_reused_unchanged": True,
        "initial_opinions_reinterpreted_for_new_axis": True,
        "scenario_assumptions": [
            "只替换事件和作品内容；用户、圈层、关系、兴趣、活跃度和概率不作调整。",
            "初始态度数值沿用同批合成用户，并重新解释为对旅行穿搭推荐内容的接受程度。",
            "公开互动总量仅保存在内容元数据中，不转换为逐用户行为日志。",
            "视频像素、音频和OCR不进入当前模型推理；推荐主要读取标题、正文和人工主题标签。",
            "本结果用于工程联调和机制演示，不是小红书真实传播预测。",
        ],
        "platform_binding": source_profiles["metadata"]["platform_binding"],
    }
    profile_basis = source_profiles["metadata"].get("public_profile_basis")
    if profile_basis is not None:
        dataset["metadata"]["public_profile_basis"] = profile_basis
    return validate_dataset(dataset)


def main(argv=None):
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=root / DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    dataset = build_dataset(root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(dataset, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "path": str(args.output),
        "dataset_id": dataset["dataset_id"],
        "content_id": dataset["contents"][0]["content_id"],
        "users": len(dataset["users"]),
        "relations": len(dataset["relations"]),
        "content_source": "observed_public_sample",
        "user_network_source": "synthetic_reused_unchanged",
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
