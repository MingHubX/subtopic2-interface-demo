"""独立实现的同步独立级联演示模型，不调用 NDlib、OASIS 或大模型。

机制参考 NDlib 的 IndependentCascadesModel；增加确定性排序、每任务独立
随机数发生器及成功激活父边日志。输入概率是演示假设，不是由内容训练得到。
"""

import hashlib
import json
import random

from contracts import AGENT_ENGINE, OLLAMA_ENGINE, validate_dataset, validate_simulation
from opinion_model import ENGINE_VERSION as OPINION_ENGINE_VERSION, run_opinion_simulation

ENGINE_VERSION = "ic-demo-1.0"
AGENT_ENGINE_VERSION = "local-agent-demo-1.1"
OLLAMA_ENGINE_VERSION = "ollama-agent-demo-1.2"


def run_simulation(dataset, request, progress_callback=None, *, decision_callback=None, should_cancel=None, policy=None):

    dataset = validate_dataset(dataset)
    request = validate_simulation(request, dataset)
    if request["engine"] in (AGENT_ENGINE, OLLAMA_ENGINE):
        from agent_model import run_agent_simulation
        if request["engine"] == OLLAMA_ENGINE:
            return run_agent_simulation(dataset, request, progress_callback, policy=policy, decision_callback=decision_callback, should_cancel=should_cancel)
        if should_cancel is not None:
            return run_agent_simulation(dataset, request, progress_callback, should_cancel=should_cancel)
        return run_agent_simulation(dataset, request, progress_callback)
    if request["engine"] == "ic_deffuant_demo":
        return run_opinion_simulation(dataset, request, progress_callback)
    users = {x["user_id"]: x for x in dataset["users"]}
    ordered = sorted(users)
    adjacency = {uid: [] for uid in ordered}
    for edge in dataset["relations"]:
        adjacency[edge["source_user_id"]].append((edge["target_user_id"], edge["activation_probability"]))
    for outgoing in adjacency.values():
        outgoing.sort(key=lambda x: x[0])
    seeds = set(request["publisher_ids"])
    activated_at = {uid: 0 for uid in seeds}
    parent = {uid: None for uid in seeds}
    depth = {uid: 0 for uid in seeds}
    frontier = sorted(seeds)
    edges = []
    population = len(users)
    times = [{"step": 0, "new_activated_users": len(seeds), "cumulative_activated_users": len(seeds), "active_spreaders": len(seeds), "activation_rate": len(seeds) / population}]
    seed = request.get("random_seed")
    rng = random.SystemRandom() if seed is None else random.Random(seed)
    extinct_step = None
    if progress_callback:
        progress_callback(0, request["steps"])
    for step in range(1, request["steps"] + 1):
        pending = {}
        for source in frontier:
            for target, probability in adjacency[source]:
                # One attempt per directed edge while target remains inactive.
                # Successful pending targets are not attempted again this round.
                if target in activated_at or target in pending:
                    continue
                if rng.random() < probability:
                    pending[target] = (source, probability)
        for target in sorted(pending):
            source, probability = pending[target]
            activated_at[target] = step
            parent[target] = source
            depth[target] = depth[source] + 1
            edges.append({"source": source, "target": target, "step": step, "kind": "simulated_activation", "probability": probability})
        frontier = sorted(pending)
        if not frontier and extinct_step is None:
            extinct_step = step
        times.append({"step": step, "new_activated_users": len(frontier), "cumulative_activated_users": len(activated_at), "active_spreaders": len(frontier), "activation_rate": len(activated_at) / population})
        if progress_callback:
            progress_callback(step, request["steps"])

    nodes = [{"id": uid, "label": users[uid]["display_name"], "cohort_id": users[uid]["cohort_id"], "role": users[uid]["role"], "activated": uid in activated_at, "activated_at_step": activated_at.get(uid), "parent_user_id": parent.get(uid), "depth": depth.get(uid)} for uid in ordered]
    cohorts = []
    for cohort in sorted(dataset["cohorts"], key=lambda x: x["cohort_id"]):
        members = [uid for uid in ordered if users[uid]["cohort_id"] == cohort["cohort_id"]]
        active = [uid for uid in members if uid in activated_at]
        cohorts.append({"cohort_id": cohort["cohort_id"], "name": cohort["name"], "population_users": len(members), "activated_users": len(active), "activation_rate": len(active) / len(members) if members else None, "first_activation_step": min((activated_at[uid] for uid in active), default=None), "seed_users": sum(uid in seeds for uid in members)})
    # Exclude step 0 from the incremental propagation peak. If there is no new
    # activation after publication, there is no propagation peak.
    growth = times[1:]
    largest_growth = max(x["new_activated_users"] for x in growth)
    peak = next((x["step"] for x in growth if x["new_activated_users"] == largest_growth), None) if largest_growth else None
    content = next(x for x in dataset["contents"] if x["content_id"] == request["content_id"])
    canonical = json.dumps(dataset, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return {
        "summary": {
            "population_users": population,
            "initial_publishers": len(seeds),
            "total_activated_users": len(activated_at),
            "newly_activated_users": len(activated_at) - len(seeds),
            "activation_rate": len(activated_at) / population,
            "peak_step": peak,
            "max_depth": max(depth.values()),
            "cross_cohort_transmissions": sum(users[e["source"]]["cohort_id"] != users[e["target"]]["cohort_id"] for e in edges),
            "steps_completed": request["steps"],
            "requested_steps": request["steps"],
            "extinct_step": extinct_step,
            "finished_reason": "extinct" if extinct_step is not None else "horizon_reached",
            "real_exposure_users": None,
            "views": None,
        },
        "timeseries": {"time_unit": "step", "step_zero_includes_publishers": True, "items": times},
        "graph": {"graph_type": "simulated_activation_forest", "nodes": nodes, "edges": edges},
        "cohorts": {"population_scope": "imported_users", "deduplication_key": "user_id", "membership_rule": "one_primary_cohort_per_user", "items": cohorts},
        "metadata": {
            "schema_version": "1.0",
            "engine": request["engine"],
            "engine_version": ENGINE_VERSION,
            "result_kind": "simulation",
            "data_kind": dataset["provenance"]["kind"],
            "data_provenance_description": dataset["provenance"]["description"],
            "dataset_id": dataset["dataset_id"],
            "data_version": dataset["data_version"],
            "dataset_sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
            "event_id": dataset["event"]["event_id"],
            "platform_id": dataset["platform"]["platform_id"],
            "content_id": content["content_id"],
            "content_modality": content["modality"],
            "scenario_name": request["scenario_name"],
            "publisher_ids": request["publisher_ids"],
            **({"random_seed": seed} if seed is not None else {}),
            "requested_steps": request["steps"],
            "time_unit": "step",
            "content_effect_modeled": False,
            "profile_effect_modeled": False,
            "behavior_rules_applied": False,
            "limitations": [
                "本结果为简化独立级联仿真，当前未调用 NDlib、OASIS 或大模型。",
                "节点激活表示模型中的采纳或参与状态，不等于真实曝光、阅读、播放、点赞、转发或态度认同。",
                "内容、模态、事实锚点、角色和画像作为输入元数据保留，不直接改变本模型的激活概率。",
                "关系方向表示 source_user_id 可影响 target_user_id；概率由输入指定，尚未经真实平台数据校准。",
                "传播图仅记录本次模拟的成功激活父边，不是现实中的因果传播链；父边取决于固定遍历顺序。",
                "每步为抽象仿真轮次，不对应真实分钟或小时；传播停止后，曲线以零新增补齐到请求步数。",
                "圈层激活率分母仅为导入数据中的该圈层人数；空圈层的比例为 null。",
                "固定数据、参数、随机种子和引擎版本可复现结果，不代表真实传播预测能力。",
            ],
        },
    }
