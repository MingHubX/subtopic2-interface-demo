"""Local agents with private bounded memory and an auditable post event forest.

Inputs are normalized by contracts.py. Rule and external API policies share this
environment; only the explicitly selected API policy calls a provider. The
historical engine identifier ``ollama_agent_demo`` is retained for old results,
but local Ollama invocation has been removed. The first-participation forest
remains a compatibility summary; propagation records all posts and their actual,
earlier delivery evidence, including repeated posts.
"""

import copy
import hashlib
import json
import math
import random
from collections import Counter, defaultdict

from agent_policy import ACTIONS, PUBLICATION_ACTIONS, RulePolicy
from contracts import XHS_RECOMMENDATION_MODES
from opinion_scale import PERSONAL_SCALE, neutral_points, profile_opinion_parameters, to_personal, to_reference
from platform_registry import WEIBO_RECOMMENDATION_MODE

ENGINE_VERSION = "local-agent-demo-1.3"
OLLAMA_ENGINE_VERSION = "ollama-agent-demo-2.5-api"
TIMED_ENGINE_VERSION = "local-agent-demo-1.3-time"
TIMED_OLLAMA_ENGINE_VERSION = "ollama-agent-demo-2.5-api-time"
XHS_ENGINE_VERSION = "local-agent-demo-1.7-xhs-additive"
XHS_OLLAMA_ENGINE_VERSION = "ollama-agent-demo-2.5-api-xhs-additive"
XHS_PUBLIC_ENGINE_VERSION = "local-agent-demo-1.7-xhs-feedback"
XHS_PUBLIC_OLLAMA_ENGINE_VERSION = "ollama-agent-demo-2.5-api-xhs-feedback"
WEIBO_ENGINE_VERSION = "local-agent-demo-1.5-weibo"
WEIBO_API_ENGINE_VERSION = "api-agent-demo-1.4-weibo"
MEMORY_KEYS = ("memory_id", "post_id", "observation_id", "source_user_id", "step",
               "stance", "perceived_stance", "importance", "summary")


def _mean(values):
    return math.fsum(values) / len(values)


def _profile(user, *, cognitive=False):
    profile = user.get("profile")
    profile = profile if isinstance(profile, dict) else {}
    activity = profile.get("activity_level", 0.5)
    if isinstance(activity, bool) or not isinstance(activity, (int, float)) or not 0 <= activity <= 1:
        activity = 0.5
    interests = profile.get("interests", [])
    interests = sorted(set(item.strip() for item in interests if isinstance(item, str) and item.strip())) if isinstance(interests, list) else []
    result = {"activity_level": float(activity), "interests": interests}
    for key in ("identity_description", "psychological_traits", "initial_event_opinions", "initial_emotions"):
        if cognitive and key in profile:
            result[key] = copy.deepcopy(profile[key])
    return result


def _retrieve(memories, opinion, interests, step, count):
    ranked = []
    for memory in memories:
        item = dict(memory)
        overlap = len(set(interests) & set(item["topics"])) / max(1, len(interests))
        stance = item.get("perceived_stance", item["stance"])
        item["relevance"] = 0.7 * overlap + 0.3 * (1 - abs(opinion - stance) / 2)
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
    if context.get("trigger_observation_id") is not None:
        require(observation_id == context["trigger_observation_id"], "decision source is not this contact's observation")
    if context.get("trigger_observation_ids") is not None:
        require(observation_id in context["trigger_observation_ids"],
                "decision source is not in this step's POSIM exposure batch")
    require(isinstance(source_id, str) and observation["post_id"] == source_id and source_id in posts_by_id, "source_post_id was not observed")
    source = posts_by_id[source_id]
    require(source["author_id"] != context["user_id"], "self-publication is not an external source")
    require(source["step"] < context["step"] and observation["step"] <= context["step"], "future source or observation")
    evidence = decision.get("evidence_memory_ids")
    require(isinstance(evidence, list) and bool(evidence) and all(isinstance(item, str) for item in evidence), "evidence_memory_ids must be a non-empty string list")
    require(len(evidence) == len(set(evidence)), "duplicate evidence_memory_ids")
    allowed = {item["memory_id"] for item in context["memories"]}
    if context["reflections"]:
        allowed.update(context["reflections"][-1]["evidence_memory_ids"])
    require(set(evidence) <= allowed, "evidence is outside the agent's retrieved memory or reflection")
    for memory_id in evidence:
        record = observations_by_id.get(memory_id[2:]) if memory_id.startswith("m-") else None
        require(record is not None and record["memory_id"] == memory_id, "memory evidence has no observation in the ledger")
        require(record["target_user_id"] == context["user_id"], "memory evidence belongs to another agent")
        require(record["step"] <= context["step"], "memory evidence is from the future")
    require(observation["memory_id"] in evidence, "source observation is missing from evidence")
    require(isinstance(decision.get("reason"), str) and 0 < len(decision["reason"]) <= 300, "reason must be a short rule summary")
    require(decision["scheduled_step"] is None, "publication decisions must be made for the current step")
    if context.get("publication_blocked"):
        require(decision["action"] not in PUBLICATION_ACTIONS,
                "only read or ignore is allowed after a publication in this step")
    probability = decision.get("_publication_probability", 1.0 if decision["action"] in PUBLICATION_ACTIONS else 0.0)
    if context.get("decision_mode") == "api":
        require(probability is None, "LLM choices must not claim an estimated publication probability")
    else:
        require(not isinstance(probability, bool) and isinstance(probability, (int, float)) and 0 <= probability <= 1, "invalid conditional publication probability")
    return decision


