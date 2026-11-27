"""A small, auditable feed model inspired by published Xiaohongshu work.

This is an engineering approximation, not Xiaohongshu's private production
algorithm. It ranks previously published notes using explicit content and
simulation signals. A returned row means a *simulated display*, not an open,
real platform impression, endorsement, or repost. The caller samples an open
with ``contact_probability`` before creating an observation.

The module has no external dependencies and never mutates its inputs. Its only
randomness comes from the caller-provided generator.
"""

import math
import re


# Uncalibrated engineering weights. They combine public design ideas (content
# matching, social ties, recency, engagement, and feed diversity), not measured
# Xiaohongshu ranking weights. Keep them visible for later calibration.
_WEIGHTS = {
    "interest_match": 0.35,
    "relation_strength": 0.20,
    "recency": 0.20,
    "prior_engagement": 0.15,
    "author_diversity": 0.10,
}


def _compact(value):
    return re.sub(r"\s+", "", value.casefold()) if isinstance(value, str) else ""


def _bigrams(value):
    return {value[i:i + 2] for i in range(len(value) - 1)}


def _interest_match(interests, content, post):
    metadata = content.get("metadata") if isinstance(content.get("metadata"), dict) else {}
    tags = []
    for name in ("recommendation_topics", "visual_tags"):
        items = metadata.get(name, [])
        if isinstance(items, list):
            tags.extend(_compact(item) for item in items if isinstance(item, str))
    text = _compact(" ".join((content.get("title", ""), content.get("text", ""), post.get("text", ""))))
    searchable = text + "".join(tags)
    if not searchable:
        return 0.0
    scores = []
    for value in interests:
        interest = _compact(value)
        if not interest:
            continue
        if interest in searchable or any(len(tag) >= 2 and tag in interest for tag in tags):
            scores.append(1.0)
            continue
        grams = _bigrams(interest)
        scores.append(min(0.6, 0.6 * len(grams & _bigrams(searchable)) / len(grams)) if grams else 0.0)
    return max(scores, default=0.0)


def _elapsed(post, step_minutes):
    return float(post.get("elapsed_minutes", post["step"] * step_minutes))


def _ranking_score(components):
    return math.fsum(_WEIGHTS[name] * components[name] for name in _WEIGHTS)


