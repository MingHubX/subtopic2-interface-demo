"""Behavioral and evidence invariants for the local agent simulation."""

import copy
import json
import random
import unittest
from unittest.mock import patch

from agent_model import run_agent_simulation, validate_decision
from agent_policy import RulePolicy
from contracts import AGENT_DEFAULTS, validate_simulation
from opinion_scale import PERSONAL_SCALE


def fixture(values=(0.8, 0.2, -0.2), edges=None):
    return {
        "schema_version": "1.0", "dataset_id": "agent-fixture", "data_version": "v1",
        "provenance": {"kind": "synthetic", "description": "合成规则智能体测试"},
        "platform": {"platform_id": "demo", "name": "演示平台"},
        "event": {"event_id": "topic", "title": "合成云南旅游议题", "fact_anchor": "虚构演示，不增加事实"},
        "contents": [{"content_id": "c1", "modality": "text", "title": "合成内容", "text": "【合成案例】公开的旅游服务讨论。", "stance": 0.8}],
        "cohorts": [{"cohort_id": "g1", "name": "圈层一"}, {"cohort_id": "empty", "name": "空圈层"}],
        "users": [{"user_id": "u" + str(i + 1), "display_name": "用户" + str(i + 1), "cohort_id": "g1",
                   "role": "audience", "opinion": value, "profile": {"activity_level": 1, "interests": ["文旅"]}}
                  for i, value in enumerate(values)],
        "relations": [{"source_user_id": "u" + str(a), "target_user_id": "u" + str(b), "activation_probability": 1}
                      for a, b in (edges if edges is not None else [(i, i + 1) for i in range(1, len(values))])],
    }


def request(data, steps=8, **agent_parameters):
    return {"dataset_id": data["dataset_id"], "content_id": "c1", "publisher_ids": ["u1"],
            "engine": "local_agent_demo", "scenario_name": "本地智能体测试", "steps": steps, "random_seed": 7,
            "opinion_parameters": {"confidence_threshold": 2, "convergence_rate": 0.25,
                                   "endorse_probability": 1, "criticize_probability": 1},
            "time_parameters": {"step_minutes": 1, "half_life_minutes": 43200},
            "agent_parameters": {**AGENT_DEFAULTS, **agent_parameters}}


class ZeroRandom:
    def random(self):
        return 0.0


class ConstantRandom:
    def __init__(self, value):
        self.value = value

    def random(self):
        return self.value


class EagerPolicy:
    """Deterministic test policy that can choose to stop publishing."""
    def __init__(self, action="endorse", publish=True, stop_after=None):
        self.action = action
        self.publish = publish
        self.stop_after = stop_after
        self.contexts = []

    def decide(self, context, rng):
        self.contexts.append(copy.deepcopy(context))
        source = context["memories"][0]
        decision = {"action": "read", "source_post_id": source["post_id"], "observation_id": source["observation_id"],
                    "evidence_memory_ids": [item["memory_id"] for item in context["memories"]],
                    "scheduled_step": None, "reason": "受控测试策略", "_publication_probability": 1.0}
        if not self.publish or (self.stop_after is not None and context["post_count"] >= self.stop_after):
            return decision
        if not context.get("publication_blocked"):
            decision["action"] = self.action
        return decision


def run(data, body=None, policy=None):
    with patch("agent_model.random.Random", return_value=ZeroRandom()):
        return run_agent_simulation(data, body or request(data), policy=policy)


