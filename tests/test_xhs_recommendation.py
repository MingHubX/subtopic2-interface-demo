"""Behavior and audit invariants for the first Xiaohongshu-inspired feed."""

import copy
import random
import unittest

from xhs_recommendation import recommend_step


class ZeroRandom:
    def random(self):
        return 0.0


def parameters(**changes):
    return {"feed_size": 2, "max_impressions_per_step": 20,
            "daily_sessions_at_full_activity": 2.0, "exploration_rate": 0.0,
            "open_probability": 0.8, **changes}


def user_data(ids=("u1", "u2", "u3")):
    users = {uid: {"user_id": uid} for uid in ids}
    profiles = {uid: {"activity_level": 1.0, "interests": ["云南旅游"]} for uid in ids}
    return users, profiles


def post(post_id="p1", author="u1", minute=0, text="云南旅游攻略", parent=None):
    return {"post_id": post_id, "author_id": author, "step": int(minute // 30),
            "elapsed_minutes": minute, "text": text, "parent_post_id": parent}


def recommend(posts, *, users=None, profiles=None, relations=(), shown_posts=None,
              observations=(), minute=60, half_life=60, rng=None, **param_changes):
    default_users, default_profiles = user_data()
    return recommend_step(posts=posts, users=users or default_users,
                          profiles=profiles or default_profiles,
                          relations=relations, content={"title": "旅行笔记", "text": "图文经验", "metadata": {}},
                          shown_posts=shown_posts or {}, observations=observations,
                          elapsed_minutes=minute, step_minutes=30,
                          half_life_minutes=half_life,
                          parameters=parameters(**param_changes), rng=rng or ZeroRandom())


class XiaohongshuRecommendationTests(unittest.TestCase):
    def test_recommendation_reaches_user_without_relation_but_not_author(self):
        rows = recommend([post()], feed_size=1)
        self.assertEqual({row["target_user_id"] for row in rows}, {"u2", "u3"})
        self.assertTrue(all(row["channel"] == "recommendation" for row in rows))
        self.assertTrue(all(0 <= row["ranking_score"] <= 1 for row in rows))
        self.assertTrue(all(row["post_id"] == "p1" for row in rows))

    def test_existing_relation_feed_is_still_recommendation_and_shown_post_is_not_repeated(self):
        rows = recommend([post()], relations=[{"source_user_id": "u1", "target_user_id": "u2",
                                               "activation_probability": 0.9}], feed_size=1)
        by_target = {row["target_user_id"]: row for row in rows}
        self.assertEqual(by_target["u2"]["channel"], "recommendation")
        self.assertTrue(by_target["u2"]["is_existing_relation"])
        self.assertEqual(by_target["u3"]["channel"], "recommendation")
        self.assertFalse(by_target["u3"]["is_existing_relation"])
        self.assertEqual(recommend([post()], shown_posts={"u2": {"p1"}, "u3": {"p1"}}), [])

    def test_topic_half_life_changes_open_probability_not_post_age(self):
        first = recommend([post()], minute=60, half_life=60, feed_size=1)
        second = recommend([post()], minute=120, half_life=60, feed_size=1)
        for row in first:
            self.assertEqual(row["base_contact_probability"], 0.8)
            self.assertAlmostEqual(row["contact_probability"], 0.4)
        for row in second:
            self.assertAlmostEqual(row["contact_probability"], 0.2)

    def test_interest_matching_precedes_an_unrelated_note(self):
        rows = recommend([post("p1", "u1", text="云南旅游图文攻略"),
                          post("p2", "u2", text="科技游戏新品")], feed_size=1)
        target = next(row for row in rows if row["target_user_id"] == "u3")
        self.assertEqual(target["post_id"], "p1")
        self.assertGreater(target["score_components"]["interest_match"], 0)

    def test_global_cap_and_future_post_filter(self):
        users, profiles = user_data(("u1", "u2", "u3", "u4"))
        rows = recommend([post("p1", "u1"), post("p2", "u2"),
                          post("p3", "u3", minute=90)], users=users, profiles=profiles,
                         max_impressions_per_step=2)
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(row["post_id"] != "p3" for row in rows))
        self.assertEqual(len({(row["target_user_id"], row["post_id"]) for row in rows}), 2)

    def test_seeded_output_and_inputs_are_reproducible(self):
        posts = [post("p1", "u1"), post("p2", "u2")]
        users, profiles = user_data()
        shown = {"u3": {"older"}}
        before = copy.deepcopy((posts, users, profiles, shown))
        kwargs = dict(posts=posts, users=users, profiles=profiles, relations=[],
                      content={"title": "旅行", "text": "图文", "metadata": {"visual_tags": ["云南旅游"]}},
                      shown_posts=shown, observations=[], elapsed_minutes=60,
                      step_minutes=30, half_life_minutes=60,
                      parameters=parameters(exploration_rate=0.4))
        first = recommend_step(**kwargs, rng=random.Random(73))
        self.assertEqual(first, recommend_step(**kwargs, rng=random.Random(73)))
        self.assertEqual((posts, users, profiles, shown), before)


if __name__ == "__main__":
    unittest.main()
