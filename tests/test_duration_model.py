"""Finite simulated-time horizons, independent of cascade exhaustion."""

import math
import threading
import unittest
from unittest.mock import patch

from agent_model import run_agent_simulation
from contracts import ValidationError, validate_dataset, validate_simulation
from test_agent_model import EagerPolicy, ZeroRandom, fixture, request


def duration_request(data, *, duration=4320, step_minutes=30, half_life=180, **options):
    body = request(data, **options)
    body.pop('steps')
    body['time_parameters'] = {'step_minutes': step_minutes, 'half_life_minutes': half_life,
                               'duration_minutes': duration}
    return body


def simulate(data, body=None, *, policy=None, **options):
    data = validate_dataset(data)
    body = validate_simulation(body or duration_request(data), data)
    with patch('agent_model.random.Random', return_value=ZeroRandom()):
        return run_agent_simulation(data, body, policy=policy or EagerPolicy(), **options)


class DurationContractTests(unittest.TestCase):
    def test_three_days_derives_144_steps_and_round_trips_normalized_request(self):
        data = validate_dataset(fixture())
        normalized = validate_simulation(duration_request(data), data)
        self.assertEqual(normalized['steps'], 144)
        self.assertEqual(normalized['time_parameters']['duration_minutes'], 4320)
        self.assertEqual(validate_simulation(normalized, data), normalized)
        normalized['run_until_extinct'] = False
        self.assertEqual(validate_simulation(normalized, data), normalized)

    def test_null_or_matching_steps_allowed_but_conflicting_or_noninteger_steps_rejected(self):
        data = validate_dataset(fixture())
        body = duration_request(data)
        for steps in (None, 144):
            with self.subTest(steps=steps):
                self.assertEqual(validate_simulation({**body, 'steps': steps}, data)['steps'], 144)
        for steps in (12, 143, 145, True, 144.0, '144'):
            with self.subTest(steps=steps), self.assertRaises(ValidationError):
                validate_simulation({**body, 'steps': steps}, data)

    def test_duration_bounds_and_incompatible_natural_mode(self):
        data = validate_dataset(fixture())
        for duration in (0, -1, 43200.1, True, None, '4320', math.inf, math.nan):
            with self.subTest(duration=duration), self.assertRaises(ValidationError):
                validate_simulation(duration_request(data, duration=duration), data)
        for duration in (1, 1.5, 43200):
            with self.subTest(duration=duration):
                self.assertEqual(validate_simulation(duration_request(data, duration=duration), data)
                                 ['time_parameters']['duration_minutes'], duration)
        with self.assertRaises(ValidationError):
            validate_simulation({**duration_request(data), 'run_until_extinct': True}, data)

    def test_duration_only_supported_by_agent_engines_and_legacy_steps_stay_bounded(self):
        data = validate_dataset(fixture())
        for engine in ('ic_demo', 'ic_deffuant_demo'):
            body = duration_request(data)
            body.pop('agent_parameters')
            body['engine'] = engine
            if engine == 'ic_demo':
                body.pop('opinion_parameters')
            with self.subTest(engine=engine), self.assertRaises(ValidationError):
                validate_simulation(body, data)
        with self.assertRaises(ValidationError):
            validate_simulation(request(data, steps=101), data)
        legacy = validate_simulation(request(data, steps=8), data)
        self.assertNotIn('duration_minutes', legacy['time_parameters'])

    def test_decimal_step_ratio_does_not_add_a_zero_length_final_round(self):
        data = validate_dataset(fixture())
        normalized = validate_simulation(duration_request(data, duration=4.2, step_minutes=1.4), data)
        self.assertEqual(normalized['steps'], 3)


