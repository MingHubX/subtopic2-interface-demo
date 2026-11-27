"""Build a reproducible, explicitly synthetic opinion-diffusion demonstration.

The distributions and coefficients below are scenario assumptions, not estimates
from a platform. Profiles affect the generated graph/probabilities only: the
runtime engine still reads opinions, message stances, edges, and request settings.
"""

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import random
from statistics import mean

from contracts import MAX_REQUEST_BYTES, validate_dataset, validate_simulation

GENERATOR_VERSION = "structured-opinion-demo-2.0"
DEFAULT_SEED = 20261031
ROOT = Path(__file__).resolve().parent
COHORTS = [
    ("local_livelihood", "本地民生关注圈", 64),
    ("visitor_discussion", "省外出游讨论圈", 52),
    ("tourism_services", "文旅服务从业圈", 44),
    ("transport_attention", "交通出行关注圈", 36),
    ("culture_sharing", "文化内容传播圈", 28),
    ("public_info", "公共资讯交流圈", 16),
]
REGIONS = ["昆明市", "大理州", "丽江市", "西双版纳州", "云南其他地区", "云南省外"]
PROBABILITY_FORMULA = "clip(0.04 + 0.35*target_activity + 0.25*relationship_strength + 0.15*source_activity, 0.02, 0.70)"
ASSUMPTIONS = [
    "所有账号、内容、用户属性、关系、态度及概率均为合成，不是平台采样或用户调查。",
    "圈层大小、角色比例、混合态度分布和各项系数是机制演示假设，未据真实平台估计。",
    "圈层内连接倾向高于跨圈层连接；少量桥接者可连接不同圈层，保留部分互惠关系。",
    "角色和个体抽样权重使潜在影响出度不均匀；没有拟合或声称满足某个幂律指数。",
    "每个圈层均包含对合成旅游案例的正面、中性观望和负面评价；圈层标签不决定用户态度。",
    "活跃度和关系强度在生成阶段影响网络及接触概率；profile本身不新增运行时行为机制。",
    "概率表示抽象轮次中的单次模拟接触机会，不是实际曝光率、阅读率或转发率。",
    "没有为传播规模挑选种子或反向调节参数；默认模拟种子与数据生成种子分开保存。",
    "地区标签仅用于云南背景的合成描述，跨圈层分布且不决定态度或连接权重，不是实际行政人群样本。",
]


def _clip(value, lower, upper):
    return max(lower, min(upper, value))


def _quantile(values, fraction):
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def _distribution(values):
    return {
        "min": min(values), "p10": round(_quantile(values, .10), 5),
        "p25": round(_quantile(values, .25), 5), "median": round(_quantile(values, .50), 5),
        "p75": round(_quantile(values, .75), 5), "p90": round(_quantile(values, .90), 5),
        "max": max(values), "mean": round(mean(values), 5),
    }


def _opinion(rng, cluster_offset):
    draw = rng.random()
    if draw < .42:
        value = rng.gauss(.52, .23)
    elif draw < .70:
        value = rng.gauss(-.50, .24)
    else:
        value = rng.gauss(.01, .18)
    return round(_clip(value + cluster_offset, -.98, .98), 3)


def _weighted_sources(rng, target, users, count):
    """An exponential race samples without replacement, in stable input order."""
    candidates = []
    for source in users:
        if source["user_id"] == target["user_id"]:
            continue
        within = source["cohort_id"] == target["cohort_id"]
        proximity = 1 - abs(source["opinion"] - target["opinion"]) / 2
        bridge = source["profile"]["bridge_member"] or target["profile"]["bridge_member"]
        affinity = 12.0 if within else (1.7 if bridge else 1.0)
        weight = source["profile"]["reach_weight"] * affinity * (.65 + 1.3 * proximity)
        priority = -math.log1p(-rng.random()) / weight
        candidates.append((priority, source["user_id"], source))
    candidates.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in candidates[:count]]


