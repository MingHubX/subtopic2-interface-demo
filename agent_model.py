"""Local agents with private bounded memory and an auditable post event forest.

Inputs are normalized by contracts.py. Rule and local Qwen policies share this
environment; only the explicitly selected Qwen policy calls local Ollama. The
first-participation forest remains a compatibility summary; propagation records
all posts and their actual, earlier delivery evidence, including repeated posts.
"""

import copy
import hashlib
import json
import math
import random

from agent_policy import ACTIONS, PUBLICATION_ACTIONS, RulePolicy

ENGINE_VERSION = "local-agent-demo-1.1"
OLLAMA_ENGINE_VERSION = "ollama-agent-demo-1.2"
MEMORY_KEYS = ("memory_id", "post_id", "observation_id", "source_user_id", "step",
               "stance", "importance", "summary")


def _mean(values):
    return math.fsum(values) / len(values)


def _profile(user):
    profile = user.get("profile")
    profile = profile if isinstance(profile, dict) else {}
    activity = profile.get("activity_level", 0.5)
    if isinstance(activity, bool) or not isinstance(activity, (int, float)) or not 0 <= activity <= 1:
        activity = 0.5
    interests = profile.get("interests", [])
    interests = sorted(set(item.strip() for item in interests if isinstance(item, str) and item.strip())) if isinstance(interests, list) else []
    return {"activity_level": float(activity), "interests": interests}


def _retrieve(memories, opinion, interests, step, count):
    ranked = []
    for memory in memories:
        item = dict(memory)
        overlap = len(set(interests) & set(item["topics"])) / max(1, len(interests))
        item["relevance"] = 0.7 * overlap + 0.3 * (1 - abs(opinion - item["stance"]) / 2)
        item["retrieval_score"] = (1 / (1 + step - item["step"]) + item["importance"] + item["relevance"]) / 3
        ranked.append(item)
    return sorted(ranked, key=lambda item: (-item["retrieval_score"], item["memory_id"]))[:count]


def validate_decision(decision, context, observations_by_id, posts_by_id):
    """Fail explicitly if a policy invents an action, source, or evidence."""
    prefix = "agent decision for " + context["user_id"] + " at step " + str(context["step"]) + ": "
    def require(condition, message):
        if not condition:
            raise ValueError(prefix + message)
    require(isinstance(decision, dict), "decision must be an object")
    require(all(key in decision for key in ("action", "source_post_id", "observation_id", "evidence_memory_ids", "scheduled_step", "reason")), "missing decision fields")
    require(isinstance(decision.get("action"), str) and decision["action"] in ACTIONS, "unsupported action")
    observation_id = decision.get("observation_id")
    source_id = decision.get("source_post_id")
    require(isinstance(observation_id, str) and observation_id in observations_by_id, "unknown observation_id")
    observation = observations_by_id[observation_id]
    require(observation["target_user_id"] == context["user_id"], "observation belongs to another agent")
    require(isinstance(source_id, str) and observation["post_id"] == source_id and source_id in posts_by_id, "source_post_id was not observed")
    source = posts_by_id[source_id]
    require(source["author_id"] != context["user_id"], "self-publication is not an external source")
    require(source["step"] < context["step"] and observation["step"] <= context["step"], "future source or observation")
    evidence = decision.get("evidence_memory_ids")
    require(isinstance(evidence, list) and bool(evidence) and all(isinstance(item, str) for item in evidence), "evidence_memory_ids must be a non-empty string list")
    require(len(evidence) == len(set(evidence)), "duplicate evidence_memory_ids")
    allowed = {item["memory_id"] for item in context["memories"]}
    if context["plan"] is not None:
        allowed.update(context["plan"]["evidence_memory_ids"])
    elif context["reflections"]:
        allowed.update(context["reflections"][-1]["evidence_memory_ids"])
    require(set(evidence) <= allowed, "evidence is outside the agent's retrieved memory or plan")
    for memory_id in evidence:
        record = observations_by_id.get(memory_id[2:]) if memory_id.startswith("m-") else None
        require(record is not None and record["memory_id"] == memory_id, "memory evidence has no observation in the ledger")
        require(record["target_user_id"] == context["user_id"], "memory evidence belongs to another agent")
        require(record["step"] <= context["step"], "memory evidence is from the future")
    require(observation["memory_id"] in evidence, "source observation is missing from evidence")
    require(isinstance(decision.get("reason"), str) and 0 < len(decision["reason"]) <= 300, "reason must be a short rule summary")
    scheduled = decision.get("scheduled_step")
    if scheduled is not None:
        require(type(scheduled) is int and scheduled > context["step"], "scheduled_step must be a later integer step")
        require(decision["action"] == "read", "only reading may defer a publication")
        require(scheduled == context["next_allowed_step"], "plan must wait until the actual cooldown boundary")
        require(isinstance(decision.get("_planned_action"), str) and decision["_planned_action"] in PUBLICATION_ACTIONS, "deferred publication needs a valid planned action")
    if decision["action"] in PUBLICATION_ACTIONS or scheduled is not None:
        require(context["post_count"] < context["agent_parameters"]["max_posts_per_agent"], "personal post limit reached")
    if decision["action"] in PUBLICATION_ACTIONS:
        require(context["step"] >= context["next_allowed_step"], "publication violates cooldown")
    probability = decision.get("_publication_probability", 1.0 if decision["action"] in PUBLICATION_ACTIONS else 0.0)
    if context.get("decision_mode") == "ollama":
        require(probability is None, "LLM choices must not claim an estimated publication probability")
    else:
        require(not isinstance(probability, bool) and isinstance(probability, (int, float)) and 0 <= probability <= 1, "invalid conditional publication probability")
    return decision


