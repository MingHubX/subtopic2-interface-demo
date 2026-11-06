"""Offline evidence checks for sharing plus an optional recommendation feed.

These cases use small synthetic inputs and deterministic policies. They never
construct an external API policy, contact a service, or mutate saved user jobs.
"""

import copy
from collections import Counter
from contextlib import nullcontext
import unittest
from unittest.mock import patch

from agent_model import run_agent_simulation
from contracts import validate_dataset, validate_simulation
from test_agent_model import EagerPolicy, ZeroRandom, fixture, request
from xhs_recommendation import recommend_step


def case(*, count=4, edges=((1, 2), (2, 3), (3, 4)), steps=4,
         recommendation=True, seed=7, **feed_changes):
    data = fixture(values=tuple([0.8] * count), edges=list(edges))
    body = request(data, steps=steps, cooldown_steps=1, max_posts_per_agent=2)
    body["random_seed"] = seed
    body["time_parameters"] = {"step_minutes": 30, "half_life_minutes": 180,
                               "duration_minutes": steps * 30}
    if recommendation:
        body["recommendation_parameters"] = {
            "mode": "xiaohongshu_like_v1", "feed_size": 2,
            "max_impressions_per_step": 20,
            "daily_sessions_at_full_activity": 24,
            "exploration_rate": 0.15, "open_probability": 1,
            **feed_changes,
        }
    return data, body


def run(data, body, *, zero_random=False, policy=None):
    data = validate_dataset(copy.deepcopy(data))
    body = validate_simulation(copy.deepcopy(body), data)
    mocked = patch("agent_model.random.Random", return_value=ZeroRandom())
    with mocked if zero_random else nullcontext():
        return run_agent_simulation(data, body, policy=policy or EagerPolicy())


def original_delivery(result):
    """Compare original behavior without comparing new annotation-only fields."""
    propagation = result["propagation"]
    contact_keys = ("post_id", "source_user_id", "target_user_id", "step",
                    "elapsed_minutes", "base_contact_probability", "contact_probability")
    return {
        "posts": propagation["posts"],
        "contacts": [{key: row[key] for key in contact_keys}
                     for row in propagation["observations"]],
        "decisions": result["agents"]["decisions"],
        "opinions": result["opinions"],
    }


