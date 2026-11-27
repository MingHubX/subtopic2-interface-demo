"""Synthetic private-feedback invariants; no external model calls."""

import copy
import unittest

from xhs_feedback import VERSION, sample_feedback


class SequenceRandom:
    def __init__(self, values):
        self.values = iter(values)

    def random(self):
        return next(self.values)


def impression():
    return {
        "impression_id": "i0000001", "post_id": "p000001", "source_user_id": "u1",
        "target_user_id": "u2", "step": 1, "elapsed_minutes": 30,
        "ranking_score": 0.8, "score_components": {"interest_match": 0.9},
    }


CONTENT = {"modality": "image_text", "metadata": {"recommendation_topics": ["云南旅行"]}}
POST = {"post_id": "p000001", "author_id": "u1"}
PROFILES = {"u1": {"interests": ["婚礼摄影"]}}


class XiaohongshuFeedbackTests(unittest.TestCase):
    def test_skip_has_no_private_engagement(self):
        inputs = copy.deepcopy((impression(), POST, CONTENT, PROFILES))
        row = sample_feedback(impression=inputs[0], post=inputs[1], content=inputs[2],
                              profiles=inputs[3], opened=False, rng=SequenceRandom([]))
        self.assertEqual(row["primary_feedback"], "skip")
        self.assertEqual(row["watch_seconds"], 0)
        self.assertFalse(row["liked"])
        self.assertFalse(row["collected"])
        self.assertFalse(row["calibrated"])
        self.assertEqual(row["model_version"], VERSION)
        self.assertEqual(inputs, (impression(), POST, CONTENT, PROFILES))

    def test_open_can_produce_positive_feedback_with_auditable_probabilities(self):
        row = sample_feedback(impression=impression(), post=POST, content=CONTENT,
                              profiles=PROFILES, opened=True,
                              rng=SequenceRandom([1.0, 1.0, 0.0, 0.0]))
        self.assertTrue(row["completed_view"])
        self.assertTrue(row["liked"])
        self.assertTrue(row["collected"])
        self.assertFalse(row["not_interested"])
        self.assertEqual(row["primary_feedback"], "collect")
        self.assertEqual(row["topic_labels"], ["云南旅行", "婚礼摄影"])
        self.assertEqual(set(row["sampled_probabilities"]), {"not_interested", "like", "collect"})

    def test_negative_feedback_excludes_like_and_collection(self):
        row = sample_feedback(impression=impression(), post=POST, content=CONTENT,
                              profiles=PROFILES, opened=True,
                              rng=SequenceRandom([0.5, 0.0]))
        self.assertTrue(row["not_interested"])
        self.assertFalse(row["liked"])
        self.assertFalse(row["collected"])
        self.assertEqual(row["primary_feedback"], "not_interested")


if __name__ == "__main__":
    unittest.main()
