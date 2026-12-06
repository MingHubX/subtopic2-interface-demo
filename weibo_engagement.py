"""Uncalibrated interaction draws from successful Weibo contacts."""

from weibo_recommendation import content_topics, topic_match


VERSION = "weibo-synthetic-engagement-1.0"
ACTIONS = {"likes": "liked", "collections": "collected", "plays": "played"}


def count_engagement(events):
    return {metric: sum(event[action] for event in events) for metric, action in ACTIONS.items()}


def sample_engagement(content, posts, observations, profiles, rng):
    """Return one auditable draw per user and post after a successful contact."""
    video_posts = set()
    if content["modality"] == "short_video":
        for post in posts:
            if post["action"] == "seed" or (
                post["action"] in ("endorse", "criticize") and post["parent_post_id"] in video_posts
            ):
                video_posts.add(post["post_id"])

    events = []
    seen = set()
    topics = content_topics(content)
    for observation in observations:
        post_id = observation["post_id"]
        target = observation["target_user_id"]
        pair = (post_id, target)
        if pair in seen:
            continue
        seen.add(pair)
        profile = profiles[target]
        interest = topic_match(profile, topics)
        activity = profile["activity_level"]
        video_eligible = post_id in video_posts
        probabilities = {
            "liked": 0.06 + 0.20 * interest + 0.10 * activity,
            "collected": 0.02 + 0.12 * interest + 0.06 * activity,
            "played": 0.25 + 0.40 * interest + 0.20 * activity if video_eligible else 0.0,
        }
        events.append({
            **{key: observation[key] for key in ("observation_id", "post_id", "target_user_id",
                                                "delivery_channel", "step", "elapsed_minutes")},
            "video_eligible": video_eligible,
            **{action: rng.random() < probability for action, probability in probabilities.items()},
            "sampled_probabilities": probabilities,
        })
    return events
