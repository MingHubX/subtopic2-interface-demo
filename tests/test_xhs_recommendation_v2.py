"""Mechanism and audit invariants for the public-evidence Xiaohongshu v2."""

import copy
import random
import unittest

from xhs_recommendation import recommend_step
from xhs_recommendation_v2 import MODE, VERSION


class ZeroRandom:
    def random(self):
        return 0.0


def parameters(**changes):
    return {
        "mode": MODE,
        "feed_size": 2,
        "max_impressions_per_step": 20,
        "daily_sessions_at_full_activity": 24.0,
        "exploration_rate": 0.0,
        "open_probability": 0.5,
        **changes,
    }


def post(post_id, author, text, minute=0, parent=None):
    return {
        "post_id": post_id,
        "author_id": author,
        "step": int(minute // 30),
        "elapsed_minutes": minute,
        "text": text,
        "parent_post_id": parent,
        "action": "seed" if parent is None else "comment",
    }


def recommend(posts, *, users=None, profiles=None, shown_posts=None,
              observations=None, feedback=None, relations=None, rng=None,
              content=None, **changes):
    users = users or {uid: {"user_id": uid} for uid in ("u1", "u2", "u3")}
    profiles = profiles or {
        "u1": {"activity_level": 1.0, "interests": ["云南旅行"]},
        "u2": {"activity_level": 1.0, "interests": ["云南旅行"]},
        "u3": {"activity_level": 1.0, "interests": ["人工智能"]},
    }
    return recommend_step(
        posts=posts,
        users=users,
        profiles=profiles,
        relations=relations or [],
        content=content or {
            "title": "云南婚礼旅行笔记",
            "text": "云南旅行见闻",
            "metadata": {"recommendation_topics": ["云南旅行"], "visual_tags": ["婚礼"]},
        },
        shown_posts=shown_posts or {},
        observations=observations or [],
        feedback=feedback or [],
        elapsed_minutes=60,
        step_minutes=30,
        half_life_minutes=180,
        parameters=parameters(**changes),
        rng=rng or ZeroRandom(),
    )


class XiaohongshuPublicV2Tests(unittest.TestCase):
    def test_audit_fields_describe_recall_ranking_and_opening(self):
        rows = recommend([
            post("p1", "u1", "云南婚礼旅行攻略"),
            post("p2", "u2", "人工智能芯片新闻"),
        ])
        target = next(row for row in rows if row["target_user_id"] == "u3")
        self.assertEqual(target["algorithm_version"], VERSION)
        self.assertTrue(target["recall_sources"])
        self.assertIn("base_ranking_score", target)
        self.assertIn("diversity_penalty", target)
        self.assertIn("position_bias", target)
        self.assertEqual(target["rank_position"], 1)
        self.assertAlmostEqual(
            target["contact_probability"],
            target["base_contact_probability"] * 2 ** (-60 / 180),
        )

    def test_interest_score_changes_open_probability_at_same_position(self):
        rows = recommend([post("p1", "u1", "云南婚礼旅行攻略")], feed_size=1)
        by_user = {row["target_user_id"]: row for row in rows}
        self.assertGreater(
            by_user["u2"]["score_components"]["interest_match"],
            by_user["u3"]["score_components"]["interest_match"],
        )
        self.assertGreater(by_user["u2"]["base_contact_probability"],
                           by_user["u3"]["base_contact_probability"])

    def test_recent_recommendation_open_drives_i2i_recall(self):
        posts = [
            post("p1", "u1", "人工智能芯片体验"),
            post("p2", "u1", "人工智能芯片测评"),
            post("p3", "u2", "鲜花婚礼布置"),
        ]
        observations = [{
            "post_id": "p1", "target_user_id": "u3", "delivery_channel": "recommendation",
            "elapsed_minutes": 30,
        }]
        rows = recommend(posts, shown_posts={"u3": {"p1"}}, observations=observations)
        target_rows = {row["post_id"]: row for row in rows if row["target_user_id"] == "u3"}
        self.assertGreater(
            target_rows["p2"]["score_components"]["recent_behavior_match"],
            target_rows["p3"]["score_components"]["recent_behavior_match"],
        )
        self.assertIn("recent_open_i2i", target_rows["p2"]["recall_sources"])

    def test_sequence_reranking_penalizes_repeated_author(self):
        posts = [
            post("old", "u1", "云南旅行旧帖"),
            post("same", "u1", "云南旅行相似新帖"),
            post("other", "u2", "云南旅行不同作者"),
        ]
        rows = recommend(posts, shown_posts={"u3": {"old"}})
        target_rows = {row["post_id"]: row for row in rows if row["target_user_id"] == "u3"}
        self.assertGreater(target_rows["same"]["diversity_penalty"],
                           target_rows["other"]["diversity_penalty"])

    def test_negative_feedback_reduces_matching_candidate_score(self):
        users = {uid: {"user_id": uid} for uid in ("u1", "u2", "u3", "u4")}
        profiles = {
            "u1": {"activity_level": 1.0, "interests": ["人工智能"]},
            "u2": {"activity_level": 1.0, "interests": ["人工智能"]},
            "u3": {"activity_level": 1.0, "interests": ["中立主题"]},
            "u4": {"activity_level": 1.0, "interests": ["鲜花布置"]},
        }
        posts = [post("seen-ai", "u1", "人工智能芯片"),
                 post("new-ai", "u2", "人工智能模型"),
                 post("flowers", "u4", "鲜花布置教程")]
        feedback = [{"post_id": "seen-ai", "target_user_id": "u3", "elapsed_minutes": 30,
                     "liked": False, "collected": False, "completed_view": False,
                     "not_interested": True}]
        rows = recommend(posts, users=users, profiles=profiles,
                         shown_posts={"u3": {"seen-ai"}}, feedback=feedback,
                         content={"title": "", "text": "", "metadata": {}}, feed_size=2)
        target = {row["post_id"]: row for row in rows if row["target_user_id"] == "u3"}
        self.assertGreater(target["new-ai"]["score_components"]["feedback_negative_match"],
                           target["flowers"]["score_components"]["feedback_negative_match"])
        self.assertLess(target["new-ai"]["feedback_adjustment"],
                        target["flowers"]["feedback_adjustment"])

    def test_seed_reproducibility_and_input_immutability(self):
        posts = [post("p1", "u1", "云南旅行"), post("p2", "u2", "婚礼布置")]
        shown = {"u3": {"older"}}
        before = copy.deepcopy((posts, shown))
        first = recommend(posts, shown_posts=shown, rng=random.Random(73), exploration_rate=0.4)
        second = recommend(posts, shown_posts=shown, rng=random.Random(73), exploration_rate=0.4)
        self.assertEqual(first, second)
        self.assertEqual((posts, shown), before)


if __name__ == "__main__":
    unittest.main()
