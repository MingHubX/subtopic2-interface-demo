"""Resolve personal opinion inputs and convert scores between scales."""

import hashlib


PERSONAL_SCALE = "personal_neutral_point_v1"


def neutral_points(users, personal):
    points = dict.fromkeys(users, 0.0)
    if personal:
        for user_id, user in users.items():
            supplied = user.get("profile", {}).get("opinion_neutral_point")
            if supplied is not None:
                points[user_id] = supplied
                continue
            # Keep a synthetic user's scale stable across exposure seeds and input order.
            key = f"{PERSONAL_SCALE}:{user_id}".encode("utf-8")
            digest = hashlib.blake2s(key, digest_size=8).digest()
            fraction = int.from_bytes(digest, "big") / (2**64 - 1)
            points[user_id] = 0.35 * (2 * fraction - 1)
    return points


def profile_opinion_parameters(users, defaults):
    """Return only explicit overrides and the corresponding effective values."""
    overrides = {}
    for user_id, user in users.items():
        parameters = user.get("profile", {}).get("opinion_parameters")
        if parameters:
            overrides[user_id] = dict(parameters)
    return overrides, {uid: {**defaults, **parameters} for uid, parameters in overrides.items()}


def to_personal(reference_stance, neutral_point):
    offset = reference_stance - neutral_point
    span = 1 - neutral_point if offset >= 0 else 1 + neutral_point
    return offset / span


def to_reference(personal_stance, neutral_point):
    span = 1 - neutral_point if personal_stance >= 0 else 1 + neutral_point
    return max(-1.0, min(1.0, neutral_point + personal_stance * span))