class AgentModelTests(unittest.TestCase):
    def test_profile_parameters_reach_rule_decisions_and_attitude_updates(self):
        data = fixture((0.8, 0.2, 0.2, 0.2), edges=[(1, 2), (1, 3), (1, 4)])
        data["users"][1]["profile"]["opinion_parameters"] = {
            "confidence_threshold": 0.6, "convergence_rate": 0.5,
            "endorse_probability": 0, "criticize_probability": 0,
        }
        data["users"][2]["profile"]["opinion_parameters"] = {"confidence_threshold": 0.5}
        policy = RulePolicy()
        with patch.object(policy, "decide", wraps=policy.decide) as decide:
            result = run(data, request(data, steps=1), policy)

        opinions = {item["user_id"]: item for item in result["opinions"]["items"]}
        self.assertAlmostEqual(opinions["u2"]["final_opinion"], 0.5)
        self.assertEqual(opinions["u3"]["final_opinion"], 0.2)
        self.assertAlmostEqual(opinions["u4"]["final_opinion"], 0.35)
        decisions = {item["user_id"]: item["action"] for item in result["agents"]["decisions"]}
        self.assertEqual(decisions, {"u2": "read", "u3": "endorse", "u4": "endorse"})
        contexts = {call.args[0]["user_id"]: call.args[0]["opinion_parameters"] for call in decide.call_args_list}
        self.assertEqual(contexts["u2"], data["users"][1]["profile"]["opinion_parameters"])
        self.assertEqual(contexts["u3"]["convergence_rate"], 0.25)
        self.assertEqual(opinions["u3"]["opinion_parameter_overrides"], {"confidence_threshold": 0.5})

    def test_every_nonseed_post_has_a_real_earlier_contact_and_parent(self):
        data = fixture(edges=[(1, 2), (2, 3), (3, 1)])
        result = run(data, policy=EagerPolicy())
        posts = {post["post_id"]: post for post in result["propagation"]["posts"]}
        observations = {row["observation_id"]: row for row in result["propagation"]["observations"]}
        self.assertEqual(len(result["propagation"]["edges"]), len(posts) - 1)
        for post in posts.values():
            if post["action"] == "seed":
                self.assertIsNone(post["parent_post_id"])
                self.assertIsNone(post["source_observation_id"])
                continue
            source = posts[post["parent_post_id"]]
            observation = observations[post["source_observation_id"]]
            self.assertLess(source["step"], post["step"])
            self.assertEqual(observation["post_id"], source["post_id"])
            self.assertEqual(observation["target_user_id"], post["author_id"])
            self.assertEqual(observation["source_user_id"], source["author_id"])
            self.assertLessEqual(observation["step"], post["step"])
            self.assertEqual(post["depth"], source["depth"] + 1)
            self.assertEqual(post["root_post_id"], source["root_post_id"])

    def test_repeated_publications_are_posts_not_duplicate_first_participation(self):
        data = fixture(edges=[(1, 2), (2, 3), (3, 1)])
        body = validate_simulation(request(data, steps=18, max_posts_per_agent=1), data)
        self.assertNotIn("max_posts_per_agent", body["agent_parameters"])
        result = run(data, body, EagerPolicy())
        self.assertEqual(result["summary"]["total_activated_users"], 3)
        self.assertEqual(result["summary"]["total_posts"], 19)
        self.assertEqual(result["summary"]["repeated_publications"], 16)
        self.assertEqual(len(result["graph"]["edges"]), 2)
        self.assertEqual(len(result["propagation"]["edges"]), 18)
        self.assertEqual(result["summary"]["endorse_transmissions"], 18)
        self.assertEqual(sorted(item["post_count"] for item in result["agents"]["items"]), [6, 6, 7])

    def test_adjacent_publications_execute_at_contact_even_with_legacy_cooldown(self):
        data = fixture(edges=[(1, 2), (2, 1)])
        original = request(data, steps=2, cooldown_steps=3, reflection_interval=3)
        original["publisher_ids"] = ["u1", "u2"]
        body = validate_simulation(original, data)
        self.assertEqual(body["agent_parameters"], AGENT_DEFAULTS)
        result = run(data, body, EagerPolicy())
        for uid in ("u1", "u2"):
            posts = [row for row in result["propagation"]["posts"] if row["author_id"] == uid]
            self.assertEqual([row["step"] for row in posts], [0, 1, 2])
        self.assertTrue(all(row["scheduled_step"] is None and row["executed"]
                            for row in result["agents"]["decisions"]))

    def test_user_has_at_most_one_post_each_step(self):
        data = fixture(edges=[(1, 2), (2, 3), (3, 1), (1, 3), (2, 1), (3, 2)])
        result = run(data, request(data, steps=15), EagerPolicy())
        for uid in ("u1", "u2", "u3"):
            steps = [post["step"] for post in result["propagation"]["posts"] if post["author_id"] == uid]
            self.assertEqual(len(steps), len(set(steps)))

    def test_memory_and_observed_text_are_private_even_for_multiple_sources(self):
        data = fixture((0.8, 0.8, 0.2, -0.2), edges=[(1, 3), (2, 4)])
        body = request(data)
        body["publisher_ids"] = ["u1", "u2"]
        policy = EagerPolicy(publish=False)
        result = run(data, body, policy)
        observations = {row["observation_id"]: row for row in result["propagation"]["observations"]}
        for context in policy.contexts:
            observed_ids = set()
            for memory in context["memories"]:
                observation = observations[memory["observation_id"]]
                self.assertEqual(observation["target_user_id"], context["user_id"])
                self.assertLessEqual(observation["step"], context["step"])
                observed_ids.add(memory["post_id"])
            self.assertEqual({post["post_id"] for post in context["observed_posts"]}, observed_ids)
            self.assertTrue(all(post["step"] < context["step"] for post in context["observed_posts"]))
        self.assertEqual(len(policy.contexts), 2)
        self.assertNotEqual(policy.contexts[0]["observed_posts"][0]["post_id"], policy.contexts[1]["observed_posts"][0]["post_id"])

    def test_interest_tag_overlap_changes_which_observed_source_is_retrieved(self):
        data = fixture((0.8, 0.8, 0.2), edges=[(1, 3), (2, 3)])
        data["users"][0]["profile"]["interests"] = ["交通"]
        data["users"][1]["profile"]["interests"] = ["文化"]
        body = request(data, retrieval_count=1)
        body["publisher_ids"] = ["u1", "u2"]
        selected = []
        for interest in ("交通", "文化"):
            data["users"][2]["profile"]["interests"] = [interest]
            policy = EagerPolicy(publish=False)
            run(data, body, policy)
            selected.append(policy.contexts[0]["memories"][0]["source_user_id"])
        self.assertEqual(selected, ["u1", "u2"])

    def test_memory_eviction_retains_auditable_reflection_and_decision_evidence(self):
        data = fixture(tuple([0.8] * 8), edges=[(i, 8) for i in range(1, 8)])
        body = request(data, memory_limit=5, retrieval_count=2, reflection_threshold=35)
        body["publisher_ids"] = ["u" + str(i) for i in range(1, 8)]
        result = run(data, body, EagerPolicy(publish=False))
        target = next(row for row in result["agents"]["items"] if row["user_id"] == "u8")
        self.assertEqual(target["memory_count"], 5)
        self.assertEqual(len(target["seen_posts"]), 7)
        self.assertEqual(len(result["propagation"]["observations"]), 7)
        archive = {row["memory_id"]: row for row in result["propagation"]["observations"]}
        self.assertEqual(len(target["reflections"]), 1)
        for reflection in target["reflections"]:
            self.assertGreaterEqual(len(reflection["evidence_memory_ids"]), 2)
            for memory_id in reflection["evidence_memory_ids"]:
                self.assertEqual(archive[memory_id]["target_user_id"], "u8")

    def test_used_reflection_evidence_survives_eviction_in_later_decisions(self):
        edges = [(1, index) for index in range(2, 8)] + [(index, 8) for index in range(2, 8)]
        edges += [(index, index + 1 if index < 7 else 2) for index in range(2, 8)]
        data = fixture((0.8,) + (0.0,) * 7, edges=edges)
        data["users"][-1]["profile"]["activity_level"] = 0
        body = request(data, steps=4, memory_limit=5, retrieval_count=2, reflection_threshold=40)
        body["opinion_parameters"]["convergence_rate"] = 0

        class MixedPolicy(EagerPolicy):
            def decide(self, context, rng):
                if context["user_id"] == "u8":
                    self.contexts.append(copy.deepcopy(context))
                    return RulePolicy().decide(context, ConstantRandom(.99))
                decision = super().decide(context, rng)
                if context["step"] == 2:
                    decision["action"] = "comment"
                return decision
        policy = MixedPolicy()
        result = run(data, body, policy)
        context = next(row for row in policy.contexts if row["user_id"] == "u8" and row["step"] == 3)
        decision = next(row for row in result["agents"]["decisions"] if row["user_id"] == "u8" and row["step"] == 3)
        reflected = set(context["reflections"][-1]["evidence_memory_ids"])
        recalled = {row["memory_id"] for row in context["memories"]}
        self.assertTrue(reflected - recalled)
        self.assertEqual(set(decision["evidence_memory_ids"]), reflected | recalled)
        archive = {row["memory_id"]: row for row in result["propagation"]["observations"]}
        self.assertTrue(all(archive[mid]["target_user_id"] == "u8" and archive[mid]["step"] <= 3 for mid in decision["evidence_memory_ids"]))
        final_agent = next(row for row in result["agents"]["items"] if row["user_id"] == "u8")
        self.assertFalse(reflected & {row["memory_id"] for row in final_agent["memories"]})

    def test_reflection_triggers_only_above_the_paper_threshold(self):
        data = fixture((1.0,) * 17, edges=[(index, 17) for index in range(1, 17)])
        data["contents"][0]["stance"] = 1
        for user in data["users"][:16]:
            user["role"] = "media"
            user["profile"]["activity_level"] = 1
        body = request(data, steps=4)
        body["publisher_ids"] = ["u" + str(index) for index in range(1, 16)]
        result = run(data, body, EagerPolicy(publish=False))
        self.assertEqual(result["summary"]["agent_reflections"], 0)  # Exactly 150.
        body["publisher_ids"].append("u16")
        result = run(data, body, EagerPolicy(publish=False))
        reflections = next(row["reflections"] for row in result["agents"]["items"] if row["user_id"] == "u17")
        self.assertEqual([(row["step"], row["mean_stance"]) for row in reflections], [(1, 1)])

    def test_reflection_counts_each_contact_once_and_resets_after_triggering(self):
        data = fixture((1.0, 1.0), edges=[(1, 2), (2, 1)])
        data["contents"][0]["stance"] = 1
        for user in data["users"]:
            user["role"] = "media"
            user["profile"]["activity_level"] = 1
        body = request(data, steps=6, reflection_threshold=15)
        body["publisher_ids"] = ["u1", "u2"]
        result = run(data, body, EagerPolicy(stop_after=5))
        for agent in result["agents"]["items"]:
            self.assertEqual([row["step"] for row in agent["reflections"]], [2, 4])
            self.assertTrue(all(len(row["evidence_memory_ids"]) == 2 for row in agent["reflections"]))

    def test_maximum_length_user_ids_have_short_unique_reflection_ids(self):
        data = fixture((0.8, 0.8, 0.2, 0.2), edges=[(1, 3), (2, 3), (1, 4), (2, 4)])
        mapping = {user["user_id"]: "u" + str(index + 1).zfill(2) + "x" * 77 for index, user in enumerate(data["users"])}
        for user in data["users"]:
            user["user_id"] = mapping[user["user_id"]]
            self.assertEqual(len(user["user_id"]), 80)
        for edge in data["relations"]:
            edge["source_user_id"] = mapping[edge["source_user_id"]]
            edge["target_user_id"] = mapping[edge["target_user_id"]]
        body = request(data, steps=3, reflection_threshold=10)
        body["publisher_ids"] = [mapping["u1"], mapping["u2"]]
        result = run(data, body, EagerPolicy(publish=False))
        ids = [reflection["reflection_id"] for agent in result["agents"]["items"] for reflection in agent["reflections"]]
        self.assertEqual(len(ids), 2)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(len(value) <= 80 for value in ids))

    def test_deffuant_updates_once_per_round_using_round_start_opinion(self):
        data = fixture((0.8, 0.8, 0.2), edges=[(1, 3), (2, 3)])
        body = request(data, steps=1)
        body["publisher_ids"] = ["u1", "u2"]
        result = run(data, body, EagerPolicy(publish=False))
        target = next(row for row in result["opinions"]["items"] if row["user_id"] == "u3")
        self.assertAlmostEqual(target["final_opinion"], 0.35)
        self.assertEqual((target["contact_count"], target["update_count"]), (2, 1))
        self.assertEqual(result["opinions"]["events"][0]["accepted_message_count"], 2)

    def test_personal_scales_yield_opposite_readings_of_the_same_post(self):
        data = fixture((0.0, 0.2, 0.2), edges=[(1, 2), (1, 3)])
        data["contents"][0]["stance"] = 0.2
        for user, neutral in zip(data["users"], (0.0, -0.2, 0.5)):
            user["profile"]["opinion_neutral_point"] = neutral
        body = request(data, steps=1)
        body["stance_perception"] = PERSONAL_SCALE
        body["opinion_parameters"]["confidence_threshold"] = 0.5
        result = run(data, validate_simulation(body, data), EagerPolicy("criticize"))

        posts = result["propagation"]["posts"]
        self.assertEqual(posts[0]["stance"], 0.2)
        self.assertAlmostEqual(posts[1]["stance"], 0.04)
        self.assertAlmostEqual(posts[2]["stance"], 0.6)
        contacts = result["propagation"]["observations"]
        self.assertEqual({row["post_id"] for row in contacts}, {posts[0]["post_id"]})
        for index, perceived, final in ((1, 1 / 3, 7 / 30), (2, -0.2, 0.1)):
            with self.subTest(user=index):
                self.assertAlmostEqual(contacts[index - 1]["perceived_stance"], perceived)
                memory = result["agents"]["items"][index]["memories"][0]
                self.assertEqual(memory["stance"], posts[0]["stance"])
                self.assertAlmostEqual(memory["perceived_stance"], perceived)
                self.assertAlmostEqual(result["opinions"]["items"][index]["final_opinion"], final)
        self.assertAlmostEqual(result["summary"]["final_mean_opinion"], (0 + 0.08 + 0.55) / 3)

    def test_criticism_and_comment_express_round_start_opinion_not_post_update(self):
        data = fixture((0.8, 0.2))
        for action in ("criticize", "comment"):
            with self.subTest(action=action):
                result = run(data, request(data, steps=1), EagerPolicy(action))
                self.assertEqual(result["propagation"]["posts"][1]["stance"], 0.2)
                self.assertAlmostEqual(result["opinions"]["items"][1]["final_opinion"], 0.35)
                self.assertEqual(result["summary"][action + "_transmissions"], 1)

    def test_topic_age_never_resets_on_reposts_or_comments(self):
        data = fixture((0.8, 0.2), edges=[(1, 2), (2, 1)])
        body = request(data, steps=8)
        body["time_parameters"] = {"step_minutes": 30, "half_life_minutes": 60}
        result = run(data, body, EagerPolicy("comment"))
        for observation in result["propagation"]["observations"]:
            self.assertEqual(observation["freshness_factor"], 2 ** (-observation["step"] / 2))
            self.assertEqual(observation["contact_probability"], observation["base_contact_probability"] * observation["freshness_factor"])
        self.assertEqual(result["summary"]["final_freshness_factor"], 1 / 16)

    def test_zero_contact_probability_never_creates_evidence_even_with_zero_draw(self):
        data = fixture()
        for edge in data["relations"]:
            edge["activation_probability"] = 0
        result = run(data)
        self.assertEqual(result["propagation"]["observations"], [])
        self.assertEqual(result["agents"]["decisions"], [])
        self.assertEqual(result["summary"]["total_posts"], 1)

    def test_extreme_information_age_underflows_safely_without_passive_attitude_decay(self):
        data = fixture((1.0, -1.0))
        body = request(data, steps=100)
        body["time_parameters"] = {"step_minutes": 1440, "half_life_minutes": 1}
        result = run(data, body)
        self.assertEqual(result["summary"]["final_freshness_factor"], 0)
        self.assertEqual([row["final_opinion"] for row in result["opinions"]["items"]], [1, -1])
        self.assertEqual(result["summary"]["simulated_contacts"], 0)
        json.dumps(result, allow_nan=False)

    def test_seed_replay_input_immutability_and_array_order_are_stable(self):
        data = fixture(edges=[(1, 2), (2, 3), (3, 1), (1, 3)])
        body = request(data)
        original = copy.deepcopy((data, body))
        a = run_agent_simulation(data, body)
        b = run_agent_simulation(data, body)
        self.assertEqual(a, b)
        self.assertEqual((data, body), original)
        data["users"].reverse()
        data["relations"].reverse()
        data["cohorts"].reverse()
        c = run_agent_simulation(data, body)
        for name in ("summary", "graph", "propagation", "agents", "opinions", "timeseries"):
            self.assertEqual(a[name], c[name])

    def test_policy_cannot_mutate_identity_to_steal_another_agents_observation(self):
        data = fixture((0.8, 0.2, 0.2), edges=[(1, 2), (1, 3)])
        class ImpersonatingPolicy(EagerPolicy):
            def decide(self, context, rng):
                decision = super().decide(context, rng)
                if context["user_id"] == "u3":
                    context["user_id"] = "u2"
                    decision["observation_id"] = "o0000001"
                return decision
        with self.assertRaisesRegex(ValueError, "another agent"):
            run(data, policy=ImpersonatingPolicy())

    def test_invalid_policy_action_and_fabricated_source_fail_explicitly(self):
        data = fixture((0.8, 0.2))
        class InvalidPolicy(EagerPolicy):
            def __init__(self, change):
                super().__init__()
                self.change = change
            def decide(self, context, rng):
                result = super().decide(context, rng)
                result.update(self.change)
                return result
        for change in ({"action": "invent_news"}, {"action": []}, {"source_post_id": "p999999"},
                       {"observation_id": "o9999999"}, {"evidence_memory_ids": ["m-o9999999"]},
                       {"scheduled_step": 1, "action": "read", "_planned_action": "endorse"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                run(data, policy=InvalidPolicy(change))

    def test_progress_and_aggregate_counts_cover_all_steps_and_empty_cohorts(self):
        data = fixture(edges=[(1, 2), (2, 3), (3, 1)])
        progress = []
        result = run_agent_simulation(data, request(data), lambda step, total: progress.append((step, total)))
        self.assertEqual(progress, [(step, 8) for step in range(9)])
        self.assertEqual(sum(row["new_posts"] for row in result["timeseries"]["items"]), result["summary"]["total_posts"])
        self.assertEqual(sum(row["new_activated_users"] for row in result["timeseries"]["items"]), result["summary"]["total_activated_users"])
        self.assertEqual(sum(row["contact_count"] for row in result["opinions"]["timeseries"]), len(result["propagation"]["observations"]))
        empty = next(row for row in result["cohorts"]["items"] if row["cohort_id"] == "empty")
        self.assertIsNone(empty["activation_rate"])
        self.assertIsNone(empty["first_activation_step"])

    def test_region_occupation_and_unrecognized_profile_fields_do_not_change_decisions(self):
        data = fixture(edges=[(1, 2), (2, 3), (3, 1)])
        body = request(data)
        a = run_agent_simulation(data, body)
        for user in data["users"]:
            user["profile"].update(region="任意地区", occupation_context="任意职业", reach_weight=10000)
        b = run_agent_simulation(data, body)
        self.assertEqual(a["agents"], b["agents"])
        self.assertEqual(a["propagation"], b["propagation"])


class RulePolicyTests(unittest.TestCase):
    def context(self):
        return {"user_id": "u2", "role": "audience", "profile_used": {"activity_level": 1, "interests": ["文旅"]},
                "opinion": 1.0, "step": 2, "post_count": 0,
                "opinion_parameters": {"endorse_probability": 1, "criticize_probability": 0},
                "agent_parameters": AGENT_DEFAULTS,
                "memories": [{"memory_id": "m-o1", "post_id": "p1", "observation_id": "o1", "stance": 1, "relevance": 1}],
                "reflections": []}

    def test_role_activity_and_structured_interest_change_rule_choices(self):
        policy = RulePolicy()
        audience = self.context()
        media = {**audience, "role": "media"}
        self.assertNotEqual(policy.decide(audience, ConstantRandom(.9))["action"], policy.decide(media, ConstantRandom(.9))["action"])
        quiet = copy.deepcopy(audience)
        quiet["profile_used"]["activity_level"] = 0
        self.assertNotEqual(policy.decide(audience, ConstantRandom(.7))["action"], policy.decide(quiet, ConstantRandom(.7))["action"])
        unrelated = copy.deepcopy(audience)
        unrelated["memories"][0]["relevance"] = 0
        self.assertNotEqual(policy.decide(audience, ConstantRandom(.7))["action"], policy.decide(unrelated, ConstantRandom(.7))["action"])

    def test_reflection_actually_changes_a_later_decision(self):
        context = self.context()
        without = RulePolicy().decide(context, ConstantRandom(.76))
        context["reflections"] = [{"mean_stance": 1, "evidence_memory_ids": ["m-o1", "m-o2"]}]
        with_reflection = RulePolicy().decide(context, ConstantRandom(.76))
        self.assertEqual(without["action"], "comment")
        self.assertEqual(with_reflection["action"], "endorse")
        self.assertIn("反思", with_reflection["reason"])

    def test_zero_expression_coefficients_never_publish_or_schedule(self):
        context = self.context()
        context["opinion_parameters"] = {"endorse_probability": 0, "criticize_probability": 0}
        for draw in (0, .1, .9):
            result = RulePolicy().decide(context, ConstantRandom(draw))
            self.assertIn(result["action"], ("read", "ignore"))
            self.assertIsNone(result["scheduled_step"])

    def test_validator_rechecks_reflection_evidence_ownership_and_time(self):
        context = self.context()
        context["memories"][0]["memory_id"] = "m-o1"
        context["reflections"] = [{"mean_stance": 1, "evidence_memory_ids": ["m-o1", "m-o2"]}]
        proposal = {"action": "read", "source_post_id": "p1", "observation_id": "o1",
                    "evidence_memory_ids": ["m-o1", "m-o2"], "scheduled_step": None, "reason": "规则测试"}
        posts = {"p1": {"post_id": "p1", "author_id": "u1", "step": 0}}
        own = {"observation_id": "o1", "memory_id": "m-o1", "post_id": "p1", "target_user_id": "u2", "step": 1}
        for target, step, message in [("u3", 1, "another agent"), ("u2", 3, "future")]:
            evidence = {"observation_id": "o2", "memory_id": "m-o2", "target_user_id": target, "step": step}
            with self.subTest(target=target, step=step), self.assertRaisesRegex(ValueError, message):
                validate_decision(proposal, context, {"o1": own, "o2": evidence}, posts)


if __name__ == "__main__":
    unittest.main()
