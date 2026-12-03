"""微博关系、兴趣和热点信息流的未校准仿真。"""

import math
from collections import Counter, defaultdict


VERSION = "weibo-public-mechanism-1.0"
WEIGHTS = {"relation_strength": 0.35, "topic_interest": 0.30, "recent_heat": 0.20, "recency": 0.15}
HEAT_WINDOW_MINUTES = 360
RECENCY_HALF_LIFE_MINUTES = 180


def recommend_step(*, posts, users, profiles, relations, content, shown_posts,
                   observations, feedback=None, elapsed_minutes, step_minutes,
                   half_life_minutes, parameters, rng, active_user_ids=None):
    """计算一轮微博信息流。候选、关系和互动来自本任务。"""
    eligible = {
        post["post_id"]: post for post in posts if post["elapsed_minutes"] < elapsed_minutes
    }
    if not eligible:
        return []
    connected = {
        (edge["source_user_id"], edge["target_user_id"]): edge["activation_probability"]
        for edge in relations
    }
    recent_after = elapsed_minutes - HEAT_WINDOW_MINUTES
    seen = defaultdict(set)
    heat = Counter()
    for observation in observations:
        pid = observation["post_id"]
        seen[observation["target_user_id"]].add(pid)
        if recent_after <= observation["elapsed_minutes"] < elapsed_minutes:
            heat[pid] += 1
    for post in eligible.values():
        if post.get("parent_post_id") and post["elapsed_minutes"] >= recent_after:
            heat[post["parent_post_id"]] += 2 if post["action"] in ("endorse", "criticize") else 1

    active = sorted(users.keys() & set(active_user_ids)) if active_user_ids is not None else [
        uid for uid in sorted(users)
        if rng.random() < -math.expm1(-parameters["daily_sessions_at_full_activity"]
                                     * profiles[uid]["activity_level"] * step_minutes / 1440)
    ]
    active.sort(key=lambda uid: (rng.random(), uid))
    topic_values = content.get("metadata", {}).get("weibo_topics")
    tags = {tag.casefold() for tag in topic_values if isinstance(tag, str)} if isinstance(topic_values, list) else set()
    base_open = parameters["open_probability"]
    freshness = 2 ** (-elapsed_minutes / half_life_minutes)
    post_features = {
        pid: (1 - math.exp(-heat[pid] / 8),
              2 ** (-(elapsed_minutes - post["elapsed_minutes"]) / RECENCY_HALF_LIFE_MINUTES))
        for pid, post in eligible.items()
    }

    feeds = {}
    for uid in active:
        interests = {tag.casefold() for tag in profiles[uid]["interests"]}
        topic_match = len(tags & interests) / max(1, len(interests))
        unavailable = shown_posts.get(uid, set()) | seen[uid]
        candidates = []
        for pid, post in eligible.items():
            author = post["author_id"]
            if author == uid or pid in unavailable:
                continue
            relation = connected.get((author, uid), 0.0)
            popularity, recent = post_features[pid]
            components = dict(relation_strength=relation, topic_interest=topic_match,
                              recent_heat=popularity, recency=recent)
            score = math.fsum(WEIGHTS[name] * value for name, value in components.items())
            sources = [name for name, available in (
                ("social_relation", relation > 0), ("topic_interest", topic_match > 0),
                ("recent_heat", popularity > 0), ("recent_posts", recent > 0)
            ) if available]
            candidates.append(dict(target_user_id=uid, post_id=pid, source_user_id=author,
                                   channel="recommendation", is_existing_relation=(author, uid) in connected,
                                   ranking_score=score, score_components=components, recall_sources=sources,
                                   algorithm_version=VERSION))
        candidates.sort(key=lambda row: (-row["ranking_score"], row["post_id"]))
        feed = feeds[uid] = []
        for _ in range(min(parameters["feed_size"], len(candidates))):
            explore = len(candidates) > 1 and rng.random() < parameters["exploration_rate"]
            index = rng.randrange(1, len(candidates)) if explore else 0
            row = candidates.pop(index)
            row.update(selection_mode="explore" if explore else "ranked",
                       base_contact_probability=base_open * (0.5 + 0.5 * row["ranking_score"]))
            row["contact_probability"] = row["base_contact_probability"] * freshness
            feed.append(row)

    displays = []
    for slot in range(parameters["feed_size"]):
        for uid in active:
            if slot < len(feeds[uid]):
                displays.append(feeds[uid][slot])
                if len(displays) == parameters["max_impressions_per_step"]:
                    return displays
    return displays
