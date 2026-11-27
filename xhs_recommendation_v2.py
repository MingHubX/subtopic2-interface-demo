"""Auditable approximation of Xiaohongshu's publicly described recommender.

The production model and weights are private.  This implementation only
translates mechanisms disclosed in Xiaohongshu-authored papers and the public
algorithm filing into a deterministic simulation pipeline:

* multi-source recall from interests, recent opens, relations, engagement and
  cold-start/discovery candidates;
* personalized ranking with explicit, uncalibrated engineering weights;
* sequence-aware author/content diversity re-ranking;
* score-, position- and fatigue-aware opening probability.

It never mutates inputs and uses only the caller-provided random generator.
"""

import math
import re


MODE = "xiaohongshu_public_v2"
VERSION = "xiaohongshu-public-mechanism-2.1-feedback"

# These are transparent simulation weights, not Xiaohongshu production
# weights.  The mechanism categories are public; their numerical combination
# must be calibrated when authorized task-one logs become available.
WEIGHTS = {
    "interest_match": 0.28,
    "recent_behavior_match": 0.20,
    "relation_strength": 0.10,
    "engagement_quality": 0.15,
    "recency": 0.10,
    "cold_start": 0.10,
    "interest_discovery": 0.07,
}

# Private feedback is an explicit simulation extension.  The signs follow the
# public mechanism categories, while the numerical values are uncalibrated.
FEEDBACK_ADJUSTMENT = {"positive_match": 0.12, "negative_match": -0.22}


def _clip(value, low=0.0, high=1.0):
    return max(low, min(high, float(value)))


def _text_tokens(values):
    """Return deterministic lexical features for Chinese and Latin text."""
    text = " ".join(value for value in values if isinstance(value, str)).casefold()
    tokens = set(re.findall(r"[a-z0-9_]+", text))
    for run in re.findall(r"[\u3400-\u9fff]+", text):
        tokens.update(run)
        tokens.update(run[i:i + 2] for i in range(len(run) - 1))
    return tokens


def _similarity(left, right):
    if not left or not right:
        return 0.0
    return len(left & right) / math.sqrt(len(left) * len(right))


def _elapsed(post, step_minutes):
    return float(post.get("elapsed_minutes", post["step"] * step_minutes))


def _post_tokens(post, content, profiles):
    metadata = content.get("metadata") if isinstance(content.get("metadata"), dict) else {}
    tags = []
    for key in ("recommendation_topics", "visual_tags", "categories", "hashtags"):
        value = metadata.get(key, [])
        if isinstance(value, list):
            tags.extend(item for item in value if isinstance(item, str))
    author = profiles.get(post["author_id"], {})
    interests = author.get("interests", []) if isinstance(author, dict) else []
    return _text_tokens([
        content.get("title", ""), content.get("text", ""), post.get("text", ""),
        *(interests if isinstance(interests, list) else []), *tags,
    ])


def _user_tokens(profile):
    interests = profile.get("interests", []) if isinstance(profile, dict) else []
    return _text_tokens(interests if isinstance(interests, list) else [])


def _rank_score(components):
    return _clip(math.fsum(WEIGHTS[key] * components[key] for key in WEIGHTS))


def _top(candidates, key, count):
    return sorted(candidates, key=lambda row: (-key(row), row["post_id"]))[:count]


def _recall(candidates, feed_size):
    """Build a union of public-mechanism recall pools and retain provenance."""
    if not candidates:
        return []
    pool_size = max(2, feed_size * 3)
    pools = {
        "interest": _top(candidates, lambda row: row["score_components"]["interest_match"], pool_size),
        "recent_open_i2i": _top(candidates, lambda row: row["score_components"]["recent_behavior_match"], pool_size),
        "social": _top([row for row in candidates if row["is_existing_relation"]],
                       lambda row: row["score_components"]["relation_strength"], pool_size),
        "engagement": _top(candidates, lambda row: row["score_components"]["engagement_quality"], pool_size),
        "cold_start": _top(candidates, lambda row: row["score_components"]["cold_start"], pool_size),
        "interest_discovery": _top(candidates, lambda row: row["score_components"]["interest_discovery"], pool_size),
    }
    recalled = {}
    for source, rows in pools.items():
        for row in rows:
            recalled.setdefault(row["post_id"], row)["recall_sources"].add(source)
    result = []
    for post_id in sorted(recalled):
        row = recalled[post_id]
        row["recall_sources"] = sorted(row["recall_sources"])
        result.append(row)
    return result