def recommend_step_v1(*, posts, users, profiles, relations, content, shown_posts,
                      observations, feedback=None, elapsed_minutes, step_minutes,
                      half_life_minutes, parameters, rng, active_user_ids=None):
    """Return ordered simulated feed displays for one time step.

    ``users`` and ``profiles`` map user IDs to records. ``shown_posts`` maps
    each user ID to post IDs already displayed in earlier steps. ``relations``
    contains the normalized source->target relations. The caller owns display
    logging, updating ``shown_posts``, and sampling the open/observation.

    The topic half-life acts on opening probability from the *original topic*
    clock, so reposts do not reset it. Post recency in ranking is a separate,
    uncalibrated one-day preference for newer notes.
    """
    feed_size = parameters["feed_size"]
    max_impressions = parameters["max_impressions_per_step"]
    daily_sessions = parameters["daily_sessions_at_full_activity"]
    exploration_rate = parameters["exploration_rate"]
    open_probability = parameters["open_probability"]

    # Never infer a simulated display or interaction from a future note.
    eligible = [post for post in posts if _elapsed(post, step_minutes) < elapsed_minutes]
    if not eligible or feed_size <= 0 or max_impressions <= 0:
        return []
    posts_by_id = {post["post_id"]: post for post in posts}
    relation_strength = {(row["source_user_id"], row["target_user_id"]): row["activation_probability"]
                         for row in relations}
    prior_opens = {}
    received_by_user = {}
    for row in observations:
        received_by_user.setdefault(row["target_user_id"], set()).add(row["post_id"])
        if row.get("elapsed_minutes", -math.inf) >= elapsed_minutes:
            continue
        post_id = row["post_id"]
        prior_opens[post_id] = prior_opens.get(post_id, 0) + 1
    prior_responses = {}
    for post in eligible:
        parent_id = post.get("parent_post_id")
        if parent_id:
            prior_responses[parent_id] = prior_responses.get(parent_id, 0) + 1

    active_users = []
    if active_user_ids is not None:
        # The unified scheduler already sampled online users; do not gate twice.
        active_users = sorted(set(active_user_ids) & users.keys())
    else:
        for uid in sorted(users):
            activity = profiles[uid]["activity_level"]
            session_probability = 1.0 - math.exp(-daily_sessions * activity * step_minutes / 1440.0)
            if rng.random() < session_probability:
                active_users.append(uid)
    # A seeded random ordering prevents a global display cap from always
    # favoring low-sorted user IDs. The tie break keeps stub RNGs deterministic.
    active_users.sort(key=lambda uid: (rng.random(), uid))

    feed_by_user = {}
    for uid in active_users:
        already_shown = set(shown_posts.get(uid, ()))
        author_counts = {}
        for post_id in already_shown:
            shown_post = posts_by_id.get(post_id)
            if shown_post:
                author = shown_post["author_id"]
                author_counts[author] = author_counts.get(author, 0) + 1
        candidates = []
        for post in eligible:
            post_id = post["post_id"]
            source_uid = post["author_id"]
            if source_uid == uid or post_id in already_shown or post_id in received_by_user.get(uid, ()):
                continue
            age = max(0.0, elapsed_minutes - _elapsed(post, step_minutes))
            # One day is an explicit ranking heuristic; the user-controlled
            # topic half-life is applied separately below to opening.
            recency = 2.0 ** (-age / 1440.0)
            strength = relation_strength.get((source_uid, uid), 0.0)
            interactions = 2 * prior_responses.get(post_id, 0) + prior_opens.get(post_id, 0)
            engagement = 1.0 - math.exp(-interactions / 10.0)
            components = {
                "interest_match": _interest_match(profiles[uid]["interests"], content, post),
                "relation_strength": strength,
                "recency": recency,
                "prior_engagement": engagement,
                "author_diversity": 1.0 / (1.0 + author_counts.get(source_uid, 0)),
            }
            candidates.append({"post_id": post_id, "source_user_id": source_uid,
                               "channel": "recommendation",
                               "is_existing_relation": (source_uid, uid) in relation_strength,
                               "score_components": components})
        selected = []
        selected_authors = set()
        for _ in range(min(feed_size, len(candidates))):
            ranked = []
            for candidate in candidates:
                components = dict(candidate["score_components"])
                if candidate["source_user_id"] in selected_authors:
                    components["author_diversity"] *= 0.5
                ranked.append((candidate, components, _ranking_score(components)))
            ranked.sort(key=lambda row: (-row[2], row[0]["post_id"]))
            exploring = rng.random() < exploration_rate and len(ranked) > 1
            if exploring:
                # Exploration samples below the best candidate, preserving a
                # chance for less popular or less familiar notes to be shown.
                tail = ranked[1:]
                index = min(int(rng.random() * len(tail)), len(tail) - 1)
                picked, components, score = tail[index]
            else:
                picked, components, score = ranked[0]
            candidates.remove(picked)
            selected_authors.add(picked["source_user_id"])
            selected.append({"target_user_id": uid, "post_id": picked["post_id"],
                             "source_user_id": picked["source_user_id"], "channel": picked["channel"],
                             "is_existing_relation": picked["is_existing_relation"],
                             "ranking_score": score, "score_components": components,
                             "selection_mode": "explore" if exploring else "ranked"})
        feed_by_user[uid] = selected

    freshness = 2.0 ** (-elapsed_minutes / half_life_minutes)
    displays = []
    for slot in range(feed_size):
        for uid in active_users:
            feed = feed_by_user[uid]
            if slot >= len(feed):
                continue
            row = dict(feed[slot])
            row["base_contact_probability"] = open_probability
            row["contact_probability"] = open_probability * freshness
            displays.append(row)
            if len(displays) >= max_impressions:
                return displays
    return displays


def recommend_step(*, posts, users, profiles, relations, content, shown_posts,
                   observations, feedback=None, elapsed_minutes, step_minutes,
                   half_life_minutes, parameters, rng, active_user_ids=None):
    """Dispatch new platform tasks to v2 while preserving v1 history/tests."""
    if parameters.get("mode") == "xiaohongshu_public_v2":
        from xhs_recommendation_v2 import recommend_step_v2
        return recommend_step_v2(
            posts=posts, users=users, profiles=profiles, relations=relations,
            content=content, shown_posts=shown_posts, observations=observations,
            feedback=feedback,
            elapsed_minutes=elapsed_minutes, step_minutes=step_minutes,
            half_life_minutes=half_life_minutes, parameters=parameters,
            rng=rng, active_user_ids=active_user_ids,
        )
    return recommend_step_v1(
        posts=posts, users=users, profiles=profiles, relations=relations,
        content=content, shown_posts=shown_posts, observations=observations,
        feedback=feedback,
        elapsed_minutes=elapsed_minutes, step_minutes=step_minutes,
        half_life_minutes=half_life_minutes, parameters=parameters,
        rng=rng, active_user_ids=active_user_ids,
    )