def run_agent_simulation(dataset, request, progress_callback=None, *, policy=None, decision_callback=None,
                         should_cancel=None):
    is_ollama = request["engine"] == "ollama_agent_demo"
    natural = request.get("run_until_extinct", False)
    requested_steps = None if natural else request["steps"]
    cancelled = False
    completed_steps = 0

    def cancellation_requested():
        return should_cancel is not None and bool(should_cancel())

    if is_ollama:
        from ollama_policy import OllamaPolicyError
    if policy is None:
        if is_ollama:
            from ollama_policy import OllamaPolicy
            policy = OllamaPolicy(request["llm_parameters"], progress_callback=decision_callback,
                                  should_cancel=should_cancel)
        else:
            policy = RulePolicy()
    users = {item["user_id"]: item for item in dataset["users"]}
    ordered = sorted(users)
    user_index = {uid: index + 1 for index, uid in enumerate(ordered)}
    population = len(ordered)
    content = next(item for item in dataset["contents"] if item["content_id"] == request["content_id"])
    parameters = dict(request["opinion_parameters"])
    timing_parameters = dict(request["time_parameters"])
    agent_parameters = dict(request["agent_parameters"])
    epsilon, mu = parameters["confidence_threshold"], parameters["convergence_rate"]
    dt, half_life = timing_parameters["step_minutes"], timing_parameters["half_life_minutes"]
    profiles = {uid: _profile(users[uid]) for uid in ordered}
    initial = {uid: users[uid]["opinion"] for uid in ordered}
    opinions = dict(initial)
    contacts = dict.fromkeys(ordered, 0)
    updates = dict.fromkeys(ordered, 0)
    state = {uid: {"memories": [], "seen_posts": set(), "reflections": [], "plan": None,
                   "plan_probability": 0.0, "post_count": 0, "last_post_step": None} for uid in ordered}
    adjacency = {uid: [] for uid in ordered}
    for relation in dataset["relations"]:
        adjacency[relation["source_user_id"]].append((relation["target_user_id"], relation["activation_probability"]))
    for targets in adjacency.values():
        targets.sort(key=lambda item: item[0])
    rng = random.Random(request["random_seed"])
    posts, observations, decisions, opinion_events, first_edges = [], [], [], [], []
    posts_by_id, observations_by_id = {}, {}
    activated_at, first_post, parents, depths = {}, {}, {}, {}

    def timing(step):
        return {"elapsed_minutes": step * dt, "freshness_factor": 2.0 ** (-step * dt / half_life)}

    def publish(uid, step, action, source=None, observation=None, decision=None):
        post_id = "p" + str(len(posts) + 1).zfill(6)
        stance = content["stance"] if action == "seed" else (source["stance"] if action == "endorse" else opinions_before[uid])
        if action == "seed":
            text = content["text"]
        else:
            labels = {"endorse": "赞同", "criticize": "反驳", "comment": "评论"}
            text = ("【模拟" + labels[action] + "】引用消息 " + source["post_id"] +
                    "；本帖数值评价为 " + format(stance, "+.3f") + "。仅表达模拟观点，不增加事件事实。")
        post = {"post_id": post_id, "author_id": uid, "parent_post_id": source["post_id"] if source else None,
                "root_post_id": source["root_post_id"] if source else post_id,
                "source_observation_id": observation["observation_id"] if observation else None,
                "step": step, "elapsed_minutes": step * dt, "stance": stance, "action": action,
                "text": text, "depth": source["depth"] + 1 if source else 0}
        posts.append(post)
        posts_by_id[post_id] = post
        state[uid]["post_count"] += 1
        state[uid]["last_post_step"] = step
        if uid not in activated_at:
            activated_at[uid] = step
            first_post[uid] = post
            parents[uid] = source["author_id"] if source else None
            depths[uid] = depths[source["author_id"]] + 1 if source else 0
            if source:
                conditional = None if is_ollama else decision.get("_publication_probability", 1.0)
                first_edges.append({"source": source["author_id"], "target": uid, "step": step,
                                    "kind": "simulated_activation", "probability": None if is_ollama else observation["contact_probability"] * conditional,
                                    "contact_probability": observation["contact_probability"], "action_probability": conditional,
                                    "action": action, "message_stance": source["stance"],
                                    "base_contact_probability": observation["base_contact_probability"],
                                    "contact_step": observation["step"], "contact_elapsed_minutes": observation["elapsed_minutes"],
                                    "elapsed_minutes": step * dt, "freshness_factor": observation["freshness_factor"],
                                    **({"probability_kind": "not_estimated"} if is_ollama else {})})
        return post

    seeds = set(request["publisher_ids"])
    opinions_before = dict(opinions)
    frontier = [publish(uid, 0, "seed") for uid in sorted(seeds)]
    times = [{"step": 0, "new_activated_users": len(seeds), "cumulative_activated_users": len(seeds),
              "active_spreaders": len(seeds), "activation_rate": len(seeds) / population,
              "new_posts": len(seeds), "cumulative_posts": len(seeds), **timing(0)}]

    def opinion_snapshot(step, count, changed):
        return {"step": step, "mean_opinion": _mean(list(opinions.values())),
                "mean_absolute_opinion": _mean([abs(value) for value in opinions.values()]),
                "changed_users": sum(opinions[uid] != initial[uid] for uid in ordered),
                "contact_count": count, "updates": changed, **timing(step)}

    opinion_times = [opinion_snapshot(0, 0, 0)]
    extinct_step = None
    if progress_callback:
        progress_callback(0, requested_steps)
    step = 0
    while natural or step < requested_steps:
        if cancellation_requested():
            cancelled = True
            break
        step += 1
        completed_steps = step
        step_time = timing(step)
        opinions_before = dict(opinions)
        incoming = {uid: [] for uid in ordered}
        for post in sorted(frontier, key=lambda item: item["post_id"]):
            source_uid = post["author_id"]
            for target, base_probability in adjacency[source_uid]:
                probability = base_probability * step_time["freshness_factor"]
                if rng.random() >= probability:
                    continue
                observation_id = "o" + str(len(observations) + 1).zfill(7)
                memory_id = "m-" + observation_id
                observation = {"observation_id": observation_id, "memory_id": memory_id,
                               "post_id": post["post_id"], "source_user_id": source_uid,
                               "target_user_id": target, "step": step,
                               "elapsed_minutes": step * dt, "base_contact_probability": base_probability,
                               "contact_probability": probability, "freshness_factor": step_time["freshness_factor"]}
                observations.append(observation)
                observations_by_id[observation_id] = observation
                incoming[target].append((observation, post))
                state[target]["seen_posts"].add(post["post_id"])
                importance = min(1.0, 0.25 + 0.35 * abs(post["stance"]) +
                                 0.2 * profiles[source_uid]["activity_level"] +
                                 (0.2 if users[source_uid]["role"] in ("media", "opinion_leader") else 0.1))
                state[target]["memories"].append({"memory_id": memory_id, "post_id": post["post_id"],
                    "observation_id": observation_id, "source_user_id": source_uid, "step": step,
                    "stance": post["stance"], "importance": importance,
                    "summary": "第" + str(step) + "步接触 " + source_uid + " 的消息 " + post["post_id"] + "，数值立场" + format(post["stance"], "+.3f") + "。摘录：" + post["text"][:160],
                    "topics": list(profiles[source_uid]["interests"])})
        new_frontier = []
        new_users = 0
        step_updates = 0
        for uid in ordered:
            item = state[uid]
            item["memories"] = item["memories"][-agent_parameters["memory_limit"]:]
            retrieved = _retrieve(item["memories"], opinions_before[uid], profiles[uid]["interests"], step,
                                  agent_parameters["retrieval_count"])
            if step % agent_parameters["reflection_interval"] == 0 and len(item["memories"]) >= 2:
                reflection_memories = _retrieve(item["memories"], opinions_before[uid], profiles[uid]["interests"], step,
                                               max(2, agent_parameters["retrieval_count"]))
                evidence = sorted(memory["memory_id"] for memory in reflection_memories)
                if not item["reflections"] or evidence != item["reflections"][-1]["evidence_memory_ids"]:
                    mean_stance = _mean([memory["stance"] for memory in reflection_memories])
                    item["reflections"].append({"reflection_id": "r" + str(user_index[uid]).zfill(4) + "-" + str(len(item["reflections"]) + 1).zfill(3),
                        "step": step, "evidence_memory_ids": evidence, "mean_stance": mean_stance,
                        "summary": "结合" + str(len(evidence)) + "条已接触消息，平均数值立场为" + format(mean_stance, "+.3f") + "；后续表达参考该证据摘要，不将其视为事实核验。"})
            due = item["plan"] is not None and item["plan"]["scheduled_step"] <= step
            if cancellation_requested():
                cancelled = True
            if not cancelled and (incoming[uid] or due):
                next_allowed = 0 if item["last_post_step"] is None else item["last_post_step"] + agent_parameters["cooldown_steps"]
                context = {"user_id": uid, "role": users[uid]["role"], "profile_used": profiles[uid],
                           "opinion": opinions_before[uid], "step": step, "elapsed_minutes": step * dt,
                           "post_count": item["post_count"], "next_allowed_step": next_allowed,
                           "agent_parameters": agent_parameters, "opinion_parameters": parameters,
                           "memories": retrieved, "reflections": item["reflections"],
                           "plan": item["plan"], "plan_publication_probability": item["plan_probability"]}
                visible_ids = {memory["post_id"] for memory in retrieved}
                if item["plan"] is not None:
                    for memory_id in item["plan"]["evidence_memory_ids"]:
                        observation = observations_by_id[memory_id[2:]]
                        visible_ids.add(observation["post_id"])
                context["observed_posts"] = [{key: posts_by_id[post_id][key] for key in ("post_id", "author_id", "text", "stance", "step")}
                                             for post_id in sorted(visible_ids)]
                if is_ollama:
                    context["decision_mode"] = "ollama"
                proposal = None
                try:
                    proposal = policy.decide(copy.deepcopy(context), rng)
                except Exception as exc:
                    # A currently executing model request may fail after the
                    # user asked to stop. Preserve its audit, finish the round's
                    # deterministic attitude updates, and return partial output.
                    if not (is_ollama and isinstance(exc, OllamaPolicyError) and cancellation_requested()):
                        raise
                    cancelled = True
                if proposal is not None:
                    validate_decision(proposal, context, observations_by_id, posts_by_id)
                    decision = {"decision_id": "d" + str(len(decisions) + 1).zfill(7), "user_id": uid,
                                "step": step, "elapsed_minutes": step * dt,
                                **{key: copy.deepcopy(proposal[key]) for key in ("action", "source_post_id", "observation_id", "evidence_memory_ids", "scheduled_step", "reason")},
                                "executed": proposal["action"] in PUBLICATION_ACTIONS}
                    if is_ollama:
                        decision.update(decision_source=proposal.get("decision_source", "environment"),
                                        model_call_id=proposal.get("model_call_id"))
                        if proposal.get("_decision_skipped"):
                            # This is an environment no-op after invalid model
                            # output, not a model decision to read the message.
                            if proposal["action"] != "read" or proposal["scheduled_step"] is not None:
                                raise ValueError("a skipped model decision must not publish or schedule a post")
                            decision.update(skipped=True, validation_error=copy.deepcopy(proposal["validation_error"]))
                        if proposal.get("validation_repaired"):
                            decision.update(validation_repaired=True,
                                            validation_repairs=copy.deepcopy(proposal["validation_repairs"]))
                    decisions.append(decision)
                    if proposal["scheduled_step"] is not None and item["plan"] is None:
                        item["plan"] = {"plan_id": "plan-" + decision["decision_id"], "action": proposal["_planned_action"],
                                        "source_post_id": proposal["source_post_id"], "observation_id": proposal["observation_id"],
                                        "evidence_memory_ids": list(proposal["evidence_memory_ids"]), "created_step": step,
                                        "scheduled_step": proposal["scheduled_step"], "reason": proposal["reason"]}
                        item["plan_probability"] = proposal.get("_publication_probability", 0.0)
                    elif proposal["action"] in PUBLICATION_ACTIONS:
                        observation = observations_by_id[proposal["observation_id"]]
                        source = posts_by_id[proposal["source_post_id"]]
                        was_new = uid not in activated_at
                        new_frontier.append(publish(uid, step, proposal["action"], source, observation, proposal))
                        new_users += was_new
                        item["plan"] = None
                        item["plan_probability"] = 0.0
            received = incoming[uid]
            if received:
                contacts[uid] += len(received)
                accepted = [post["stance"] for _, post in received if abs(opinions_before[uid] - post["stance"]) <= epsilon or
                            math.isclose(abs(opinions_before[uid] - post["stance"]), epsilon, rel_tol=0.0, abs_tol=1e-12)]
                accepted_mean = _mean(accepted) if accepted else None
                after = opinions_before[uid]
                if accepted:
                    after = max(-1.0, min(1.0, after + mu * (accepted_mean - after)))
                opinions[uid] = after
                if after != opinions_before[uid]:
                    updates[uid] += 1
                    step_updates += 1
                opinion_events.append({"target": uid, "step": step, "opinion_before": opinions_before[uid],
                    "opinion_after": after, "contact_count": len(received), "accepted_message_count": len(accepted),
                    "accepted_mean_stance": accepted_mean, **step_time})
        frontier = new_frontier
        if cancellation_requested():
            cancelled = True
        if not cancelled and not frontier and not any(state[uid]["plan"] is not None for uid in ordered) and extinct_step is None:
            extinct_step = step
        times.append({"step": step, "new_activated_users": new_users, "cumulative_activated_users": len(activated_at),
                      "active_spreaders": len({post["author_id"] for post in frontier}), "activation_rate": len(activated_at) / population,
                      "new_posts": len(frontier), "cumulative_posts": len(posts), **step_time})
        opinion_times.append(opinion_snapshot(step, sum(len(items) for items in incoming.values()), step_updates))
        if progress_callback:
            progress_callback(step, requested_steps)
        if cancelled or (natural and extinct_step is not None):
            break

    nodes = [{"id": uid, "label": users[uid]["display_name"], "cohort_id": users[uid]["cohort_id"], "role": users[uid]["role"],
              "activated": uid in activated_at, "activated_at_step": activated_at.get(uid), "parent_user_id": parents.get(uid),
              "depth": depths.get(uid), "initial_opinion": initial[uid], "final_opinion": opinions[uid],
              "message_stance": first_post[uid]["stance"] if uid in first_post else None,
              "propagation_action": first_post[uid]["action"] if uid in first_post else None,
              "activated_at_minutes": activated_at[uid] * dt if uid in activated_at else None} for uid in ordered]
    cohorts = []
    for cohort in sorted(dataset["cohorts"], key=lambda item: item["cohort_id"]):
        members = [uid for uid in ordered if users[uid]["cohort_id"] == cohort["cohort_id"]]
        active = [uid for uid in members if uid in activated_at]
        cohorts.append({"cohort_id": cohort["cohort_id"], "name": cohort["name"], "population_users": len(members),
                        "activated_users": len(active), "activation_rate": len(active) / len(members) if members else None,
                        "first_activation_step": min((activated_at[uid] for uid in active), default=None),
                        "seed_users": sum(uid in seeds for uid in members)})
    peak_growth = max((item["new_activated_users"] for item in times[1:]), default=0)
    peak = next((item["step"] for item in times[1:] if item["new_activated_users"] == peak_growth), None) if peak_growth else None
    post_edges = [{"source_post_id": post["parent_post_id"], "target_post_id": post["post_id"],
                   "source_user_id": posts_by_id[post["parent_post_id"]]["author_id"], "target_user_id": post["author_id"],
                   "observation_id": post["source_observation_id"], "step": post["step"],
                   "elapsed_minutes": post["elapsed_minutes"], "action": post["action"]} for post in posts if post["parent_post_id"] is not None]
    canonical = json.dumps(dataset, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    result = {
        "summary": {"population_users": population, "initial_publishers": len(seeds), "total_activated_users": len(activated_at),
                    "newly_activated_users": len(activated_at) - len(seeds), "activation_rate": len(activated_at) / population,
                    "peak_step": peak, "max_depth": max(depths.values()),
                    "cross_cohort_transmissions": sum(users[edge["source"]]["cohort_id"] != users[edge["target"]]["cohort_id"] for edge in first_edges),
                    "steps_completed": completed_steps, "requested_steps": requested_steps, "extinct_step": extinct_step,
                    "finished_reason": "cancelled" if cancelled else ("extinct" if extinct_step is not None else "horizon_reached"), "real_exposure_users": None, "views": None,
                    "opinion_changed_users": sum(opinions[uid] != initial[uid] for uid in ordered), "initial_mean_opinion": _mean(list(initial.values())),
                    "final_mean_opinion": _mean(list(opinions.values())), "simulated_contacts": len(observations),
                    "endorse_transmissions": sum(post["action"] == "endorse" for post in posts),
                    "criticize_transmissions": sum(post["action"] == "criticize" for post in posts),
                    "comment_transmissions": sum(post["action"] == "comment" for post in posts), "total_posts": len(posts),
                    "repeated_publications": len(posts) - len(activated_at), "agent_decisions": len(decisions),
                    "agent_reflections": sum(len(state[uid]["reflections"]) for uid in ordered),
                    "simulated_duration_minutes": completed_steps * dt, "peak_time_minutes": peak * dt if peak is not None else None,
                    "extinct_time_minutes": extinct_step * dt if extinct_step is not None else None,
                    "final_freshness_factor": timing(completed_steps)["freshness_factor"]},
        "timeseries": {"time_unit": "step", "elapsed_time_unit": "minute", "step_minutes": dt,
                       "step_zero_includes_publishers": True, "items": times},
        "graph": {"graph_type": "simulated_activation_forest", "nodes": nodes, "edges": first_edges},
        "cohorts": {"population_scope": "imported_users", "deduplication_key": "user_id", "membership_rule": "one_primary_cohort_per_user", "items": cohorts},
        "opinions": {"model": "deffuant_inspired_one_sided", "parameters": parameters, "content_stance": content["stance"],
                     "items": [{"user_id": uid, "initial_opinion": initial[uid], "final_opinion": opinions[uid],
                                "opinion_change": opinions[uid] - initial[uid], "contact_count": contacts[uid], "update_count": updates[uid]} for uid in ordered],
                     "timeseries": opinion_times, "events": opinion_events},
        "agents": {"policy": "local_rules", "parameters": agent_parameters,
                   "items": [{"user_id": uid, "role": users[uid]["role"], "profile_used": profiles[uid], "opinion": opinions[uid],
                              "memory_count": len(state[uid]["memories"]), "post_count": state[uid]["post_count"],
                              "seen_posts": sorted(state[uid]["seen_posts"]),
                              "memories": [{key: memory[key] for key in MEMORY_KEYS} for memory in state[uid]["memories"]],
                              "reflections": state[uid]["reflections"], "plan": state[uid]["plan"]} for uid in ordered], "decisions": decisions},
        "propagation": {"graph_type": "simulated_post_forest", "posts": posts, "edges": post_edges, "observations": observations},
        "metadata": {"schema_version": "1.0", "engine": request["engine"], "engine_version": ENGINE_VERSION,
                     "result_kind": "simulation", "data_kind": dataset["provenance"]["kind"],
                     "data_provenance_description": dataset["provenance"]["description"], "dataset_id": dataset["dataset_id"],
                     "data_version": dataset["data_version"], "dataset_sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
                     "event_id": dataset["event"]["event_id"], "platform_id": dataset["platform"]["platform_id"],
                     "content_id": content["content_id"], "content_modality": content["modality"], "scenario_name": request["scenario_name"],
                     "publisher_ids": request["publisher_ids"], "random_seed": request["random_seed"], "requested_steps": requested_steps,
                     "time_unit": "step", "elapsed_time_unit": "minute", "content_effect_modeled": True, "opinion_effect_modeled": True,
                     "text_semantics_modeled": False, "profile_effect_modeled": True, "behavior_rules_applied": False,
                     "time_parameters": timing_parameters, "time_decay_modeled": True, "opinion_parameters": parameters,
                     "agent_policy": "local_rules", "agent_parameters": agent_parameters, "agent_effect_modeled": True, "llm_used": False,
                     "memory_retrieval_mode": "recency_importance_structured_relevance", "reflection_mode": "evidence_based_rule_summary",
                     "limitations": [
                         "本引擎借鉴Generative Agents的独立记忆、检索、反思与计划结构，使用本地显式规则，不调用大模型，非完整论文复现。",
                         "画像仅使用角色、有限活跃度及结构化兴趣标签；不根据地区、职业推断态度，不理解正文语义。",
                         "每个用户仅访问自身实际接触记录与检索记忆；反思是证据均值规则摘要，不是新增事实或真实心理推理。",
                         "所有非种子帖都引用更早的真实模拟接触；完整路径在帖子事件图，用户激活森林仅记录首次参与。",
                         "行为、接触、态度与路径均为模拟量，不等于真实曝光、转发或现实因果，未经真实云南旅游数据校准。",
                         "信息从原始话题首发计龄，重复发表、反驳及评论不重置年龄；新鲜度只衰减接触概率。",
                         "Deffuant思想更新仅在本轮成功接触后按轮初态度执行一次；规则策略不重复修改数值态度。",
                         "仿真分钟、角色行为、半衰期、记忆与冷却参数均为场景假设；不包含平台推荐或跨平台传播。",
                         "个人发表次数包含种子帖子；每步最多发表一次，冷却期间的表达意向保留为可核验的到期计划。",
                     ]},
    }
    if is_ollama:
        if hasattr(policy, "report"):
            report = policy.report()
        else:
            # Dependency-injected test policies do not pretend to have made
            # model calls. The public API always constructs OllamaPolicy.
            from ollama_policy import ENDPOINT, MODEL, PROMPT_VERSION
            report = {"provider": "ollama", "model": MODEL, "model_digest": "", "prompt_version": PROMPT_VERSION,
                      "endpoint": ENDPOINT, "parameters": dict(request["llm_parameters"]), "calls": [],
                      "summary": {"call_count": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_duration_seconds": 0.0}}
        result["llm"] = report
        result["summary"]["llm_calls"] = report["summary"]["call_count"]
        correction_counts = {"llm_" + name: report["summary"].get(name, 0) for name in (
            "corrected_decisions", "retried_calls", "skipped_decisions", "invalid_calls")}
        result["summary"].update(correction_counts)
        result["metadata"].update(correction_counts)
        result["agents"]["policy"] = "ollama_qwen25"
        generated = any(isinstance(row.get("response"), dict) and isinstance(row["response"].get("message"), dict)
                        for row in report["calls"])
        result["metadata"].update(
            engine_version=OLLAMA_ENGINE_VERSION, agent_policy="ollama_qwen25", decision_mode="ollama",
            llm_used=generated, llm_parameters=dict(request["llm_parameters"]),
            llm_model=report["model"], llm_provider=report["provider"], llm_model_digest=report["model_digest"],
            llm_prompt_version=report["prompt_version"], text_semantics_modeled=generated,
        )
        result["metadata"]["limitations"] = [
            "本引擎使用本机Ollama的qwen2.5:7b选择行为；每个用户的记忆与上下文独立，所有用户共用模型权重。",
            "大模型仅输出行为及简短依据；帖子正文仍是模板，记忆检索和反思仍为规则实现，非完整Generative Agents复现。",
            "模型只能引用本人已接触的来源和证据；环境独立核验来源、时间、发帖上限与冷却计划。",
            "大模型对正文的解释未经行为准确性验证；不代表真实心理或经过校准的云南人群行为。",
            "大模型行为选择不是发表概率估计，成功父边probability和action_probability为null，接触概率仍是模拟参数。",
            "仅缺所选合法来源的证据列表可机械补齐并记录；其他无效输出最多尝试三次，仍无效则明确跳过本次决策，不发表或创建计划。",
            "跳过次数与原始响应保留用于分析；跳过不代表用户选择阅读或忽略，可能影响后续模拟路径。",
            "模型缺失、服务不可达、超时或调用预算耗尽仍会明确失败，不自动切回规则策略。",
            "同一随机种子不足以保证大模型重新推理结果完全一致；完整请求、响应与动作记录用于审计和重放依据。",
            *result["metadata"]["limitations"][3:9],
        ]
    if natural or cancelled:
        # Repeated authors can deepen the complete post path without adding a
        # new person to the compatibility first-participation forest.
        result["summary"]["max_post_depth"] = max((post["depth"] for post in posts), default=0)
        result["metadata"].update(run_until_extinct=natural, partial_result=cancelled,
                                  stopping_reason="user_cancelled" if cancelled else "extinct")
    return result