class DurationModelTests(unittest.TestCase):
    def test_idle_cascade_continues_to_three_days_without_extra_decisions(self):
        data = fixture(edges=[])
        policy = EagerPolicy()
        progress = []
        result = simulate(data, policy=policy, progress_callback=lambda step, total: progress.append((step, total)))
        summary = result['summary']
        self.assertEqual(summary['steps_completed'], 144)
        self.assertEqual(summary['requested_steps'], 144)
        self.assertEqual(summary['requested_duration_minutes'], 4320)
        self.assertEqual(summary['simulated_duration_minutes'], 4320)
        self.assertEqual(summary['finished_reason'], 'horizon_reached')
        self.assertEqual(summary['extinct_step'], 1)
        self.assertEqual(summary['final_freshness_factor'], 2**-24)
        self.assertEqual(summary['total_posts'], 1)
        self.assertEqual(summary['max_post_depth'], 0)
        self.assertEqual(policy.contexts, [])
        self.assertEqual(result['agents']['decisions'], [])
        for series in (result['timeseries']['items'], result['opinions']['timeseries']):
            self.assertEqual(len(series), 145)
            self.assertEqual(series[-1]['elapsed_minutes'], 4320)
        self.assertTrue(all(row['new_posts'] == 0 for row in result['timeseries']['items'][1:]))
        self.assertEqual(progress[-1], (144, 144))
        self.assertEqual(result['metadata']['stopping_reason'], 'time_horizon_reached')
        self.assertFalse(result['metadata']['run_until_extinct'])
        self.assertFalse(result['metadata']['partial_result'])
        self.assertEqual(result['metadata']['engine_version'], 'local-agent-demo-1.2')

    def test_partial_final_round_uses_exact_horizon_in_every_event_and_summary(self):
        data = fixture((.8,) * 4)
        body = duration_request(data, duration=65, step_minutes=30, half_life=30, max_posts_per_agent=1)
        policy = EagerPolicy()
        result = simulate(data, body, policy=policy)
        self.assertEqual([row['elapsed_minutes'] for row in result['timeseries']['items']], [0, 30, 60, 65])
        self.assertEqual(result['summary']['simulated_duration_minutes'], 65)
        self.assertEqual(result['summary']['peak_time_minutes'], 30)
        self.assertAlmostEqual(result['summary']['final_freshness_factor'], 2**(-65/30))
        self.assertEqual(result['summary']['max_post_depth'], 3)
        for collection in (result['propagation']['posts'], result['propagation']['edges'],
                           result['propagation']['observations'], result['agents']['decisions'],
                           result['opinions']['events'], result['opinions']['timeseries'],
                           result['graph']['edges'], policy.contexts):
            self.assertEqual(collection[-1]['elapsed_minutes'], 65)
            self.assertTrue(all(row['elapsed_minutes'] <= 65 for row in collection))
        self.assertEqual(result['graph']['nodes'][-1]['activated_at_minutes'], 65)

    def test_horizon_shorter_than_one_step_finishes_at_duration(self):
        data = fixture(edges=[])
        result = simulate(data, duration_request(data, duration=5, step_minutes=30, half_life=5))
        self.assertEqual(result['summary']['steps_completed'], 1)
        self.assertEqual(result['summary']['simulated_duration_minutes'], 5)
        self.assertEqual(result['summary']['final_freshness_factor'], .5)
        self.assertEqual(result['summary']['extinct_time_minutes'], 5)

    def test_decimal_multiple_ends_at_exact_requested_time_in_all_records(self):
        data = fixture((.8,) * 4)
        body = duration_request(data, duration=4.2, step_minutes=1.4, half_life=4.2,
                                max_posts_per_agent=1)
        policy = EagerPolicy()
        result = simulate(data, body, policy=policy)
        self.assertEqual(result['summary']['steps_completed'], 3)
        self.assertEqual(result['summary']['simulated_duration_minutes'], 4.2)
        self.assertEqual(result['summary']['final_freshness_factor'], .5)
        for collection in (result['timeseries']['items'], result['opinions']['timeseries'],
                           result['propagation']['posts'], result['propagation']['edges'],
                           result['propagation']['observations'], result['agents']['decisions'],
                           result['opinions']['events'], result['graph']['edges'], policy.contexts):
            self.assertEqual(collection[-1]['elapsed_minutes'], 4.2)
            if 'freshness_factor' in collection[-1]:
                self.assertEqual(collection[-1]['freshness_factor'], .5)
        self.assertEqual(result['graph']['nodes'][-1]['activated_at_minutes'], 4.2)

    def test_waiting_plan_executes_within_horizon_and_idle_tail_keeps_running(self):
        data = fixture((.8, .2), edges=[(1, 2), (2, 1)])
        body = duration_request(data, duration=10, step_minutes=1, half_life=43200,
                                cooldown_steps=4)
        result = simulate(data, body, policy=EagerPolicy(stop_after=2))
        self.assertEqual([row['step'] for row in result['propagation']['posts']], [0, 1, 4, 5])
        self.assertEqual(result['summary']['steps_completed'], 10)
        self.assertEqual(result['summary']['finished_reason'], 'horizon_reached')
        self.assertEqual(result['timeseries']['items'][3]['new_posts'], 0)
        self.assertEqual(result['timeseries']['items'][-1]['new_posts'], 0)

    def test_user_cancel_retains_partial_duration_and_pending_plan(self):
        data = fixture((.8, .2), edges=[(1, 2), (2, 1)])
        body = duration_request(data, duration=10, step_minutes=1, half_life=43200, cooldown_steps=4)
        stopped = threading.Event()
        def progress(step, total):
            if step == 2:
                stopped.set()
        result = simulate(data, body, progress_callback=progress, should_cancel=stopped.is_set)
        self.assertEqual(result['summary']['finished_reason'], 'cancelled')
        self.assertEqual(result['summary']['simulated_duration_minutes'], 2)
        self.assertEqual(result['summary']['requested_duration_minutes'], 10)
        self.assertEqual(result['metadata']['stopping_reason'], 'user_cancelled')
        self.assertTrue(result['metadata']['partial_result'])
        plan = next(row['plan'] for row in result['agents']['items'] if row['user_id'] == 'u1')
        self.assertEqual(plan['scheduled_step'], 4)

    def test_api_idle_tail_does_not_start_model_requests(self):
        data = fixture(edges=[])
        body = duration_request(data, duration=4320)
        body['engine'] = 'ollama_agent_demo'
        body['llm_parameters'] = {'provider': 'deepseek', 'model': 'deepseek-flash',
                                  'max_calls': 80, 'timeout_seconds': 60,
                                  'temperature': 0.2, 'max_output_tokens': 384}
        body = validate_simulation(body, validate_dataset(data))
        with patch('api_policy.APIPolicy._request_json') as network:
            result = run_agent_simulation(data, body, policy=EagerPolicy())
        network.assert_not_called()
        self.assertEqual(result['summary']['llm_calls'], 0)
        self.assertEqual(result['summary']['steps_completed'], 144)
        self.assertEqual(result['metadata']['engine_version'], 'ollama-agent-demo-2.1-api-time')


if __name__ == '__main__':
    unittest.main()
