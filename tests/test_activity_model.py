"""Timing and delivery semantics, with no external model calls."""

import copy
import math
import unittest
from unittest.mock import patch

from activity_model import ActivityScheduler, DEFAULTS, MODE
from agent_model import run_agent_simulation
from contracts import validate_dataset, validate_simulation, ValidationError
from test_agent_model import fixture, request, EagerPolicy, ZeroRandom


def settings(**changes):
    return {"mode": MODE, **DEFAULTS, **changes}


def body(data, **parameters):
    value = request(data)
    value.pop("steps")
    value["time_parameters"] = {"step_minutes": 30, "half_life_minutes": 180, "duration_minutes": 90}
    value["activity_parameters"] = settings(**parameters)
    return validate_simulation(value, validate_dataset(data))


class ActivityTests(unittest.TestCase):
    def test_exact_baseline_and_final_short_window(self):
        engine = ActivityScheduler({"u": {"activity_level": 1}}, settings(circadian_strength=0), 5)
        one = engine.sample(0, 30, 1)
        last = engine.sample(30, 31, 2)
        self.assertAlmostEqual(one["baseline_hazard"], 2 * 30 / 1440)
        self.assertAlmostEqual(last["baseline_hazard"], 2 / 1440)
        self.assertAlmostEqual(last["expected_online_users"], -math.expm1(-2 / 1440))

    def test_circadian_day_night_and_switch_off(self):
        def hazard(hour, strength):
            s = ActivityScheduler({"u": {"activity_level": 1}}, settings(start_hour=hour, circadian_strength=strength), 1)
            return s.integrate(0, 60)
        self.assertGreater(hazard(20, 1)["baseline_hazard"], hazard(2, 1)["baseline_hazard"])
        self.assertEqual(hazard(20, 0)["baseline_hazard"], hazard(2, 0)["baseline_hazard"])
        night_then_dawn = ActivityScheduler({"u": {"activity_level": 1}}, settings(start_hour=2, circadian_strength=1), 1)
        full = night_then_dawn.integrate(0, 120)
        self.assertAlmostEqual(full["baseline_hazard"], .2 * 2 * 120 / 1440)

    def test_excitation_decay_and_causal_commit(self):
        s = ActivityScheduler({"u": {"activity_level": 1}}, settings(baseline_sessions_per_day=0, circadian_strength=0), 3)
        self.assertEqual(s.sample(0, 30, 1)["expected_online_users"], 0)
        s.record_publications(30, 1)
        first = s.sample(30, 60, 2)
        second = s.sample(60, 90, 3)
        self.assertGreater(first["excitation_hazard"], second["excitation_hazard"])
        self.assertGreater(second["excitation_hazard"], 0)
        with self.assertRaises(ValueError):
            s.record_publications(60, 1)

    def test_same_seed_and_input_order_are_reproducible(self):
        profiles = {str(i): {"activity_level": .5} for i in range(50)}
        a = ActivityScheduler(profiles, settings(), 8)
        b = ActivityScheduler(dict(reversed(list(profiles.items()))), settings(), 8)
        for k in range(4):
            self.assertEqual(a.sample(k * 60, (k + 1) * 60, k + 1),
                             b.sample(k * 60, (k + 1) * 60, k + 1))

    def test_inactive_users_have_no_contacts_impressions_or_decisions(self):
        data = fixture()
        for u in data["users"]:
            u["profile"]["activity_level"] = 0
        value = body(data)
        value["recommendation_parameters"] = {
            "mode": "xiaohongshu_like_v1", "feed_size": 2, "max_impressions_per_step": 50,
            "daily_sessions_at_full_activity": 24, "exploration_rate": 0, "open_probability": 1}
        result = run_agent_simulation(validate_dataset(data), value, policy=EagerPolicy())
        self.assertEqual(result["summary"]["online_sessions"], 0)
        self.assertEqual(result["propagation"]["observations"], [])
        self.assertEqual(result["propagation"]["impressions"], [])
        self.assertEqual(result["agents"]["decisions"], [])
        self.assertEqual(result["summary"]["total_posts"], 1)
        self.assertGreater(result["summary"]["pending_share_deliveries"], 0)
        self.assertIsNone(result["summary"]["extinct_step"])
        self.assertEqual(result["summary"]["steps_completed"], 3)

    def test_offline_share_is_read_only_after_later_online_session(self):
        data = validate_dataset(fixture(values=(.8, .8), edges=[(1, 2)]))
        value = body(data)
        def sample(_self, start, end, step):
            return {"step": step, "elapsed_minutes": end, "clock_hour": 8 + end / 60,
                    "online_user_ids": [] if step == 1 else ["u2"],
                    "online_users": 0 if step == 1 else 1, "expected_online_users": 1.,
                    "circadian_factor": 1., "baseline_hazard": 1., "excitation_hazard": 0., "excitation_mass": 0.}
        with patch("activity_model.ActivityScheduler.sample", sample), patch("agent_model.random.Random", return_value=ZeroRandom()):
            result = run_agent_simulation(data, value, policy=EagerPolicy())
        contacts = result["propagation"]["observations"]
        self.assertEqual(len(contacts), 1)
        self.assertEqual(contacts[0]["step"], 2)
        self.assertEqual(contacts[0]["target_user_id"], "u2")
        self.assertEqual(result["summary"]["pending_share_deliveries"], 0)
        self.assertTrue(all(d["step"] >= 2 for d in result["agents"]["decisions"]))

    def test_recommendation_uses_same_online_set_without_second_session_gate(self):
        from xhs_recommendation import recommend_step
        data = validate_dataset(fixture(values=(.8, .8)))
        users = {u["user_id"]: u for u in data["users"]}
        profiles = {uid: {"activity_level": 0, "interests": []} for uid in users}
        rows = recommend_step(posts=[{"post_id": "p1", "author_id": "u1", "step": 0, "text": "", "elapsed_minutes": 0}],
            users=users, profiles=profiles, relations=[], content=data["contents"][0],
            shown_posts={uid: set() for uid in users}, observations=[], elapsed_minutes=30, step_minutes=30,
            half_life_minutes=180, parameters={"feed_size": 2, "max_impressions_per_step": 50,
            "daily_sessions_at_full_activity": 0, "exploration_rate": 0, "open_probability": 1},
            rng=ZeroRandom(), active_user_ids={"u2"})
        self.assertEqual([r["target_user_id"] for r in rows], ["u2"])

    def test_contract_requires_bounded_time_and_valid_parameters(self):
        data = validate_dataset(fixture())
        value = request(data)
        value["activity_parameters"] = settings()
        with self.assertRaises(ValidationError):
            validate_simulation(value, data)
        valid = body(data)
        for changes in ({"start_hour": True}, {"excitation_strength": .81}, {"baseline_sessions_per_day": -1},
                        {"circadian_strength": float("nan")}, {"mode": "other"}, {"unknown": 1}):
            invalid = {**valid, "activity_parameters": {**settings(), **changes}}
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                validate_simulation(invalid, data)

    def test_read_intentions_do_not_create_excitation(self):
        data = validate_dataset(fixture(values=(.8, .8)))
        value = body(data, circadian_strength=0)
        with patch("agent_model.random.Random", return_value=ZeroRandom()):
            result = run_agent_simulation(data, value, policy=EagerPolicy(publish=False))
        self.assertEqual(result["summary"]["total_posts"], 1)
        self.assertGreater(len(result["agents"]["decisions"]), 0)
        for row in result["activity"]["items"]:
            self.assertAlmostEqual(row["excitation_mass"], 2 ** (-row["elapsed_minutes"] / 60))

    def test_overdue_plan_waits_until_user_is_online(self):
        data = validate_dataset(fixture(values=(.8, .8, .8), edges=[(1, 2), (2, 3), (3, 2)]))
        value = body(data)
        value["time_parameters"]["duration_minutes"] = 180
        value["steps"] = 6
        value["agent_parameters"]["cooldown_steps"] = 3
        def sample(_self, start, end, step):
            active = [] if step in (4, 5) else ["u1", "u2", "u3"]
            return {"step": step, "elapsed_minutes": end, "clock_hour": 8 + end / 60,
                    "online_user_ids": active, "online_users": len(active), "expected_online_users": 3.,
                    "circadian_factor": 1., "baseline_hazard": 1., "excitation_hazard": 0., "excitation_mass": 0.}
        with patch("activity_model.ActivityScheduler.sample", sample), patch("agent_model.random.Random", return_value=ZeroRandom()):
            result = run_agent_simulation(data, value, policy=EagerPolicy())
        u2 = [d for d in result["agents"]["decisions"] if d["user_id"] == "u2"]
        self.assertTrue(any(d["step"] == 3 and d["scheduled_step"] == 4 for d in u2))
        self.assertTrue(any(d["step"] == 6 and d["executed"] for d in u2))
        self.assertFalse(any(d["step"] in (4, 5) for d in u2))

    def test_bdi_decisions_and_contacts_belong_to_online_users(self):
        from api_policy import APIPolicy
        from test_bdi_policy import BDITransport, PARAMS, KEY
        data = validate_dataset(fixture(values=(.8, .8)))
        value = body(data)
        value.update(engine="ollama_agent_demo", llm_parameters=PARAMS)
        policy = APIPolicy(PARAMS, KEY)
        with patch("agent_model.random.Random", return_value=ZeroRandom()), patch.object(policy, "_request_json", side_effect=BDITransport()):
            result = run_agent_simulation(data, value, policy=policy)
        online = {row["step"]: set(row["online_user_ids"]) for row in result["activity"]["items"]}
        self.assertTrue(any(d.get("bdi") for d in result["agents"]["decisions"]))
        for row in result["agents"]["decisions"]:
            self.assertIn(row["user_id"], online[row["step"]])
        for row in result["propagation"]["observations"]:
            self.assertIn(row["target_user_id"], online[row["step"]])

    def test_omitted_and_off_modes_preserve_legacy_results(self):
        data = validate_dataset(fixture())
        value = validate_simulation(request(data), data)
        off = {**value, "activity_parameters": {"mode": "off"}}
        with patch("agent_model.random.Random", return_value=ZeroRandom()):
            before = run_agent_simulation(data, value, policy=EagerPolicy())
            after = run_agent_simulation(data, off, policy=EagerPolicy())
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