def _edge(rng, source, target, *, reciprocal_strength=None):
    within = source["cohort_id"] == target["cohort_id"]
    if reciprocal_strength is not None:
        kind = "reciprocal_interaction"
        strength = _clip(reciprocal_strength + rng.gauss(0, .06), .08, .95)
    elif within and rng.random() < .28:
        kind = "frequent_interaction"
        strength = .4 + .55 * rng.betavariate(4, 2)
    elif source["role"] == "media":
        kind = "broadcast_subscription"
        strength = .12 + .43 * rng.betavariate(2, 2)
    elif within:
        kind = "shared_interest"
        strength = .22 + .58 * rng.betavariate(2.5, 2)
    elif source["profile"]["bridge_member"] or target["profile"]["bridge_member"]:
        kind = "cross_cohort_bridge"
        strength = .18 + .42 * rng.betavariate(2, 2)
    else:
        kind = "occasional_link"
        strength = .05 + .35 * rng.betavariate(1.5, 2.5)
    strength = round(strength, 4)
    probability = _clip(.04 + .35 * target["profile"]["activity_level"]
                        + .25 * strength + .15 * source["profile"]["activity_level"], .02, .70)
    return {
        "source_user_id": source["user_id"], "target_user_id": target["user_id"],
        "activation_probability": round(probability, 5),
        "metadata": {"relationship_type": kind, "relationship_strength": strength,
                     "cross_cohort": not within, "synthetic": True},
    }


def _weak_components(users, edges):
    adjacency = {user["user_id"]: set() for user in users}
    for edge in edges:
        a, b = edge["source_user_id"], edge["target_user_id"]
        adjacency[a].add(b)
        adjacency[b].add(a)
    unseen, sizes = set(adjacency), []
    while unseen:
        frontier = [min(unseen)]
        unseen.remove(frontier[0])
        size = 0
        while frontier:
            current = frontier.pop()
            size += 1
            for neighbor in sorted(adjacency[current]):
                if neighbor in unseen:
                    unseen.remove(neighbor)
                    frontier.append(neighbor)
        sizes.append(size)
    return sorted(sizes, reverse=True)


def _stance_bins(users):
    values = [user["opinion"] for user in users]
    return {"negative_below_minus_0_2": sum(value < -.2 for value in values),
            "neutral_minus_0_2_to_0_2": sum(-.2 <= value <= .2 for value in values),
            "positive_above_0_2": sum(value > .2 for value in values)}