def run_agent_simulation(dataset, request, progress_callback=None, *, policy=None, decision_callback=None,
                         should_cancel=None):
    is_api = request["engine"] == "ollama_agent_demo"
    natural = request.get("run_until_extinct", False)
    requested_steps = None if natural else request["steps"]
    cancelled = False
    completed_steps = 0

    def cancellation_requested():
        return should_cancel is not None and bool(should_cancel())

    if is_api:
        from api_policy import APIPolicyError
    decision_architecture = (request["llm_parameters"].get("decision_architecture", "direct")
                             if is_api else "rules")
    posim_bdi = is_api and decision_architecture == "posim_bdi"
    if policy is None:
        if is_api:
            raise ValueError("外部 API 引擎必须由服务层构造带密钥的 APIPolicy，不能在此处隐式创建。")
        policy = RulePolicy()
    users = {item["user_id"]: item for item in dataset["users"]}
    ordered = sorted(users)
    user_index = {uid: index + 1 for index, uid in enumerate(ordered)}
    population = len(ordered)
    content = next(item for item in dataset["contents"] if item["content_id"] == request["content_id"])
    parameters = dict(request["opinion_parameters"])
    personal_scale = request.get("stance_perception") == PERSONAL_SCALE
    neutral_by_user = neutral_points(users, personal_scale)
    overrides, personal_parameters = profile_opinion_parameters(users, parameters)
    timing_parameters = dict(request["time_parameters"])
    duration = timing_parameters.get("duration_minutes")
    agent_parameters = dict(request["agent_parameters"])
    recommendation_parameters = request.get("recommendation_parameters", {})
    recommendation_mode = recommendation_parameters.get("mode")
    xhs_recommendation = recommendation_mode in XHS_RECOMMENDATION_MODES
    weibo_recommendation = recommendation_mode == WEIBO_RECOMMENDATION_MODE
    recommendation_enabled = xhs_recommendation or weibo_recommendation
    seed = request.get("random_seed")

    def random_stream(label=None):
        if seed is None:
            return random.SystemRandom()
        return random.Random(seed if label is None else f"{seed}:{label}")

    dt, half_life = timing_parameters["step_minutes"], timing_parameters["half_life_minutes"]
    profiles = {uid: _profile(users[uid], cognitive=posim_bdi) for uid in ordered}
    activity_parameters = request.get("activity_parameters", {})
    scheduler = None
    activity_rows, online_union = [], set()
    pending_shares = {uid: [] for uid in ordered}
    if activity_parameters.get("mode") == "hawkes_circadian_v1":
        from activity_model import ActivityScheduler
        scheduler = ActivityScheduler(profiles, activity_parameters, seed)
    initial = {uid: users[uid]["opinion"] for uid in ordered}
    opinions = dict(initial)
    contacts = dict.fromkeys(ordered, 0)
    updates = dict.fromkeys(ordered, 0)
    state = {uid: {"memories": [], "seen_posts": set(), "reflections": [], "reflection_importance": 0,
                   "post_count": 0, "last_post_step": None} for uid in ordered}
    adjacency = {uid: [] for uid in ordered}
    for relation in dataset["relations"]:
        adjacency[relation["source_user_id"]].append((relation["target_user_id"], relation["activation_probability"]))
    for targets in adjacency.values():
        targets.sort(key=lambda item: item[0])
    rng = random_stream()
    # Display/session draws must not consume the existing sharing/policy stream.
    recommendation_rng = random_stream("recommendation") if recommendation_enabled else None
    feedback_rng = random_stream("feedback") if xhs_recommendation else None
    if weibo_recommendation:
        from weibo_recommendation import content_topics, post_freshness, recommend_step

        weibo_topics = sorted(content_topics(content))
        local_opening_policy = RulePolicy() if not is_api else None
    elif xhs_recommendation:
        from xhs_recommendation import recommend_step
    posts, observations, decisions, opinion_events, first_edges = [], [], [], [], []
    impressions = []
    feedback_events = []
    feedback_by_impression = {}
    shown_posts = {uid: set() for uid in ordered} if recommendation_enabled else None
    posts_by_id, observations_by_id = {}, {}
    activated_at, first_post, parents, depths = {}, {}, {}, {}

    def elapsed_minutes(step):
        # Multiplication can undershoot as well as overshoot the requested
        # endpoint (e.g. 3 * 1.4 < 4.2 in binary floating point).
        if duration is not None and step >= requested_steps:
            return duration
        return min(step * dt, duration) if duration is not None else step * dt

    def timing(step):
        elapsed = elapsed_minutes(step)
        return {"elapsed_minutes": elapsed, "freshness_factor": 2.0 ** (-elapsed / half_life)}

    def publish(uid, step, action, source=None, observation=None, decision=None):
        post_id = "p" + str(len(posts) + 1).zfill(6)
        if action == "seed":
            stance = content["stance"]
            text = content["text"]
        else:
            stance = (source["stance"] if action == "endorse" else
                      to_reference(opinions_before[uid], neutral_by_user[uid]))
            labels = {"endorse": "赞同", "criticize": "反驳", "comment": "评论"}
            text = ("【模拟" + labels[action] + "】引用消息 " + source["post_id"] +
                    "；本帖数值评价为 " + format(stance, "+.3f") + "。仅表达模拟观点，不增加事件事实。")
        post = {"post_id": post_id, "author_id": uid, "parent_post_id": source["post_id"] if source else None,
                "root_post_id": source["root_post_id"] if source else post_id,
                "source_observation_id": observation["observation_id"] if observation else None,
                "step": step, "elapsed_minutes": elapsed_minutes(step), "stance": stance, "action": action,
                "text": text, "depth": source["depth"] + 1 if source else 0}
        posts.append(post)
        posts_by_id[post_id] = post
        if observation and observation.get("impression_id") in feedback_by_impression:
            feedback = feedback_by_impression[observation["impression_id"]]
            feedback["public_action"] = "comment" if action == "comment" else "share"
            feedback["public_post_id"] = post_id
        state[uid]["post_count"] += 1
        state[uid]["last_post_step"] = step
        if uid not in activated_at:
            activated_at[uid] = step
            first_post[uid] = post
            parents[uid] = source["author_id"] if source else None
            depths[uid] = depths[source["author_id"]] + 1 if source else 0
            if source:
                conditional = None if is_api else decision.get("_publication_probability", 1.0)
                first_edges.append({"source": source["author_id"], "target": uid, "step": step,
                                    "kind": "simulated_activation", "probability": None if is_api or observation.get("impression_id") else observation["contact_probability"] * conditional,
                                    "contact_probability": observation["contact_probability"], "action_probability": conditional,
                                    "action": action, "message_stance": source["stance"],
                                    "base_contact_probability": observation["base_contact_probability"],
                                    "contact_step": observation["step"], "contact_elapsed_minutes": observation["elapsed_minutes"],
                                    "elapsed_minutes": elapsed_minutes(step), "freshness_factor": observation["freshness_factor"],
                                    **({"probability_kind": "conditional_on_display_not_marginal"
                                        if observation.get("impression_id") and (not is_api or observation["contact_probability"] is not None) else "not_estimated"}
                                       if is_api or observation.get("impression_id") else {}),
                                    **({"delivery_channel": observation["delivery_channel"],
                                        "impression_id": observation.get("impression_id")} if recommendation_enabled else {})})
        return post

    seeds = set(request["publisher_ids"])
    opinions_before = dict(opinions)
    frontier = [publish(uid, 0, "seed") for uid in sorted(seeds)]
    times = [{"step": 0, "new_activated_users": len(seeds), "cumulative_activated_users": len(seeds),
              "active_spreaders": len(seeds), "activation_rate": len(seeds) / population,
              "new_posts": len(seeds), "cumulative_posts": len(seeds), **timing(0)}]
    if recommendation_enabled:
        times[0].update(new_impressions=0, cumulative_impressions=0, new_opens=0, new_share_contacts=0)
    if xhs_recommendation:
        times[0].update(new_completed_views=0, new_likes=0, new_collections=0, new_not_interested=0)

    def opinion_snapshot(step, count, changed):
        reference_scores = [to_reference(opinions[uid], neutral_by_user[uid]) for uid in ordered]
        return {"step": step, "mean_opinion": _mean(reference_scores),
                "mean_absolute_opinion": _mean([abs(value) for value in reference_scores]),
                "changed_users": sum(opinions[uid] != initial[uid] for uid in ordered),
                "contact_count": count, "updates": changed, **timing(step)}

    opinion_times = [opinion_snapshot(0, 0, 0)]
    def record_contact(post, target, base_probability, probability, step, step_time, incoming,
                       impression=None):
        source_uid = post["author_id"]
        observation_id = "o" + str(len(observations) + 1).zfill(7)
        memory_id = "m-" + observation_id
        perceived = to_personal(post["stance"], neutral_by_user[target])
        observation = {"observation_id": observation_id, "memory_id": memory_id,
                       "post_id": post["post_id"], "source_user_id": source_uid,
                       "target_user_id": target, "step": step,
                       "elapsed_minutes": step_time["elapsed_minutes"], "base_contact_probability": base_probability,
                       "contact_probability": probability, "freshness_factor": step_time["freshness_factor"]}
        if personal_scale:
            observation["perceived_stance"] = perceived
        if impression is not None:
            observation.update(impression_id=impression["impression_id"],
                               delivery_channel=impression["channel"],
                               ranking_score=impression["ranking_score"])
            if "feedback_event_id" in impression:
                observation["feedback_event_id"] = impression["feedback_event_id"]
        elif recommendation_enabled:
            observation["delivery_channel"] = "share"
        observations.append(observation)
        observations_by_id[observation_id] = observation
        incoming[target].append((observation, post))
        state[target]["seen_posts"].add(post["post_id"])
        importance = min(1.0, 0.25 + 0.35 * abs(perceived) +
                         0.2 * profiles[source_uid]["activity_level"] +
                         (0.2 if users[source_uid]["role"] in ("media", "opinion_leader") else 0.1))
        state[target]["reflection_importance"] += max(1, round(10 * importance))
        stance_label = "本人解读立场" if personal_scale else "数值立场"
        state[target]["memories"].append({"memory_id": memory_id, "post_id": post["post_id"],
            "observation_id": observation_id, "source_user_id": source_uid, "step": step,
            "stance": post["stance"], "importance": importance,
            **({"perceived_stance": perceived} if personal_scale else {}),
            "summary": "第" + str(step) + "步接触 " + source_uid + " 的消息 " + post["post_id"] + "，" + stance_label + format(perceived, "+.3f") + "。摘录：" + post["text"][:160],
            "topics": list(profiles[source_uid]["interests"])})

    def recommendation_can_continue(step):
        """An empty publication round is not extinction while old posts can reach others."""
        if not recommendation_enabled or recommendation_parameters["daily_sessions_at_full_activity"] <= 0:
            return False
        if xhs_recommendation and recommendation_parameters["open_probability"] <= 0:
            return False
        if timing(step)["freshness_factor"] <= 0:
            return False
        post_ids = set(posts_by_id)
        for uid in ordered:
            if profiles[uid]["activity_level"] <= 0:
                continue
            unavailable = shown_posts[uid] | state[uid]["seen_posts"]
            if any(posts_by_id[pid]["author_id"] != uid for pid in post_ids - unavailable):
                return True
        return False

    def weibo_open_contexts(displayed, step, elapsed):
        contexts = {}
        for candidate in displayed:
            uid = candidate["target_user_id"]
            if uid not in contexts:
                profile = {key: profiles[uid][key] for key in ("interests", "activity_level")}
                raw = users[uid].get("profile", {})
                if "feed_open_tendency" in raw:
                    profile["feed_open_tendency"] = raw["feed_open_tendency"]
                description = raw.get("identity_description")
                if is_api and isinstance(description, str) and description.strip():
                    profile["identity_description"] = description[:400]
                contexts[uid] = {"user_id": uid, "step": step, "role": users[uid]["role"],
                                 "profile": profile, "previews": []}
            post = posts_by_id[candidate["post_id"]]
            contexts[uid]["previews"].append({
                "post_id": post["post_id"],
                "title": content["title"],
                "excerpt": post["text"][:180],
                "topics": weibo_topics,
                "follows_author": candidate["is_existing_relation"],
                "age_minutes": elapsed - post["elapsed_minutes"],
                "freshness_factor": post_freshness(post, elapsed, half_life),
            })
        return contexts

    if scheduler is not None:
        scheduler.record_publications(0, len(posts))
        times[0].update(online_users=0, expected_online_users=0.0, circadian_factor=1.0)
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
        active_users = None
        if scheduler is not None:
            row = scheduler.sample(elapsed_minutes(step - 1), step_time["elapsed_minutes"], step)
            activity_rows.append(row)
            active_users = set(row["online_user_ids"])
            online_union.update(active_users)
        incoming = {uid: [] for uid in ordered}
        step_impressions = 0
        step_opens = 0
        step_completed_views = 0
        step_likes = 0
        step_collections = 0
        step_not_interested = 0
        step_shares = 0
        # Keep the original relation-sharing route, with its original probability
        # and timing. Recommendation is an additional delivery opportunity.
        for post in sorted(frontier, key=lambda item: item["post_id"]):
            source_uid = post["author_id"]
            for target, base_probability in adjacency[source_uid]:
                if scheduler is not None:
                    pending_shares[target].append((post, base_probability))
                    continue
                probability = base_probability * step_time["freshness_factor"]
                if rng.random() >= probability:
                    continue
                record_contact(post, target, base_probability, probability, step, step_time, incoming)
                step_shares += 1
        if scheduler is not None:
            for target in sorted(active_users):
                deliveries, pending_shares[target] = pending_shares[target], []
                for post, base_probability in deliveries:
                    if post["post_id"] in state[target]["seen_posts"]:
                        continue
                    probability = base_probability * step_time["freshness_factor"]
                    if rng.random() < probability:
                        record_contact(post, target, base_probability, probability, step, step_time, incoming)
                        step_shares += 1
        if recommendation_enabled:
            displayed = recommend_step(posts=posts, users=users, profiles=profiles,
                relations=dataset["relations"], content=content, shown_posts=shown_posts,
                observations=observations, feedback=feedback_events,
                elapsed_minutes=step_time["elapsed_minutes"],
                step_minutes=step_time["elapsed_minutes"] - elapsed_minutes(step - 1),
                half_life_minutes=half_life, parameters=recommendation_parameters, rng=recommendation_rng,
                active_user_ids=active_users)
            if weibo_recommendation:
                contexts = weibo_open_contexts(displayed, step, step_time["elapsed_minutes"])
                opening_batches = policy.decide_open_batch(contexts) if is_api and contexts else {}
                previews = {(uid, preview["post_id"]): preview for uid, context in contexts.items()
                            for preview in context["previews"]}
            for candidate in displayed:
                post = posts_by_id[candidate["post_id"]]
                target = candidate["target_user_id"]
                contact_time = step_time
                if weibo_recommendation:
                    preview = previews[target, post["post_id"]]
                    if is_api:
                        batch = opening_batches.get(target, {})
                        choice = batch.get("choices", {}).get(post["post_id"])
                        opening = {"action": "undecided", "reason": (
                            "模型输出未通过校验。" if batch else "点开决策因任务停止未完成。"
                        )} if choice is None else dict(choice)
                        opening.update(source="compatible_api", model_call_id=batch.get("model_call_id"))
                    else:
                        opening = local_opening_policy.decide_open(contexts[target]["profile"], preview)
                    opened = opening["action"] == "open"
                    candidate.update(base_contact_probability=None, contact_probability=None, open_decision=opening)
                    contact_time = {**step_time, "freshness_factor": preview["freshness_factor"]}
                else:
                    opened = recommendation_rng.random() < candidate["contact_probability"]
                impression = {"impression_id": "i" + str(len(impressions) + 1).zfill(7),
                              "step": step, "elapsed_minutes": step_time["elapsed_minutes"],
                              **candidate, "opened": opened}
                if xhs_recommendation:
                    from xhs_feedback import sample_feedback
                    feedback = sample_feedback(impression=impression, post=post, content=content,
                                               profiles=profiles, opened=opened, rng=feedback_rng)
                    impression["feedback_event_id"] = feedback["feedback_event_id"]
                    feedback_events.append(feedback)
                    feedback_by_impression[impression["impression_id"]] = feedback
                    step_completed_views += int(feedback["completed_view"])
                    step_likes += int(feedback["liked"])
                    step_collections += int(feedback["collected"])
                    step_not_interested += int(feedback["not_interested"])
                impressions.append(impression)
                shown_posts[target].add(post["post_id"])
                step_impressions += 1
                if opened:
                    step_opens += 1
                    record_contact(post, target, candidate["base_contact_probability"],
                                   candidate["contact_probability"], step, contact_time, incoming, impression)
        new_frontier = []
        new_users = 0
        step_updates = 0
        round_users = ordered if active_users is None else sorted(active_users)
        retrieved_by_uid = {}
        contact_memories_by_uid = {}
        for uid in round_users:
            item = state[uid]
            # Keep current exposures available even if this batch overflows the memory window.
            if is_api and incoming[uid]:
                contact_memories_by_uid[uid] = {
                    memory["observation_id"]: memory for memory in item["memories"][-len(incoming[uid]):]
                }
            item["memories"] = item["memories"][-agent_parameters["memory_limit"]:]
            retrieved = _retrieve(item["memories"], opinions_before[uid], profiles[uid]["interests"], step,
                                  agent_parameters["retrieval_count"])
            retrieved_by_uid[uid] = retrieved
            if item["reflection_importance"] > agent_parameters["reflection_threshold"]:
                previous_step = item["reflections"][-1]["step"] if item["reflections"] else 0
                new_memories = [memory for memory in item["memories"] if memory["step"] > previous_step]
                reflection_memories = _retrieve(new_memories, opinions_before[uid], profiles[uid]["interests"], step,
                                                max(2, agent_parameters["retrieval_count"]))
                evidence = sorted(memory["memory_id"] for memory in reflection_memories)
                mean_stance = _mean([memory.get("perceived_stance", memory["stance"]) for memory in reflection_memories])
                stance_label = "平均解读立场" if personal_scale else "平均数值立场"
                item["reflections"].append({"reflection_id": "r" + str(user_index[uid]).zfill(4) + "-" + str(len(item["reflections"]) + 1).zfill(3),
                    "step": step, "evidence_memory_ids": evidence, "mean_stance": mean_stance,
                    "summary": "结合" + str(len(evidence)) + "条已接触消息，" + stance_label + "为" + format(mean_stance, "+.3f") + "；后续表达参考该证据摘要，不将其视为事实核验。"})
                item["reflection_importance"] = 0
            if cancellation_requested():
                cancelled = True

        def make_context(uid, trigger=None, exposure_batch=None, *, publication_blocked=False):
            item = state[uid]
            memories = list(retrieved_by_uid[uid])
            current_exposures = ([trigger] if trigger is not None else
                                 list(exposure_batch) if exposure_batch is not None else [])
            if current_exposures:
                trigger_memories = []
                for observation, _ in current_exposures:
                    raw = contact_memories_by_uid[uid][observation["observation_id"]]
                    trigger_memories.append(_retrieve(
                        [raw], opinions_before[uid], profiles[uid]["interests"], step, 1
                    )[0])
                trigger_ids = {memory["memory_id"] for memory in trigger_memories}
                memories = trigger_memories + [memory for memory in memories
                                                if memory["memory_id"] not in trigger_ids]
                # Direct mode keeps its single-source retrieval window. POSIM
                # receives the whole current exposure batch, matching its
                # per-agent/per-step perception phase.
                if trigger is not None:
                    memories = memories[:agent_parameters["retrieval_count"]]
            context = {"user_id": uid, "role": users[uid]["role"], "profile_used": profiles[uid],
                       "opinion": opinions_before[uid], "step": step, "elapsed_minutes": step_time["elapsed_minutes"],
                       "post_count": item["post_count"],
                       "agent_parameters": agent_parameters,
                       "opinion_parameters": personal_parameters.get(uid, parameters),
                       "memories": memories, "reflections": item["reflections"]}
            if uid in overrides:
                context["opinion_parameter_overrides"] = overrides[uid]
            if trigger is not None:
                observation, _ = trigger
                context.update(trigger_memory_id=observation["memory_id"],
                               trigger_observation_id=observation["observation_id"],
                               trigger_delivery_channel=observation.get("delivery_channel", "share"),
                               publication_blocked=publication_blocked)
            elif exposure_batch is not None:
                observations_now = [observation for observation, _ in current_exposures]
                context.update(
                    trigger_memory_ids=[observation["memory_id"] for observation in observations_now],
                    trigger_observation_ids=[observation["observation_id"] for observation in observations_now],
                    trigger_delivery_channels=[observation.get("delivery_channel", "share")
                                               for observation in observations_now],
                    publication_blocked=publication_blocked,
                )
            visible_ids = {memory["post_id"] for memory in memories}
            context["observed_posts"] = [
                {key: posts_by_id[post_id][key] for key in ("post_id", "author_id", "text", "stance", "step")}
                for post_id in sorted(visible_ids)
            ]
            context["private_feedback"] = {}
            for memory in memories:
                observation = observations_by_id[memory["observation_id"]]
                if observation.get("feedback_event_id"):
                    feedback = feedback_by_impression.get(observation.get("impression_id"))
                    if feedback is not None:
                        context["private_feedback"][memory["observation_id"]] = {
                            key: feedback[key] for key in (
                                "primary_feedback", "watch_seconds", "completion_rate",
                                "completed_view", "liked", "collected", "not_interested")
                        }
            if is_api:
                context["decision_mode"] = "api"
            return context

        def apply_proposal(uid, context, proposal):
            nonlocal new_users
            if proposal is None:
                return
            validate_decision(proposal, context, observations_by_id, posts_by_id)
            decision = {"decision_id": "d" + str(len(decisions) + 1).zfill(7), "user_id": uid,
                        "step": step, "elapsed_minutes": step_time["elapsed_minutes"],
                        **{key: copy.deepcopy(proposal[key]) for key in (
                            "action", "source_post_id", "observation_id", "evidence_memory_ids",
                            "scheduled_step", "reason")},
                        "executed": proposal["action"] in PUBLICATION_ACTIONS}
            if is_api:
                decision.update(decision_source=proposal.get("decision_source", "environment"),
                                model_call_id=proposal.get("model_call_id"))
                if context.get("trigger_observation_id") is not None:
                    decision.update(trigger_observation_id=context["trigger_observation_id"],
                                    trigger_delivery_channel=context["trigger_delivery_channel"])
                if context.get("trigger_observation_ids") is not None:
                    decision.update(trigger_observation_ids=list(context["trigger_observation_ids"]),
                                    trigger_delivery_channels=list(context["trigger_delivery_channels"]))
                if proposal.get("_decision_skipped"):
                    if proposal["action"] != "read" or proposal["scheduled_step"] is not None:
                        raise ValueError("a skipped model decision must not publish or schedule a post")
                    decision.update(skipped=True, validation_error=copy.deepcopy(proposal["validation_error"]))
                if proposal.get("validation_repaired"):
                    decision.update(validation_repaired=True,
                                    validation_repairs=copy.deepcopy(proposal["validation_repairs"]))
            if "bdi" in proposal:
                decision["bdi"] = copy.deepcopy(proposal["bdi"])
            if "bdi_failed_stage" in proposal:
                decision["bdi_failed_stage"] = proposal["bdi_failed_stage"]
            decisions.append(decision)
            if proposal["action"] in PUBLICATION_ACTIONS:
                observation = observations_by_id[proposal["observation_id"]]
                source = posts_by_id[proposal["source_post_id"]]
                was_new = uid not in activated_at
                new_frontier.append(publish(uid, step, proposal["action"], source, observation, proposal))
                new_users += was_new

        def decide_contexts(contexts):
            nonlocal cancelled
            if not contexts or cancelled:
                return
            parallel = is_api and getattr(policy, "max_concurrent_calls", 1) > 1
            proposals = {}
            try:
                if parallel:
                    proposals = policy.decide_batch(contexts)
            except Exception as exc:
                if not (is_api and isinstance(exc, APIPolicyError) and cancellation_requested()):
                    raise
                cancelled = True
            for uid, context in contexts.items():
                proposal = proposals.get(uid)
                if cancellation_requested():
                    cancelled = True
                try:
                    if not parallel and not cancelled:
                        proposal = policy.decide(copy.deepcopy(context), rng)
                except Exception as exc:
                    # Preserve the audit of an in-flight cancelled request,
                    # then finish deterministic attitude updates for the step.
                    if not (is_api and isinstance(exc, APIPolicyError) and cancellation_requested()):
                        raise
                    cancelled = True
                apply_proposal(uid, context, proposal)

        if is_api:
            if posim_bdi:
                # POSIM runs one perception/BDI cycle for an active agent in a
                # time step, with all posts exposed in that step as one batch.
                contexts = {uid: make_context(uid, exposure_batch=incoming[uid])
                            for uid in round_users if incoming[uid]}
                decide_contexts(contexts)
            else:
                # In direct mode, process one contact per user in each parallel wave.
                contact_queues = {uid: list(incoming[uid]) for uid in round_users}
                while not cancelled and any(contact_queues.values()):
                    contexts = {}
                    for uid in round_users:
                        if contact_queues[uid]:
                            trigger = contact_queues[uid].pop(0)
                            blocked = state[uid]["last_post_step"] == step
                            contexts[uid] = make_context(uid, trigger, publication_blocked=blocked)
                    decide_contexts(contexts)
            if (not cancelled and scheduler is not None
                    and (posim_bdi or not weibo_recommendation)):
                idle_contexts = {uid: make_context(uid) for uid in round_users
                                 if not incoming[uid] and retrieved_by_uid[uid]}
                decide_contexts(idle_contexts)
        else:
            contexts = {}
            for uid in round_users:
                idle_reconsideration = scheduler is not None and retrieved_by_uid[uid]
                if not cancelled and (incoming[uid] or idle_reconsideration):
                    contexts[uid] = make_context(uid)
            decide_contexts(contexts)

        for uid in round_users:
            received = incoming[uid]
            if received:
                contacts[uid] += len(received)
                response = personal_parameters.get(uid, parameters)
                epsilon, mu = response["confidence_threshold"], response["convergence_rate"]
                accepted = []
                for observation, post in received:
                    stance = observation.get("perceived_stance", post["stance"])
                    distance = abs(opinions_before[uid] - stance)
                    if distance <= epsilon or math.isclose(distance, epsilon, rel_tol=0.0, abs_tol=1e-12):
                        accepted.append(stance)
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
        if scheduler is not None:
            scheduler.record_publications(step_time["elapsed_minutes"], len(new_frontier))
        frontier = new_frontier
        if cancellation_requested():
            cancelled = True
        if scheduler is None and not cancelled and not frontier and extinct_step is None and not recommendation_can_continue(step):
            extinct_step = step
        times.append({"step": step, "new_activated_users": new_users, "cumulative_activated_users": len(activated_at),
                      "active_spreaders": len({post["author_id"] for post in frontier}), "activation_rate": len(activated_at) / population,
                      "new_posts": len(frontier), "cumulative_posts": len(posts), **step_time})
        if scheduler is not None:
            times[-1].update({key: activity_rows[-1][key] for key in ("online_users", "expected_online_users", "circadian_factor")})
        if recommendation_enabled:
            times[-1].update(new_impressions=step_impressions, cumulative_impressions=len(impressions),
                             new_opens=step_opens, new_share_contacts=step_shares)
        if xhs_recommendation:
            times[-1].update(new_completed_views=step_completed_views,
                             new_likes=step_likes, new_collections=step_collections,
                             new_not_interested=step_not_interested)
        opinion_times.append(opinion_snapshot(step, sum(len(items) for items in incoming.values()), step_updates))
        if progress_callback:
            progress_callback(step, requested_steps)
        if cancelled or (natural and extinct_step is not None):
            break

    def feedback_profile(uid):
        rows = [row for row in feedback_events if row["target_user_id"] == uid]
        positive, negative = {}, {}
        for row in rows:
            target = negative if row["not_interested"] else positive
            if row["not_interested"] or row["liked"] or row["collected"] or row["completed_view"]:
                for topic in row["topic_labels"]:
                    target[topic] = target.get(topic, 0) + 1
        ranked = lambda values: [{"topic": key, "signals": values[key]}
                                 for key in sorted(values, key=lambda key: (-values[key], key))[:10]]
        return {"initial_interests": list(profiles[uid]["interests"]),
                "feedback_events": len(rows), "opened": sum(row["opened"] for row in rows),
                "positive_topics": ranked(positive), "negative_topics": ranked(negative),
                "calibrated": False}

    nodes = [{"id": uid, "label": users[uid]["display_name"], "cohort_id": users[uid]["cohort_id"], "role": users[uid]["role"],
              "activated": uid in activated_at, "activated_at_step": activated_at.get(uid), "parent_user_id": parents.get(uid),
              "depth": depths.get(uid), "initial_opinion": initial[uid], "final_opinion": opinions[uid],
              "message_stance": first_post[uid]["stance"] if uid in first_post else None,
              "propagation_action": first_post[uid]["action"] if uid in first_post else None,
              "activated_at_minutes": elapsed_minutes(activated_at[uid]) if uid in activated_at else None} for uid in ordered]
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
                   "elapsed_minutes": post["elapsed_minutes"], "action": post["action"],
                   **({"delivery_channel": observations_by_id[post["source_observation_id"]]["delivery_channel"],
                       "impression_id": observations_by_id[post["source_observation_id"]].get("impression_id")}
                      if recommendation_enabled else {})} for post in posts if post["parent_post_id"] is not None]
    canonical = json.dumps(dataset, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    result = {
        "summary": {"population_users": population, "initial_publishers": len(seeds), "total_activated_users": len(activated_at),
                    "newly_activated_users": len(activated_at) - len(seeds), "activation_rate": len(activated_at) / population,
                    "peak_step": peak, "max_depth": max(depths.values()),
                    "cross_cohort_transmissions": sum(users[edge["source"]]["cohort_id"] != users[edge["target"]]["cohort_id"] for edge in first_edges),
                    "steps_completed": completed_steps, "requested_steps": requested_steps, "extinct_step": extinct_step,
                    "finished_reason": "cancelled" if cancelled else ("horizon_reached" if duration is not None else ("extinct" if extinct_step is not None else "horizon_reached")), "real_exposure_users": None, "views": None,
                    "opinion_changed_users": sum(opinions[uid] != initial[uid] for uid in ordered),
                    "initial_mean_opinion": opinion_times[0]["mean_opinion"],
                    "final_mean_opinion": opinion_times[-1]["mean_opinion"], "simulated_contacts": len(observations),
                    "endorse_transmissions": sum(post["action"] == "endorse" for post in posts),
                    "criticize_transmissions": sum(post["action"] == "criticize" for post in posts),
                    "comment_transmissions": sum(post["action"] == "comment" for post in posts), "total_posts": len(posts),
                    "repeated_publications": len(posts) - len(activated_at), "agent_decisions": len(decisions),
                    "agent_reflections": sum(len(state[uid]["reflections"]) for uid in ordered),
                    "simulated_duration_minutes": elapsed_minutes(completed_steps), "peak_time_minutes": elapsed_minutes(peak) if peak is not None else None,
                    "extinct_time_minutes": elapsed_minutes(extinct_step) if extinct_step is not None else None,
                    "final_freshness_factor": timing(completed_steps)["freshness_factor"]},
        "timeseries": {"time_unit": "step", "elapsed_time_unit": "minute", "step_minutes": dt,
                       "step_zero_includes_publishers": True, "items": times},
        "graph": {"graph_type": "simulated_activation_forest", "nodes": nodes, "edges": first_edges},
        "cohorts": {"population_scope": "imported_users", "deduplication_key": "user_id", "membership_rule": "one_primary_cohort_per_user", "items": cohorts},
        "opinions": {"model": "deffuant_inspired_one_sided", "parameters": parameters, "content_stance": content["stance"],
                     **({"stance_perception": PERSONAL_SCALE} if personal_scale else {}),
                     "items": [{"user_id": uid, "initial_opinion": initial[uid], "final_opinion": opinions[uid],
                                "opinion_change": opinions[uid] - initial[uid], "contact_count": contacts[uid], "update_count": updates[uid],
                                **({"opinion_neutral_point": neutral_by_user[uid]} if personal_scale else {}),
                                **({"opinion_parameter_overrides": overrides[uid]} if uid in overrides else {})} for uid in ordered],
                     "timeseries": opinion_times, "events": opinion_events},
        "agents": {"policy": "local_rules", "parameters": agent_parameters,
                   "items": [{"user_id": uid, "role": users[uid]["role"], "profile_used": profiles[uid], "opinion": opinions[uid],
                              "memory_count": len(state[uid]["memories"]), "post_count": state[uid]["post_count"],
                              "seen_posts": sorted(state[uid]["seen_posts"]),
                              "memories": [{key: memory[key] for key in MEMORY_KEYS if key in memory} for memory in state[uid]["memories"]],
                              "reflections": state[uid]["reflections"], "plan": None,
                              **({"recommendation_feedback": feedback_profile(uid)} if xhs_recommendation else {})}
                             for uid in ordered], "decisions": decisions},
        "propagation": {"graph_type": "simulated_post_forest", "posts": posts, "edges": post_edges, "observations": observations},
        "metadata": {"schema_version": "1.0", "engine": request["engine"], "engine_version": TIMED_ENGINE_VERSION if duration is not None else ENGINE_VERSION,
                     "result_kind": "simulation", "data_kind": dataset["provenance"]["kind"],
                     "data_provenance_description": dataset["provenance"]["description"], "dataset_id": dataset["dataset_id"],
                     "data_version": dataset["data_version"], "dataset_sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
                     "event_id": dataset["event"]["event_id"], "platform_id": dataset["platform"]["platform_id"],
                     "content_id": content["content_id"], "content_modality": content["modality"], "scenario_name": request["scenario_name"],
                     "publisher_ids": request["publisher_ids"], "requested_steps": requested_steps,
                     **({"random_seed": seed} if seed is not None else {}),
                     "time_unit": "step", "elapsed_time_unit": "minute", "content_effect_modeled": True, "opinion_effect_modeled": True,
                     "text_semantics_modeled": False, "profile_effect_modeled": True, "behavior_rules_applied": False,
                     "time_parameters": timing_parameters, "time_decay_modeled": True, "opinion_parameters": parameters,
                     "agent_policy": "local_rules", "agent_parameters": agent_parameters, "agent_effect_modeled": True, "llm_used": False,
                     "memory_retrieval_mode": "recency_importance_structured_relevance", "reflection_mode": "evidence_based_rule_summary",
                     "limitations": [
                         "本引擎借鉴Generative Agents的独立记忆、检索、反思与计划结构，使用本地显式规则，不调用大模型，非完整论文复现。",
                         ("规则 Agent 使用角色、活跃度、兴趣与个人量尺。个人解读由数值换算生成。"
                          if personal_scale else
                          ("规则 Agent 结合角色、活跃度与结构化兴趣判断表达行为。" if overrides else
                           "画像仅使用角色、有限活跃度及结构化兴趣标签；不根据地区、职业推断态度，不理解正文语义。")),
                         "每个用户仅访问自身实际接触记录与检索记忆；反思是证据均值规则摘要，不是新增事实或真实心理推理。",
                         "所有非种子帖都引用更早的真实模拟接触；完整路径在帖子事件图，用户激活森林仅记录首次参与。",
                         "行为、接触、态度与路径均为模拟量，不等于真实曝光、转发或现实因果，未经真实云南旅游数据校准。",
                         "信息从原始话题首发计龄，重复发表、反驳及评论不重置年龄；新鲜度只衰减接触概率。",
                         "Deffuant思想更新仅在本轮成功接触后按轮初态度执行一次；规则策略不重复修改数值态度。",
                         "仿真分钟、角色行为、半衰期、记忆与冷却参数均为场景假设；不包含平台推荐或跨平台传播。",
                         "个人发表次数包含种子帖子；每步最多发表一次，冷却期间的表达意向保留为可核验的到期计划。",
                     ]},
    }
    if personal_scale:
        result["metadata"]["stance_perception"] = PERSONAL_SCALE
        result["metadata"]["limitations"].append(
            "个人解读分由帖子参考分和个人中立点换算；缺少输入时使用合成中立点。此量尺尚未用真实数据校准。"
        )
    if recommendation_enabled:
        recommendation_users = {row["target_user_id"] for row in observations if row["delivery_channel"] == "recommendation"}
        share_users = {row["target_user_id"] for row in observations if row["delivery_channel"] == "share"}
        result["summary"].update(
            simulated_impressions=len(impressions), simulated_opens=sum(row["opened"] for row in impressions),
            recommended_impressions=sum(not row["is_existing_relation"] for row in impressions),
            relation_impressions=sum(row["is_existing_relation"] for row in impressions),
            recommendation_opens=sum(row["delivery_channel"] == "recommendation" for row in observations),
            nonrelation_recommendation_opens=sum(row["opened"] and not row["is_existing_relation"] for row in impressions),
            share_contacts=sum(row["delivery_channel"] == "share" for row in observations),
            recommendation_reached_users=len(recommendation_users), share_reached_users=len(share_users),
            both_sources_users=len(recommendation_users & share_users),
        )
        result["propagation"]["impressions"] = impressions
        result["metadata"].update(
            recommendation_mode=recommendation_parameters["mode"],
            recommendation_parameters=dict(recommendation_parameters),
            platform_recommendation_modeled=True,
            modality_effect_modeled=False,
            delivery_mode="share_plus_recommendation",
            delivery_channel_definitions={"share": "沿输入有向关系成功接触", "recommendation": "推荐信息流展示后打开，包括关系内外用户"},
        )
    if weibo_recommendation:
        from weibo_engagement import VERSION as ENGAGEMENT_VERSION, count_engagement, sample_engagement

        recommended_posts = Counter(edge["action"] for edge in post_edges
                                    if edge["delivery_channel"] == "recommendation")
        engagement = sample_engagement(content, posts, observations, profiles, random_stream("weibo-engagement"))
        seed_posts = {post["post_id"] for post in posts if post["action"] == "seed"}
        seed_responses = Counter(edge["action"] for edge in post_edges if edge["source_post_id"] in seed_posts)
        seed_interactions = count_engagement([event for event in engagement if event["post_id"] in seed_posts])
        seed_interactions.update(reposts=seed_responses["endorse"] + seed_responses["criticize"],
                                 comments=seed_responses["comment"])
        by_step = defaultdict(list)
        for event in engagement:
            by_step[event["step"]].append(event)
        for row in times:
            row.update({"new_" + key: value for key, value in count_engagement(by_step.get(row["step"], ())).items()})
        result["propagation"]["engagement_events"] = engagement
        result["summary"].update(
            recommendation_comments=recommended_posts["comment"],
            recommendation_shares=recommended_posts["endorse"] + recommended_posts["criticize"],
            seed_post_interactions=seed_interactions,
            **{"simulated_" + key: value for key, value in count_engagement(engagement).items()},
        )
        result["metadata"].update(engine_version=WEIBO_API_ENGINE_VERSION if is_api else WEIBO_ENGINE_VERSION,
                                  weibo_engagement_model=ENGAGEMENT_VERSION,
                                  weibo_open_policy="compatible_api" if is_api else "local_rules")
        result["metadata"]["limitations"][7] = (
            "微博推荐采用关系、话题兴趣、近期互动和新鲜度的公开机制近似。"
            "展示配额优先给高分匹配。是否点开由用户 Agent 结合自身画像和帖子预览决定。"
            "互动热度来自任务内的近期模拟行为。"
        )
        result["metadata"]["limitations"].append(
            "微博点赞、收藏和播放由未校准规则在成功接触后抽样，每个用户对同一帖子各计至多一次；"
            "播放只统计视频开始播放。三项互动不参与本轮的传播决策、推荐排序或 POSIM 热度计算。"
        )
    if xhs_recommendation:
        result["summary"].update(
            simulated_watch_seconds=round(sum(row["watch_seconds"] for row in feedback_events), 2),
            simulated_completed_views=sum(row["completed_view"] for row in feedback_events),
            simulated_likes=sum(row["liked"] for row in feedback_events),
            simulated_collections=sum(row["collected"] for row in feedback_events),
            simulated_not_interested=sum(row["not_interested"] for row in feedback_events),
            recommendation_comments=sum(row["public_action"] == "comment" for row in feedback_events),
            recommendation_shares=sum(row["public_action"] == "share" for row in feedback_events),
        )
        result["propagation"]["feedback_events"] = feedback_events
        result["metadata"].update(
            engine_version=(XHS_PUBLIC_OLLAMA_ENGINE_VERSION if is_api else XHS_PUBLIC_ENGINE_VERSION)
            if recommendation_mode == "xiaohongshu_public_v2"
            else (XHS_OLLAMA_ENGINE_VERSION if is_api else XHS_ENGINE_VERSION),
            private_feedback_mode="synthetic_rules",
        )
        result["metadata"]["limitations"][7] = (
            "小红书推荐为公开备案及小红书团队论文机制的工程近似：多路召回、CTR式排序、长序列多样性、冷启动及兴趣发现有公开依据，"
            "但数值权重和概率均未公开且尚未用课题一数据校准；记录的是模拟展示与打开，不是小红书真实曝光或点击。"
        )
        result["metadata"]["limitations"].append(
            "推荐叠加于原关系分享通路；分享不受信息流上线、展示额度或基础打开概率限制。同一帖子成功分享接触后不再向该用户推荐；推荐展示每人每帖至多一次。"
        )
        result["metadata"]["limitations"].append(
            "观看时长、完播、点赞、收藏和不感兴趣由透明的合成规则生成并从下一轮影响排序；评论与转发仍由Agent决策。反馈概率未经真实日志校准，不代表小红书用户实测行为。"
        )
        for item in result["agents"]["items"]:
            item["shown_posts"] = sorted(shown_posts[item["user_id"]])
    if scheduler is not None:
        from activity_model import VERSION as ACTIVITY_VERSION
        result["activity"] = {"model": "hawkes_circadian_v1", "version": ACTIVITY_VERSION,
                              "parameters": dict(activity_parameters), "items": activity_rows}
        result["summary"].update(online_sessions=sum(row["online_users"] for row in activity_rows),
                                  unique_online_users=len(online_union),
                                  pending_share_deliveries=sum(len(values) for values in pending_shares.values()))
        result["metadata"].update(activity_model="hawkes_circadian_v1", activity_version=ACTIVITY_VERSION,
                                   activity_parameters=dict(activity_parameters))
        result["metadata"]["limitations"].append("动态上线为未校准的Hawkes驱动离散窗口近似；上线不等于展示、打开或发表。离线分享暂存至上线后尝试；仅实际帖子激励后续上线。")
    if is_api:
        if hasattr(policy, "report"):
            report = policy.report()
        else:
            # Dependency-injected test policies do not pretend to have made
            # model calls. The public API always constructs APIPolicy.
            from api_policy import PROMPT_VERSION
            report = {"provider": request["llm_parameters"]["provider"],
                      "model": request["llm_parameters"]["model"], "model_digest": "",
                      "prompt_version": PROMPT_VERSION, "endpoint": "test-policy",
                      "parameters": dict(request["llm_parameters"]), "calls": [],
                      "summary": {"call_count": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_duration_seconds": 0.0}}
        architecture = decision_architecture
        if architecture == "posim_bdi":
            from bdi_policy import BDI_VERSION
            result["agents"]["cognitive_architecture"] = architecture
            for item in result["agents"]["items"]:
                item["bdi_state"] = policy.cognitive_state(item["user_id"]) if hasattr(policy, "cognitive_state") else None
            result["metadata"].update(cognitive_architecture=architecture, cognitive_version=BDI_VERSION)
            report["cognitive_architecture"] = architecture
        result["llm"] = report
        result["metadata"]["llm_max_concurrent_calls"] = getattr(policy, "max_concurrent_calls", 1)
        result["summary"]["llm_calls"] = report["summary"]["call_count"]
        direct_cycles = sum("trigger_observation_id" in decision for decision in decisions)
        processed_exposures = direct_cycles + sum(
            len(decision.get("trigger_observation_ids", ())) for decision in decisions
        )
        model_cycles = sum(decision.get("model_call_id") is not None for decision in decisions)
        result["summary"].update(
            api_contact_decisions=processed_exposures,
            api_decision_cycles=model_cycles,
            api_exposures_processed=processed_exposures,
        )
        correction_counts = {"llm_" + name: report["summary"].get(name, 0) for name in (
            "corrected_decisions", "retried_calls", "skipped_decisions", "invalid_calls")}
        result["summary"].update(correction_counts)
        result["metadata"].update(correction_counts)
        result["agents"]["policy"] = "compatible_api"
        generated = any(isinstance(row.get("response"), dict) and isinstance(row["response"].get("message"), dict)
                        for row in report["calls"])
        result["metadata"].update(
            engine_version=(result["metadata"]["engine_version"] if recommendation_enabled else
                            TIMED_OLLAMA_ENGINE_VERSION if duration is not None else OLLAMA_ENGINE_VERSION),
            agent_policy="compatible_api", decision_mode="api",
            api_decision_trigger_mode=("per_active_user_step_exposure_batch" if posim_bdi
                                       else "per_successful_contact"),
            llm_used=generated, llm_parameters=dict(request["llm_parameters"]),
            llm_model=report["model"], llm_provider=report["provider"], llm_model_digest=report["model_digest"],
            llm_prompt_version=report["prompt_version"], text_semantics_modeled=generated,
        )
        result["metadata"]["limitations"] = (["Hawkes及昼夜参数未经校准；上线不是展示或发表，离线分享排队，仅实际发表驱动后续激励。"] if scheduler is not None else []) + [
            "本引擎通过用户为本次任务提供的外部模型 API 选择行为；每位用户独立记忆，共享所选模型。",
            ("本次使用POSIM启发的三阶段认知适配，保存信念、动机与意图；不是原论文整套仿真复现。" if architecture == "posim_bdi" else "大模型仅输出行为及简短依据。") + "帖子正文仍是模板，记忆检索和反思仍为规则实现。",
            "模型只能引用本人已接触的来源和证据；环境独立核验来源、时间与冷却计划。",
            ("POSIM BDI按活跃用户和时间步聚合本步成功接触为一个感知批次，再依次执行信念、动机与意图三个模型阶段；不是每条接触分别运行三阶段。"
             if posim_bdi else
             "直接决策为每条成功接触分别触发一次来源绑定的模型请求；纠错重试会增加请求。"),
            "大模型对正文的解释未经行为准确性验证；不代表真实心理或经过校准的云南人群行为。",
            "大模型选择不估计行为概率。成功父边的probability与action_probability为null，模型决定点开时接触概率也为null。",
            "仅缺所选合法来源的证据列表可机械补齐并记录；其他无效输出最多尝试三次，仍无效则明确跳过本次决策，不发表或创建计划。",
            "跳过次数与原始响应保留用于分析；跳过不代表用户选择阅读或忽略，可能影响后续模拟路径。",
            "模型缺失、服务不可达、超时或调用预算耗尽仍会明确失败，不自动切回规则策略。",
            "同一随机种子不足以保证大模型重新推理结果完全一致；完整请求、响应与动作记录用于审计和重放依据。",
            *result["metadata"]["limitations"][3:9],
        ]
        if weibo_recommendation:
            result["metadata"]["limitations"].append(
                "微博信息流按每个用户每步聚合预览，由模型判断逐帖点开或划过。"
                "模型选择不估计点开概率。只有点开的帖子形成后续接触记录。"
            )
            result["metadata"]["limitations"].append(
                ("微博POSIM BDI把同一活跃用户在同一步的成功关系分享和推荐打开合并为一个感知批次；冷却待办到期由环境执行。"
                 if posim_bdi else
                 "微博中每条成功关系分享或推荐打开分别触发模型决策；冷却待办到期由环境执行，不增加模型调用。")
            )
        result["metadata"]["limitations"].append(
            "API 密钥不保存在任务及审计文件中；请求文本和合成用户画像会发送给所选第三方服务，可能产生费用，需依据该服务的隐私与计费条款使用。"
        )
        if xhs_recommendation:
            result["metadata"]["limitations"].append(
                "小红书式推荐只借鉴公开研究并使用合成排序权重；候选、模拟展示、打开和模型动作须分开解释，图像像素和视频帧尚未理解。"
            )
    if overrides:
        result["metadata"]["limitations"].append(
            "接纳门槛、态度调整比例和两种传播倾向优先使用接收者画像中的显式值，缺项回退到场景默认值。"
        )
    if natural or cancelled or duration is not None:
        # Repeated authors can deepen the complete post path without adding a
        # new person to the compatibility first-participation forest.
        result["summary"]["max_post_depth"] = max((post["depth"] for post in posts), default=0)
        result["metadata"].update(run_until_extinct=natural, partial_result=cancelled,
                                  stopping_reason="user_cancelled" if cancelled else ("time_horizon_reached" if duration is not None else "extinct"))
    if duration is not None:
        result["summary"]["requested_duration_minutes"] = duration
    return result
