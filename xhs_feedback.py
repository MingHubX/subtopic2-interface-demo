"""Synthetic private feedback for the Xiaohongshu public-mechanism demo.

The platform's production behavior model and probabilities are not public.
This module therefore keeps a small, deterministic and auditable rule model
separate from the BDI public-expression decision.  Every returned probability
is an uncalibrated simulation parameter and must be replaced or calibrated
when authorized task-one interaction logs become available.
"""

import math


VERSION = "xiaohongshu-synthetic-feedback-1.0"


def _clip(value, low=0.0, high=1.0):
    return max(low, min(high, float(value)))


def _content_duration(content):
    metadata = content.get("metadata") if isinstance(content.get("metadata"), dict) else {}
    supplied = metadata.get("duration_seconds")
    if isinstance(supplied, (int, float)) and not isinstance(supplied, bool) and math.isfinite(supplied):
        return max(3.0, min(600.0, float(supplied)))
    return 45.0 if content.get("modality") == "short_video" else 30.0


def topic_labels(content, post, profiles):
    """Return readable labels used to audit learned positive/negative interests."""
    metadata = content.get("metadata") if isinstance(content.get("metadata"), dict) else {}
    values = []
    for key in ("recommendation_topics", "visual_tags", "categories", "hashtags"):
        items = metadata.get(key, [])
        if isinstance(items, list):
            values.extend(item.strip() for item in items if isinstance(item, str) and item.strip())
    author = profiles.get(post.get("author_id"), {})
    interests = author.get("interests", []) if isinstance(author, dict) else []
    if isinstance(interests, list):
        values.extend(item.strip() for item in interests if isinstance(item, str) and item.strip())
    return list(dict.fromkeys(values))[:12]


def sample_feedback(*, impression, post, content, profiles, opened, rng):
    """Sample one auditable private-feedback event for a simulated display."""
    event = {
        "feedback_event_id": "f-" + impression["impression_id"],
        "impression_id": impression["impression_id"],
        "post_id": impression["post_id"],
        "source_user_id": impression["source_user_id"],
        "target_user_id": impression["target_user_id"],
        "step": impression["step"],
        "elapsed_minutes": impression["elapsed_minutes"],
        "opened": bool(opened),
        "watch_seconds": 0.0,
        "completion_rate": 0.0,
        "completed_view": False,
        "liked": False,
        "collected": False,
        "not_interested": False,
        "public_action": None,
        "public_post_id": None,
        "topic_labels": topic_labels(content, post, profiles),
        "feedback_source": "synthetic_rules",
        "calibrated": False,
        "model_version": VERSION,
    }
    if not opened:
        event.update(primary_feedback="skip", sampled_probabilities={})
        return event

    components = impression.get("score_components", {})
    interest_match = _clip(components.get("interest_match", 0.0))
    ranking_score = _clip(impression.get("ranking_score", 0.0))
    affinity = _clip(0.55 * interest_match + 0.45 * ranking_score)
    duration = _content_duration(content)
    watch_target = duration * (0.18 + 0.74 * affinity)
    watch_seconds = max(1.0, min(duration, watch_target * (0.65 + 0.70 * rng.random())))
    completion_rate = _clip(watch_seconds / duration)
    not_interested_probability = _clip(0.02 + 0.25 * (1.0 - affinity) + 0.15 * (1.0 - completion_rate))
    like_probability = _clip(0.03 + 0.25 * affinity + 0.18 * completion_rate)
    collect_probability = _clip(0.01 + 0.14 * affinity + 0.16 * completion_rate)
    not_interested = rng.random() < not_interested_probability
    liked = False if not_interested else rng.random() < like_probability
    collected = False if not_interested else rng.random() < collect_probability
    completed = completion_rate >= 0.80
    primary = ("not_interested" if not_interested else "collect" if collected else
               "like" if liked else "completed_view" if completed else "watched")
    event.update(
        watch_seconds=round(watch_seconds, 2),
        completion_rate=round(completion_rate, 6),
        completed_view=completed,
        liked=liked,
        collected=collected,
        not_interested=not_interested,
        primary_feedback=primary,
        sampled_probabilities={
            "not_interested": not_interested_probability,
            "like": like_probability,
            "collect": collect_probability,
        },
        affinity_score=affinity,
        assumed_content_duration_seconds=duration,
    )
    return event