class DeliveryChannelTests(unittest.TestCase):
    def assert_evidence_matches(self, result):
        propagation = result["propagation"]
        observations = {row["observation_id"]: row for row in propagation["observations"]}
        impressions = {row["impression_id"]: row for row in propagation["impressions"]}
        posts = {row["post_id"]: row for row in propagation["posts"]}
        edges = {row["target_post_id"]: row for row in propagation["edges"]}
        pairs = [(row["post_id"], row["target_user_id"]) for row in observations.values()]
        self.assertEqual(len(pairs), len(set(pairs)), "one post/user must not be contacted twice")
        for row in observations.values():
            self.assertIn(row["delivery_channel"], ("share", "recommendation"))
            if row["delivery_channel"] == "recommendation":
                impression = impressions[row["impression_id"]]
                self.assertTrue(impression["opened"])
                self.assertEqual(impression["channel"], "recommendation")
                for key in ("post_id", "source_user_id", "target_user_id", "step"):
                    self.assertEqual(row[key], impression[key])
            else:
                self.assertIsNone(row.get("impression_id"))
        for post in posts.values():
            if post["action"] == "seed":
                continue
            source = observations[post["source_observation_id"]]
            edge = edges[post["post_id"]]
            self.assertEqual(source["target_user_id"], post["author_id"])
            self.assertEqual(source["post_id"], post["parent_post_id"])
            self.assertLess(posts[source["post_id"]]["step"], post["step"])
            self.assertLessEqual(source["step"], post["step"])
            self.assertEqual(edge["observation_id"], source["observation_id"])
            self.assertEqual(edge["delivery_channel"], source["delivery_channel"])
            self.assertEqual(edge.get("impression_id"), source.get("impression_id"))
        for edge in result["graph"]["edges"]:
            first = min((p for p in posts.values() if p["author_id"] == edge["target"]),
                        key=lambda row: row["step"])
            source = observations[first["source_observation_id"]]
            self.assertEqual(edge["delivery_channel"], source["delivery_channel"])
            self.assertEqual(edge.get("impression_id"), source.get("impression_id"))

    def test_zero_open_feed_preserves_original_share_randomness_and_probabilities(self):
        # Failed feed displays still consume random draws. They must not shift the
        # original sharing/policy stream or alter its resulting paths.
        displayed = 0
        for seed in (1, 7, 17):
            with self.subTest(seed=seed):
                data, body = case(seed=seed, open_probability=0)
                for relation in data["relations"]:
                    relation["activation_probability"] = 0.7
                original = copy.deepcopy(body)
                del original["recommendation_parameters"]
                baseline = run(data, original)
                extra = run(data, body)
                self.assertEqual(original_delivery(extra), original_delivery(baseline))
                self.assertEqual(extra["summary"]["simulated_opens"], 0)
                self.assertEqual(extra["summary"]["share_contacts"],
                                 baseline["summary"]["simulated_contacts"])
                displayed += len(extra["propagation"]["impressions"])
                self.assertTrue(all(row["delivery_channel"] == "share"
                                    for row in extra["propagation"]["observations"]))
        self.assertGreater(displayed, 0, "the zero-open case must really exercise feed draws")

    def test_no_feed_sessions_or_no_active_users_does_not_disable_sharing(self):
        for no_activity in (False, True):
            with self.subTest(no_activity=no_activity):
                data, body = case(daily_sessions_at_full_activity=24 if no_activity else 0)
                if no_activity:
                    for user in data["users"]:
                        user["profile"]["activity_level"] = 0
                original = copy.deepcopy(body)
                del original["recommendation_parameters"]
                baseline = run(data, original, zero_random=True)
                extra = run(data, body, zero_random=True)
                self.assertGreater(extra["summary"]["share_contacts"], 0)
                self.assertEqual(extra["propagation"]["impressions"], [])
                self.assertEqual(original_delivery(extra), original_delivery(baseline))

    def test_recommendation_appends_a_nonrelation_receiver_to_the_share_route(self):
        data, body = case(count=3, edges=((1, 2),), steps=1)
        result = run(data, body, zero_random=True)
        contacts = result["propagation"]["observations"]
        self.assertEqual({(row["target_user_id"], row["delivery_channel"]) for row in contacts},
                         {("u2", "share"), ("u3", "recommendation")})
        self.assertEqual(result["metadata"]["delivery_mode"], "share_plus_recommendation")
        self.assertEqual(result["summary"]["simulated_contacts"], 2)
        self.assertEqual(result["summary"]["share_contacts"], 1)
        self.assertEqual(result["summary"]["simulated_opens"], 1)
        self.assertEqual(result["summary"]["total_activated_users"], 3)
        self.assert_evidence_matches(result)
        share_edge = next(row for row in result["graph"]["edges"] if row["delivery_channel"] == "share")
        self.assertAlmostEqual(share_edge["probability"], share_edge["contact_probability"])
        feed_edge = next(row for row in result["graph"]["edges"] if row["delivery_channel"] == "recommendation")
        self.assertIsNone(feed_edge["probability"])
        self.assertEqual(feed_edge["probability_kind"], "conditional_on_display_not_marginal")

    def test_a_feed_open_on_an_existing_relation_is_still_recommendation(self):
        data, body = case(count=2, edges=((1, 2),), steps=1)
        data["relations"][0]["activation_probability"] = 0
        result = run(data, body, zero_random=True)
        impression, = result["propagation"]["impressions"]
        contact, = result["propagation"]["observations"]
        self.assertTrue(impression["is_existing_relation"])
        self.assertEqual(impression["channel"], "recommendation")
        self.assertEqual(contact["delivery_channel"], "recommendation")
        self.assertEqual(result["summary"]["share_contacts"], 0)
        self.assertEqual(result["summary"]["recommendation_opens"], 1)
        self.assertEqual(result["summary"]["nonrelation_recommendation_opens"], 0)
        self.assert_evidence_matches(result)

    def test_successfully_shared_post_is_not_recommended_again_in_later_rounds(self):
        data, body = case(count=3, edges=((1, 2),), steps=4)
        result = run(data, body, zero_random=True, policy=EagerPolicy(publish=False))
        seed = result["propagation"]["posts"][0]["post_id"]
        self.assertFalse(any(row["post_id"] == seed and row["target_user_id"] == "u2"
                             for row in result["propagation"]["impressions"]))
        shared_receiver = next(row for row in result["agents"]["items"] if row["user_id"] == "u2")
        self.assertIn(seed, shared_receiver["seen_posts"])
        self.assertNotIn(seed, shared_receiver["shown_posts"])
        self.assert_evidence_matches(result)

    def test_a_user_can_receive_distinct_posts_from_both_sources_with_exact_evidence(self):
        data, body = case(count=4, edges=((1, 3),), steps=1)
        body["publisher_ids"] = ["u1", "u2"]
        policy = EagerPolicy()
        result = run(data, body, zero_random=True, policy=policy)
        contacts = result["propagation"]["observations"]
        target = [row for row in contacts if row["target_user_id"] == "u3"]
        self.assertEqual({row["delivery_channel"] for row in target}, {"share", "recommendation"})
        self.assertEqual(len({row["post_id"] for row in target}), 2)
        observations = {row["observation_id"]: row for row in contacts}
        for context in policy.contexts:
            for memory in context["memories"]:
                self.assertEqual(observations[memory["observation_id"]]["target_user_id"], context["user_id"])
        self.assert_evidence_matches(result)
        count = Counter(row["delivery_channel"] for row in contacts)
        summary = result["summary"]
        self.assertEqual(summary["simulated_contacts"], len(contacts))
        self.assertEqual(summary["share_contacts"], count["share"])
        self.assertEqual(summary["simulated_opens"], count["recommendation"])
        self.assertEqual(summary["simulated_opens"], sum(row["opened"] for row in result["propagation"]["impressions"]))
        self.assertEqual(summary["both_sources_users"], 1)
        self.assertEqual(sum(row["new_share_contacts"] for row in result["timeseries"]["items"]), count["share"])
        self.assertEqual(sum(row["new_opens"] for row in result["timeseries"]["items"]), count["recommendation"])

    def test_off_and_omitted_recommendation_preserve_the_legacy_output_shape(self):
        data, omitted = case(recommendation=False)
        explicit = copy.deepcopy(omitted)
        explicit["recommendation_parameters"] = {"mode": "off"}
        baseline = run(data, omitted, zero_random=True)
        result = run(data, explicit, zero_random=True)
        self.assertEqual(result, baseline)
        self.assertNotIn("impressions", result["propagation"])
        self.assertNotIn("delivery_mode", result["metadata"])
        for rows in (result["propagation"]["observations"], result["propagation"]["edges"], result["graph"]["edges"]):
            for row in rows:
                self.assertNotIn("delivery_channel", row)
                self.assertNotIn("impression_id", row)

    def test_an_empty_round_does_not_mark_extinction_before_old_posts_are_recommended(self):
        data, body = case(count=2, edges=(), steps=3)
        def delayed_feed(**kwargs):
            return [] if kwargs["elapsed_minutes"] <= 30 else recommend_step(**kwargs)
        with patch("xhs_recommendation.recommend_step", side_effect=delayed_feed):
            result = run(data, body, zero_random=True)
        items = result["timeseries"]["items"]
        self.assertEqual(items[1]["new_posts"], 0)
        self.assertEqual(items[1]["new_impressions"], 0)
        self.assertGreater(items[2]["new_posts"], 0)
        self.assertTrue(any(row["step"] == 2 and row["post_id"] == "p000001"
                            for row in result["propagation"]["observations"]))
        self.assertNotEqual(result["summary"]["extinct_step"], 1)
        self.assertEqual(result["summary"]["steps_completed"], 3)
        self.assertEqual(result["summary"]["finished_reason"], "horizon_reached")
        self.assert_evidence_matches(result)

    def test_no_future_delivery_can_be_extinct_but_the_requested_duration_still_finishes(self):
        for no_activity in (False, True):
            with self.subTest(no_activity=no_activity):
                data, body = case(count=2, edges=(), steps=3,
                                  daily_sessions_at_full_activity=24 if no_activity else 0)
                if no_activity:
                    for user in data["users"]:
                        user["profile"]["activity_level"] = 0
                result = run(data, body, zero_random=True)
                self.assertEqual(result["summary"]["extinct_step"], 1)
                self.assertEqual(result["summary"]["steps_completed"], 3)
                self.assertEqual(result["summary"]["finished_reason"], "horizon_reached")
                self.assertEqual(result["propagation"]["observations"], [])


if __name__ == "__main__":
    unittest.main()
