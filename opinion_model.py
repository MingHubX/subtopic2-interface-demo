"""IC message cascade with a Deffuant-inspired, one-sided opinion update.

Inputs to this module have already been normalized by contracts.py. Contacts,
publication, and attitude change are separate simulated events. This is a
synchronous, multiple-message extension, not symmetric pairwise Deffuant.
"""

import hashlib
import json
import math
import random

from opinion_scale import PERSONAL_SCALE, neutral_points, profile_opinion_parameters, to_personal, to_reference


ENGINE_VERSION = "ic-deffuant-demo-1.1"


def _mean(values):
    return math.fsum(values) / len(values)


def run_opinion_simulation(dataset, request, progress_callback=None):
    users = {user["user_id"]: user for user in dataset["users"]}
    ordered = sorted(users)
    population = len(ordered)
    content = next(item for item in dataset["contents"] if item["content_id"] == request["content_id"])
    parameters = dict(request["opinion_parameters"])
    personal_scale = request.get("stance_perception") == PERSONAL_SCALE
    neutral_by_user = neutral_points(users, personal_scale)
    overrides, personal_parameters = profile_opinion_parameters(users, parameters)
    time_parameters = dict(request["time_parameters"]) if "time_parameters" in request else None
    step_minutes = time_parameters["step_minutes"] if time_parameters else None

    def time_fields(step):
        if time_parameters is None:
            return {}
        elapsed = step * step_minutes
        # Use an exponent compatible with Python 3.10. Underflow at very old
        # ages safely produces zero, rather than a non-finite probability.
        freshness = 2.0 ** (-elapsed / time_parameters["half_life_minutes"])
        return {"elapsed_minutes": elapsed, "freshness_factor": freshness}

    initial = {uid: users[uid]["opinion"] for uid in ordered}
    opinions = dict(initial)
    contacts_per_user = dict.fromkeys(ordered, 0)
    updates_per_user = dict.fromkeys(ordered, 0)
    adjacency = {uid: [] for uid in ordered}
    base_probabilities = {}
    for edge in dataset["relations"]:
        adjacency[edge["source_user_id"]].append((edge["target_user_id"], edge["activation_probability"]))
        base_probabilities[(edge["source_user_id"], edge["target_user_id"])] = edge["activation_probability"]
    for neighbors in adjacency.values():
        neighbors.sort(key=lambda item: item[0])

    seeds = set(request["publisher_ids"])
    activated_at = {uid: 0 for uid in seeds}
    parent = {uid: None for uid in seeds}
    depth = {uid: 0 for uid in seeds}
    messages = {uid: content["stance"] for uid in seeds}
    actions = {uid: "seed" for uid in seeds}
    frontier = sorted(seeds)
    edges = []
    events = []
    simulated_contacts = 0
    extinct_step = None
    seed = request.get("random_seed")
    rng = random.SystemRandom() if seed is None else random.Random(seed)

    def opinion_snapshot(step, contact_count, update_count):
        reference_scores = [to_reference(opinions[uid], neutral_by_user[uid]) for uid in ordered]
        return {
            "step": step,
            "mean_opinion": _mean(reference_scores),
            "mean_absolute_opinion": _mean([abs(score) for score in reference_scores]),
            "changed_users": sum(opinions[uid] != initial[uid] for uid in ordered),
            "contact_count": contact_count,
            "updates": update_count,
            **time_fields(step),
        }

    times = [{"step": 0, "new_activated_users": len(seeds), "cumulative_activated_users": len(seeds),
              "active_spreaders": len(seeds), "activation_rate": len(seeds) / population,
              **time_fields(0)}]
    opinion_times = [opinion_snapshot(0, 0, 0)]
    if progress_callback:
        progress_callback(0, request["steps"])

    for step in range(1, request["steps"] + 1):
        timing = time_fields(step)
        before = dict(opinions)
        incoming = {}
        # A source publishes once. Its outgoing edges are contact opportunities,
        # including contacts to people who already published this message.
        for source in frontier:
            for target, probability in adjacency[source]:
                if time_parameters is not None:
                    probability *= timing["freshness_factor"]
                if rng.random() < probability:
                    stance = messages[source]
                    perceived = to_personal(stance, neutral_by_user[target])
                    incoming.setdefault(target, []).append((source, probability, stance, perceived))

        pending = {}
        step_contacts = sum(len(items) for items in incoming.values())
        simulated_contacts += step_contacts
        step_updates = 0
        for target in sorted(incoming):
            received = sorted(incoming[target], key=lambda item: item[0])
            contacts_per_user[target] += len(received)
            response = personal_parameters.get(target, parameters)
            epsilon = response["confidence_threshold"]
            mu = response["convergence_rate"]
            alpha = response["endorse_probability"]
            beta = response["criticize_probability"]

            # Decisions use the opinion at the start of this round. Once a
            # publication succeeds, further contacts can still affect attitude.
            if target not in activated_at:
                for source, contact_probability, stance, perceived in received:
                    alignment = max(0.0, min(1.0, 1.0 - abs(before[target] - perceived) / 2.0))
                    endorse = alpha * alignment
                    criticize = beta * (1.0 - alignment)
                    draw = rng.random()
                    if draw < endorse:
                        action, published_stance = "endorse", stance
                    elif draw < endorse + criticize:
                        action = "criticize"
                        published_stance = to_reference(before[target], neutral_by_user[target])
                    else:
                        continue
                    pending[target] = (source, contact_probability, endorse + criticize,
                                       stance, action, published_stance)
                    break

            accepted = []
            for _, _, _, perceived in received:
                distance = abs(before[target] - perceived)
                # Decimal inputs can put a mathematically equal boundary a
                # few floating-point units above epsilon (e.g. .8 - .2).
                if distance <= epsilon or math.isclose(distance, epsilon, rel_tol=0.0, abs_tol=1e-12):
                    accepted.append(perceived)
            accepted_mean = _mean(accepted) if accepted else None
            after = before[target]
            if accepted:
                # All accepted messages in the round get equal weight. The
                # clamp only protects the finite opinion range from roundoff.
                after = max(-1.0, min(1.0, before[target] + mu * (accepted_mean - before[target])))
            opinions[target] = after
            if after != before[target]:
                updates_per_user[target] += 1
                step_updates += 1
            events.append({
                "target": target, "step": step,
                "opinion_before": before[target], "opinion_after": after,
                "contact_count": len(received), "accepted_message_count": len(accepted),
                "accepted_mean_stance": accepted_mean,
                **timing,
            })

        for target in sorted(pending):
            source, contact_probability, action_probability, stance, action, published_stance = pending[target]
            activated_at[target] = step
            parent[target] = source
            depth[target] = depth[source] + 1
            messages[target] = published_stance
            actions[target] = action
            edges.append({
                "source": source, "target": target, "step": step,
                "kind": "simulated_activation",
                "probability": contact_probability * action_probability,
                "contact_probability": contact_probability,
                "action_probability": action_probability,
                "action": action, "message_stance": stance,
                **({"base_contact_probability": base_probabilities[(source, target)], **timing}
                   if time_parameters is not None else {}),
            })
        frontier = sorted(pending)
        if not frontier and extinct_step is None:
            extinct_step = step
        times.append({"step": step, "new_activated_users": len(frontier),
                      "cumulative_activated_users": len(activated_at), "active_spreaders": len(frontier),
                      "activation_rate": len(activated_at) / population, **timing})
        opinion_times.append(opinion_snapshot(step, step_contacts, step_updates))
        if progress_callback:
            progress_callback(step, request["steps"])

    nodes = [{
        "id": uid, "label": users[uid]["display_name"], "cohort_id": users[uid]["cohort_id"],
        "role": users[uid]["role"], "activated": uid in activated_at,
        "activated_at_step": activated_at.get(uid), "parent_user_id": parent.get(uid),
        "depth": depth.get(uid), "initial_opinion": initial[uid], "final_opinion": opinions[uid],
        "message_stance": messages.get(uid), "propagation_action": actions.get(uid),
        **({"activated_at_minutes": activated_at[uid] * step_minutes if uid in activated_at else None}
           if time_parameters is not None else {}),
    } for uid in ordered]
    cohorts = []
    for cohort in sorted(dataset["cohorts"], key=lambda item: item["cohort_id"]):
        members = [uid for uid in ordered if users[uid]["cohort_id"] == cohort["cohort_id"]]
        active = [uid for uid in members if uid in activated_at]
        cohorts.append({
            "cohort_id": cohort["cohort_id"], "name": cohort["name"], "population_users": len(members),
            "activated_users": len(active), "activation_rate": len(active) / len(members) if members else None,
            "first_activation_step": min((activated_at[uid] for uid in active), default=None),
            "seed_users": sum(uid in seeds for uid in members),
        })
    growth = times[1:]
    largest_growth = max(item["new_activated_users"] for item in growth)
    peak = next((item["step"] for item in growth if item["new_activated_users"] == largest_growth), None) if largest_growth else None
    canonical = json.dumps(dataset, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return {
        "summary": {
            "population_users": population, "initial_publishers": len(seeds),
            "total_activated_users": len(activated_at), "newly_activated_users": len(activated_at) - len(seeds),
            "activation_rate": len(activated_at) / population, "peak_step": peak,
            "max_depth": max(depth.values()),
            "cross_cohort_transmissions": sum(users[edge["source"]]["cohort_id"] != users[edge["target"]]["cohort_id"] for edge in edges),
            "steps_completed": request["steps"], "requested_steps": request["steps"],
            "extinct_step": extinct_step, "finished_reason": "extinct" if extinct_step is not None else "horizon_reached",
            "real_exposure_users": None, "views": None,
            "opinion_changed_users": sum(opinions[uid] != initial[uid] for uid in ordered),
            "initial_mean_opinion": opinion_times[0]["mean_opinion"],
            "final_mean_opinion": opinion_times[-1]["mean_opinion"],
            "simulated_contacts": simulated_contacts,
            "endorse_transmissions": sum(edge["action"] == "endorse" for edge in edges),
            "criticize_transmissions": sum(edge["action"] == "criticize" for edge in edges),
            **({"simulated_duration_minutes": request["steps"] * step_minutes,
                "peak_time_minutes": peak * step_minutes if peak is not None else None,
                "extinct_time_minutes": extinct_step * step_minutes if extinct_step is not None else None,
                "final_freshness_factor": time_fields(request["steps"])["freshness_factor"]}
               if time_parameters is not None else {}),
        },
        "timeseries": {"time_unit": "step", "step_zero_includes_publishers": True, "items": times,
                       **({"elapsed_time_unit": "minute", "step_minutes": step_minutes}
                          if time_parameters is not None else {})},
        "graph": {"graph_type": "simulated_activation_forest", "nodes": nodes, "edges": edges},
        "cohorts": {"population_scope": "imported_users", "deduplication_key": "user_id", "membership_rule": "one_primary_cohort_per_user", "items": cohorts},
        "opinions": {
            "model": "deffuant_inspired_one_sided", "parameters": parameters, "content_stance": content["stance"],
            **({"stance_perception": PERSONAL_SCALE} if personal_scale else {}),
            "items": [{"user_id": uid, "initial_opinion": initial[uid], "final_opinion": opinions[uid],
                       "opinion_change": opinions[uid] - initial[uid], "contact_count": contacts_per_user[uid],
                       "update_count": updates_per_user[uid],
                       **({"opinion_neutral_point": neutral_by_user[uid]} if personal_scale else {}),
                       **({"opinion_parameter_overrides": overrides[uid]} if uid in overrides else {})} for uid in ordered],
            "timeseries": opinion_times, "events": events,
        },
        "metadata": {
            "schema_version": "1.0", "engine": request["engine"], "engine_version": ENGINE_VERSION,
            "result_kind": "simulation", "data_kind": dataset["provenance"]["kind"],
            "data_provenance_description": dataset["provenance"]["description"],
            "dataset_id": dataset["dataset_id"], "data_version": dataset["data_version"],
            "dataset_sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
            "event_id": dataset["event"]["event_id"], "platform_id": dataset["platform"]["platform_id"],
            "content_id": content["content_id"], "content_modality": content["modality"],
            "scenario_name": request["scenario_name"], "publisher_ids": request["publisher_ids"],
            **({"random_seed": seed} if seed is not None else {}),
            "requested_steps": request["steps"], "time_unit": "step",
            "content_effect_modeled": True, "opinion_effect_modeled": True, "text_semantics_modeled": False,
            "profile_effect_modeled": personal_scale or bool(overrides), "behavior_rules_applied": False,
            "opinion_parameters": parameters,
            **({"stance_perception": PERSONAL_SCALE} if personal_scale else {}),
            **({"time_parameters": time_parameters, "time_decay_modeled": True,
                "elapsed_time_unit": "minute"} if time_parameters is not None else {}),
            "limitations": [
                "本结果为IC与Deffuant思想结合的机制演示，未调用NDlib、OASIS或大模型，尚未用真实数据校准。",
                "接收者单向更新；同轮可接受消息取均值后同步更新，不是原始Deffuant的双方对称更新。",
                "边上的activation_probability在此引擎中表示模拟接触概率；每个首次发布者只沿每条出边尝试一次。",
                "模拟接触、发表行为与态度改变分开；已经发表的用户仍可改变态度，但不重复激活或再次发表。",
                "行为使用轮初态度；赞同传播沿用消息参考分，反驳传播以用户轮初态度对应的参考分作为新帖立场，不生成文本。"
                if personal_scale else "行为使用轮初态度；赞同传播沿用消息立场，反驳传播以用户轮初态度作为新帖立场的数值代理，不生成文本。",
                "个人量尺使用用户中立点和内容参考分计算数值解读；文字、模态、事实锚点与角色不自动改变概率。"
                if personal_scale else
                ("使用帖子参考分与接收者的数值态度。" if overrides else
                 "只有显式数值态度与内容立场参与计算，文字、模态、事实锚点、角色与画像不自动改变概率。"),
                *(["接纳门槛、态度调整比例和两种传播倾向优先使用接收者画像中的显式值，缺项回退到场景默认值。"]
                  if overrides else []),
                "成功父边的probability是接触概率乘以该次接触下两类传播行为的合计概率，不是实际曝光或真实转发率。",
                "传播图只记录首次成功发表的父边；态度事件另行保留，不构成现实因果证据。",
                *([
                    "每步时长与信息半衰期是场景假设；仿真分钟不代表已经校准的真实传播速度，输入态度与参数仍须独立估计和验证。",
                    "同一原始信息从种子首发时刻计龄；转发或反驳不重置年龄，单次模拟接触概率乘以2的负(经过时间/半衰期)次幂。",
                    "时间衰减仅减少模拟接触机会；接触后的传播决策与态度调整比例不重复衰减，态度分值本身不会随时间自动归零。",
                    "无新发表后，后续轮次保持激活与态度状态并补齐，但信息新鲜度继续按场景时间下降。",
                ] if time_parameters is not None else [
                    "仿真轮次不对应真实时间；无新发表后，后续轮次保持状态并补齐；输入态度与参数均须单独估计和验证。",
                ]),
            ],
        },
    }