def build_demo(seed=DEFAULT_SEED, *, population=240):
    """Return independent dataset, request and audit dictionaries for one seed."""
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= 2**32 - 1:
        raise ValueError("seed must be an integer in 0..4294967295")
    if type(population) is not int or population not in (240, 500, 2000):
        raise ValueError("supported demo populations are 240, 500 and 2000")
    scale = population // 500
    cohort_layout = COHORTS if population == 240 else [
        (cid, name, size * scale) for (cid, name, _), size in zip(COHORTS, (134, 108, 92, 75, 58, 33))
    ]
    generator_version = GENERATOR_VERSION if population == 240 else f"structured-opinion-demo-3.0-{population}"
    rng = random.Random(seed)
    # Adding descriptive geography must not perturb the graph/opinion stream.
    descriptor_rng = random.Random(seed ^ 0x59554E4E)
    cohorts = [{"cohort_id": cid, "name": name,
                "metadata": {"synthetic": True, "membership_basis": "人工设定的主兴趣关系圈，不是用户真实身份"}}
               for cid, name, _ in cohort_layout]
    slots = [cid for cid, _, size in cohort_layout for _ in range(size)]
    rng.shuffle(slots)
    local_index = slots.index("public_info")
    slots[0], slots[local_index] = slots[local_index], slots[0]
    # The first publisher is reserved as a media account below.
    role_counts = (7, 18, 14, 200) if population == 240 else (17 * scale - 1, 38 * scale, 29 * scale, 416 * scale)
    roles = [role for role, count in zip(("media", "opinion_leader", "community_organizer", "audience"), role_counts)
             for _ in range(count)]
    rng.shuffle(roles)
    roles.insert(0, "media")
    bridge_indices = set(rng.sample(range(population), 16 if population == 240 else 33 * scale))
    offsets = {cid: rng.uniform(-.07, .07) for cid, _, _ in cohort_layout}
    interests = {cid: name.removesuffix("圈") for cid, name, _ in cohort_layout}
    role_scale = {"audience": 1.0, "community_organizer": 3.5, "opinion_leader": 5.0, "media": 9.0}
    role_names = {"audience": "讨论用户", "community_organizer": "社群组织者", "opinion_leader": "文旅话题作者", "media": "文旅资讯号"}
    users = []
    for i, (cid, role) in enumerate(zip(slots, roles), 1):
        activity = .03 + .92 * rng.betavariate(1.2, 3.2)
        if role != "audience":
            activity = .2 + .75 * rng.betavariate(2.8, 2.1)
        reach = _clip(role_scale[role] * rng.lognormvariate(0, .75), .12, 45)
        if i == 1:
            activity, reach = .72, 28.0
        users.append({
            "user_id": f"u{i:03}",
            "display_name": "合成·滇云文旅资讯01" if i == 1 else f"合成·滇云{role_names[role]}{i:03}",
            "cohort_id": cid, "role": role, "opinion": _opinion(rng, offsets[cid]),
            "profile": {"activity_level": round(activity, 4), "reach_weight": round(reach, 4),
                        "bridge_member": i - 1 in bridge_indices, "interests": [interests[cid], "云南文旅公共服务"],
                        "region": descriptor_rng.choices(REGIONS, weights=[25, 14, 12, 10, 19, 20])[0],
                        "occupation_context": descriptor_rng.choice(["普通讨论参与者（合成）", "文旅服务从业者（合成）", "交通出行服务参与者（合成）", "文化内容创作者（合成）"]),
                        "description": "云南背景的虚构账号。活跃度和潜在影响权重是合成无量纲参数；地区与职业标签仅作描述，不是真实人口调查或额外运行时行为。"},
        })

    # Reserve a few contrasting positions in every community. Their identities
    # are sampled at random, independently of role, to avoid uniform group views.
    for cid, _, _ in cohort_layout:
        members = [user for user in users if user["cohort_id"] == cid]
        for user, interval in zip(rng.sample(members, 3), [(-.85, -.35), (-.15, .15), (.35, .85)]):
            user["opinion"] = round(rng.uniform(*interval), 3)

    edges = {}
    for target in users:
        incoming = int(_clip(round(rng.gammavariate(2.5, 3.2)) + round(4 * target["profile"]["activity_level"]), 2, 22))
        for source in _weighted_sources(rng, target, users, incoming):
            edge = _edge(rng, source, target)
            edges[(source["user_id"], target["user_id"])] = edge
    user_map = {user["user_id"]: user for user in users}
    for (source, target), edge in sorted(list(edges.items())):
        if (target, source) not in edges and rng.random() < .08:
            edges[(target, source)] = _edge(rng, user_map[target], user_map[source], reciprocal_strength=edge["metadata"]["relationship_strength"])
    relations = [edges[key] for key in sorted(edges)]
    dataset_id = f"synthetic-yunnan-opinion-v2-{seed}" if population == 240 else f"synthetic-yunnan-opinion-v3-{population}-{seed}"
    dataset = {
        "schema_version": "1.0", "dataset_id": dataset_id,
        "data_version": f"structured-synthetic-v2-seed-{seed}" if population == 240 else f"structured-synthetic-v3-{population}-seed-{seed}",
        "provenance": {"kind": "synthetic", "source": generator_version,
                       "description": f"云南旅游正负面舆论的结构化合成演示：虚构旅游案例、{population}个虚构账号、6个不等规模讨论圈层。用户属性、地区、评价、关系和概率均由固定规则生成，不是云南真实人群或平台样本，未经实证校准。",
                       "metadata": {"generator_version": generator_version, "generation_seed": seed, "empirically_calibrated": False}},
        "platform": {"platform_id": "synthetic-yunnan-tourism-network", "name": "云南旅游讨论网络（合成）"},
        "event": {"event_id": "synthetic-yunnan-tourism-experience-v2", "title": "云南旅游体验的正负面讨论（合成案例）",
                  "fact_anchor": "【合成案例】某次虚构假日，一条位于云南、未对应任何真实景区或企业的虚构旅游线路，引发关于风光文化、接驳等待、费用说明和服务沟通的不同体验讨论。本案例不是实际投诉、违法事件、真实公告或实测记录。统一态度轴为‘对本合成云南旅游案例／目的地体验的总体评价’：-1为负面评价，0为中性观望，+1为正面评价；不得把该虚构线路的评价推及全省或所有云南旅游。",
                  "metadata": {"opinion_axis": {"negative_label": "负面评价", "neutral_label": "中性观望", "positive_label": "正面评价", "description": "对本合成云南旅游案例的总体评价，不代表对所有云南旅游的真实判断"}}},
        "contents": [
            {"content_id": "content-001", "modality": "text", "title": "正面体验：风光文化让我愿意推荐这条线路", "stance": .8,
             "text": "【合成案例】这次假日在云南的一条虚构旅游线路，风光和文化体验给我留下了好印象，服务沟通中也感受到耐心。接驳和费用说明还有改善空间，但整体体验让我愿意推荐给朋友。这只是本合成案例中的个人评价，不代表所有游客或所有云南旅游线路。",
             "metadata": {"synthetic": True, "manual_label": "positive", "score_source": "manual_scenario_setting", "stance_assignment": "人工设定的正面评价分数；未从文本自动识别"}},
            {"content_id": "content-002", "modality": "text", "title": "中性讨论：把不同体验环节分开看", "stance": .05,
             "text": "【合成案例】关于这条云南虚构旅游线路，有人喜欢风光文化，也有人提到接驳等待、费用说明和服务沟通的问题。我想把不同环节分开看，等更多信息后再作整体判断。一次线路体验不能直接代表整个云南的旅游服务。",
             "metadata": {"synthetic": True, "manual_label": "neutral", "score_source": "manual_scenario_setting", "stance_assignment": "人工设定的中性观望分数；未从文本自动识别"}},
            {"content_id": "content-003", "modality": "text", "title": "负面体验：接驳等待和说明不清让我暂不推荐", "stance": -.65,
             "text": "【合成案例】这次云南虚构旅游线路的接驳排队打乱了安排，费用说明不够清楚，服务沟通也没能及时回应疑问，整体体验不理想。虽然风光文化有吸引力，我目前仍不推荐这条线路，希望先改进这些环节。这里谈的是虚构个案，不指实际投诉、违法行为，也不推及全省。",
             "metadata": {"synthetic": True, "manual_label": "negative", "score_source": "manual_scenario_setting", "stance_assignment": "人工设定的负面评价分数；未从文本自动识别"}},
        ],
        "cohorts": cohorts, "users": users, "relations": relations,
        "metadata": {"generator_version": generator_version, "generation_seed": seed,
                     "scenario_assumptions": list(ASSUMPTIONS), "contact_probability_formula": PROBABILITY_FORMULA,
                     "runtime_feature_usage": "模型直接读取生成后的边概率、opinion和stance；profile和role不单独触发新的运行时规则。"},
    }
    request = {"dataset_id": dataset_id, "content_id": "content-001", "publisher_ids": ["u001"],
               "steps": 12, "random_seed": 20261029, "engine": "ic_deffuant_demo",
               "scenario_name": "云南旅游正负舆论合成演示",
               "opinion_parameters": {"confidence_threshold": .5, "convergence_rate": .25,
                                      "endorse_probability": .6, "criticize_probability": .2},
               "time_parameters": {"step_minutes": 30, "half_life_minutes": 180}}
    dataset = validate_dataset(dataset)
    request = validate_simulation(request, dataset)
    canonical = json.dumps(dataset, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    in_degree = Counter(edge["target_user_id"] for edge in relations)
    out_degree = Counter(edge["source_user_id"] for edge in relations)
    pairs = set(edges)
    cross = sum(edge["metadata"]["cross_cohort"] for edge in relations)
    reciprocal_edges = sum((target, source) in pairs for source, target in pairs)
    components = _weak_components(users, relations)
    audit = {
        "generator_version": generator_version, "generation_seed": seed,
        "data_kind": "synthetic", "empirically_calibrated": False, "dataset_id": dataset_id,
        "dataset_sha256": hashlib.sha256(canonical).hexdigest(),
        "opinion_axis": dict(dataset["event"]["metadata"]["opinion_axis"]),
        "assumptions": list(ASSUMPTIONS), "contact_probability_formula": PROBABILITY_FORMULA,
        "population": {"users": len(users), "cohorts": len(cohorts), "contents": len(dataset["contents"]),
                       "roles": dict(sorted(Counter(user["role"] for user in users).items())),
                       "regions": dict(sorted(Counter(user["profile"]["region"] for user in users).items())),
                       "opinion_bins": _stance_bins(users), "initial_opinion": _distribution([user["opinion"] for user in users]),
                       "activity_level": _distribution([user["profile"]["activity_level"] for user in users]),
                       "by_cohort": [{"cohort_id": cid, "name": name, "users": size,
                                      "opinion_bins": _stance_bins([user for user in users if user["cohort_id"] == cid])}
                                     for cid, name, size in cohort_layout]},
        "network": {"directed_edges": len(relations), "self_loops": 0, "duplicate_edges": 0,
                    "directed_density": len(relations) / (len(users) * (len(users) - 1)),
                    "within_cohort_edges": len(relations) - cross, "cross_cohort_edges": cross,
                    "cross_cohort_fraction": cross / len(relations),
                    "reciprocal_directed_edges": reciprocal_edges,
                    "reciprocity_fraction": reciprocal_edges / len(relations),
                    "relationship_types": dict(sorted(Counter(edge["metadata"]["relationship_type"] for edge in relations).items())),
                    "in_degree": _distribution([in_degree[user["user_id"]] for user in users]),
                    "out_degree": _distribution([out_degree[user["user_id"]] for user in users]),
                    "zero_out_degree_users": sum(out_degree[user["user_id"]] == 0 for user in users),
                    "isolated_users": sum(in_degree[user["user_id"]] + out_degree[user["user_id"]] == 0 for user in users),
                    "weak_component_sizes": components,
                    "top_out_degree": [{"user_id": uid, "role": user_map[uid]["role"], "out_degree": count}
                                       for uid, count in sorted(out_degree.items(), key=lambda item: (-item[1], item[0]))[:10]],
                    "default_publisher_out_degree": out_degree["u001"]},
        "contact_probability": _distribution([edge["activation_probability"] for edge in relations]),
        "limits": {"serialized_dataset_bytes": len((json.dumps(dataset, ensure_ascii=False, indent=2) + "\n").encode("utf-8")),
                   "max_request_bytes": MAX_REQUEST_BYTES},
        "interpretation": "这些统计只描述云南背景的合成样例，不是云南行政人群、实际平台或现实社交网络测量值；单次仿真结果与真实传播预测能力无等价关系。",
    }
    return dataset, request, audit


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="合成数据生成种子；与仿真随机种子分开")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "data", help="仅写入三份合成样例文件的目录")
    args = parser.parse_args(argv)
    try:
        dataset, request, audit = build_demo(args.seed)
    except ValueError as error:
        parser.error(str(error))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for filename, payload in [("sample_opinion_dataset.json", dataset),
                              ("sample_opinion_simulation.json", request),
                              ("sample_opinion_audit.json", audit)]:
        (args.output_dir / filename).write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"dataset_id": dataset["dataset_id"], "users": audit["population"]["users"],
                      "relations": audit["network"]["directed_edges"],
                      "cross_cohort_fraction": audit["network"]["cross_cohort_fraction"],
                      "output_dir": str(args.output_dir)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