def recommend_step_v2(*, posts, users, profiles, relations, content, shown_posts,
                      observations, feedback=None, elapsed_minutes, step_minutes,
                      half_life_minutes, parameters, rng, active_user_ids=None):
    """Return ordered displays for the public-mechanism v2 feed."""
    feed_size = parameters["feed_size"]
    max_impressions = parameters["max_impressions_per_step"]
    daily_sessions = parameters["daily_sessions_at_full_activity"]
    exploration_rate = parameters["exploration_rate"]
    configured_open_probability = parameters["open_probability"]

    eligible = [post for post in posts if _elapsed(post, step_minutes) < elapsed_minutes]
    if not eligible or feed_size <= 0 or max_impressions <= 0:
        return []
    posts_by_id = {post["post_id"]: post for post in posts}
    token_by_post = {post["post_id"]: _post_tokens(post, content, profiles) for post in eligible}
    relation_strength = {
        (row["source_user_id"], row["target_user_id"]): row["activation_probability"]
        for row in relations
    }

    impression_count = {}
    for post_ids in shown_posts.values():
        for post_id in post_ids:
            impression_count[post_id] = impression_count.get(post_id, 0) + 1
    prior_opens = {}
    opened_by_user = {}
    for row in observations:
        if row.get("elapsed_minutes", -math.inf) >= elapsed_minutes:
            continue
        if row.get("delivery_channel") != "recommendation":
            continue
        post_id = row["post_id"]
        prior_opens[post_id] = prior_opens.get(post_id, 0) + 1
        opened_by_user.setdefault(row["target_user_id"], []).append(post_id)
    feedback_by_user = {}
    feedback_by_post = {}
    for row in feedback or ():
        if row.get("elapsed_minutes", -math.inf) >= elapsed_minutes:
            continue
        post_id = row.get("post_id")
        target = row.get("target_user_id")
        if post_id not in posts_by_id or target not in users:
            continue
        feedback_by_user.setdefault(target, []).append(row)
        stats = feedback_by_post.setdefault(post_id, {
            "liked": 0, "collected": 0, "completed_view": 0, "not_interested": 0,
        })
        for key in stats:
            stats[key] += int(bool(row.get(key)))
    responses = {}
    for post in eligible:
        parent_id = post.get("parent_post_id")
        if parent_id:
            responses[parent_id] = responses.get(parent_id, 0) + 1

    if active_user_ids is not None:
        active_users = sorted(set(active_user_ids) & users.keys())
    else:
        active_users = []
        for uid in sorted(users):
            activity = profiles[uid]["activity_level"]
            probability = 1.0 - math.exp(-daily_sessions * activity * step_minutes / 1440.0)
            if rng.random() < probability:
                active_users.append(uid)
    active_users.sort(key=lambda uid: (rng.random(), uid))

    feed_by_user = {}
    for uid in active_users:
        already_shown = set(shown_posts.get(uid, ()))
        user_interest = _user_tokens(profiles[uid])
        recent_open_tokens = [token_by_post[post_id] for post_id in opened_by_user.get(uid, ())
                              if post_id in token_by_post][-20:]
        history_tokens = set().union(*recent_open_tokens) if recent_open_tokens else set()
        user_feedback = feedback_by_user.get(uid, ())[-40:]
        positive_ids = [row["post_id"] for row in user_feedback
                        if not row.get("not_interested") and
                        (row.get("liked") or row.get("collected") or row.get("completed_view"))]
        negative_ids = [row["post_id"] for row in user_feedback if row.get("not_interested")]
        positive_sets = [token_by_post[post_id] for post_id in positive_ids if post_id in token_by_post]
        negative_sets = [token_by_post[post_id] for post_id in negative_ids if post_id in token_by_post]
        positive_tokens = set().union(*positive_sets) if positive_sets else set()
        negative_tokens = set().union(*negative_sets) if negative_sets else set()
        history_post_tokens = [token_by_post[post_id] for post_id in already_shown if post_id in token_by_post]
        author_counts = {}
        for post_id in already_shown:
            shown = posts_by_id.get(post_id)
            if shown:
                author_counts[shown["author_id"]] = author_counts.get(shown["author_id"], 0) + 1

        candidates = []
        for post in eligible:
            post_id = post["post_id"]
            source_uid = post["author_id"]
            if source_uid == uid or post_id in already_shown:
                continue
            age = max(0.0, elapsed_minutes - _elapsed(post, step_minutes))
            recency = 2.0 ** (-age / 1440.0)
            impressions = impression_count.get(post_id, 0)
            opens = prior_opens.get(post_id, 0)
            response_count = responses.get(post_id, 0)
            post_feedback = feedback_by_post.get(post_id, {})
            positive_engagement = (1.2 * post_feedback.get("liked", 0) +
                                   1.8 * post_feedback.get("collected", 0) +
                                   0.5 * post_feedback.get("completed_view", 0))
            negative_engagement = 2.0 * post_feedback.get("not_interested", 0)
            engagement_quality = _clip((1.0 + opens + 1.5 * response_count + positive_engagement) /
                                       (4.0 + impressions + 1.5 * response_count +
                                        positive_engagement + negative_engagement))
            base_interest_match = _similarity(user_interest, token_by_post[post_id])
            positive_match = _similarity(positive_tokens, token_by_post[post_id])
            negative_match = _similarity(negative_tokens, token_by_post[post_id])
            interest_match = _clip(0.75 * base_interest_match + 0.35 * positive_match -
                                   0.45 * negative_match)
            recent_match = _clip(_similarity(history_tokens, token_by_post[post_id]) +
                                 0.30 * positive_match - 0.55 * negative_match)
            cold_start = recency / (1.0 + impressions)
            novelty = 1.0 - max(interest_match, recent_match)
            components = {
                "interest_match": interest_match,
                "recent_behavior_match": recent_match,
                "relation_strength": relation_strength.get((source_uid, uid), 0.0),
                "engagement_quality": engagement_quality,
                "recency": recency,
                "cold_start": cold_start,
                "interest_discovery": novelty * (0.5 * recency + 0.5 * engagement_quality),
                "feedback_positive_match": positive_match,
                "feedback_negative_match": negative_match,
            }
            feedback_adjustment = (FEEDBACK_ADJUSTMENT["positive_match"] * positive_match +
                                   FEEDBACK_ADJUSTMENT["negative_match"] * negative_match)
            candidates.append({
                "post_id": post_id,
                "source_user_id": source_uid,
                "channel": "recommendation",
                "is_existing_relation": (source_uid, uid) in relation_strength,
                "score_components": components,
                "base_ranking_score": _clip(_rank_score(components) + feedback_adjustment),
                "feedback_adjustment": feedback_adjustment,
                "recall_sources": set(),
                "_tokens": token_by_post[post_id],
            })
        candidates = _recall(candidates, feed_size)

        selected = []
        selected_tokens = []
        selected_authors = set()
        for _slot in range(min(feed_size, len(candidates))):
            ranked = []
            for candidate in candidates:
                comparisons = history_post_tokens + selected_tokens
                similarity = max((_similarity(candidate["_tokens"], prior) for prior in comparisons), default=0.0)
                author_penalty = 0.08 if candidate["source_user_id"] in selected_authors else 0.0
                author_penalty += min(0.08, 0.02 * author_counts.get(candidate["source_user_id"], 0))
                diversity_penalty = 0.12 * similarity + author_penalty
                score = _clip(candidate["base_ranking_score"] - diversity_penalty)
                ranked.append((candidate, score, diversity_penalty, similarity))
            ranked.sort(key=lambda row: (-row[1], row[0]["post_id"]))
            exploring = rng.random() < exploration_rate and len(ranked) > 1
            picked_row = ranked[0]
            if exploring:
                discovery = [row for row in ranked[1:] if "interest_discovery" in row[0]["recall_sources"]]
                tail = discovery or ranked[1:]
                picked_row = tail[min(int(rng.random() * len(tail)), len(tail) - 1)]
            picked, score, diversity_penalty, sequence_similarity = picked_row
            candidates.remove(picked)
            selected_authors.add(picked["source_user_id"])
            selected_tokens.append(picked["_tokens"])
            public = {key: value for key, value in picked.items() if not key.startswith("_")}
            public.update(
                target_user_id=uid,
                ranking_score=score,
                diversity_penalty=diversity_penalty,
                sequence_similarity=sequence_similarity,
                selection_mode="interest_discovery" if exploring else "ranked",
                algorithm_version=VERSION,
            )
            selected.append(public)
        feed_by_user[uid] = selected

    freshness = 2.0 ** (-elapsed_minutes / half_life_minutes)
    displays = []
    for slot in range(feed_size):
        for uid in active_users:
            feed = feed_by_user[uid]
            if slot >= len(feed):
                continue
            row = dict(feed[slot])
            score_multiplier = 0.60 + 0.80 * row["ranking_score"]
            position_bias = 1.0 / (1.0 + 0.18 * slot)
            session_fatigue = 1.0 / (1.0 + 0.015 * len(shown_posts.get(uid, ())))
            personalized_open = _clip(configured_open_probability * score_multiplier *
                                      position_bias * session_fatigue)
            row.update(
                rank_position=slot + 1,
                configured_open_probability=configured_open_probability,
                score_multiplier=score_multiplier,
                position_bias=position_bias,
                session_fatigue=session_fatigue,
                base_contact_probability=personalized_open,
                contact_probability=personalized_open * freshness,
            )
            displays.append(row)
            if len(displays) >= max_impressions:
                return displays
    return displays
