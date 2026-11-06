"""Natural termination and cooperative cancellation; all LLM traffic is mocked."""

import copy
from contextlib import contextmanager
import hashlib
import json
import random
import threading
import unittest
from unittest.mock import patch

from agent_model import run_agent_simulation
from api_policy import APIPolicy, APIPolicyError
from test_agent_model import EagerPolicy, ZeroRandom, fixture, request
from test_api_model import DynamicHTTP
from test_api_policy import FakeHTTP, KEY, PARAMETERS, context, response


def natural_request(data, *, qwen=False, **parameters):
    body = request(data, steps=None, **parameters)
    body['run_until_extinct'] = True
    if qwen:
        body.update(engine='ollama_agent_demo', llm_parameters={**PARAMETERS, 'max_calls': None})
    return body


def controlled_run(data, body=None, **kwargs):
    body = body or natural_request(data)
    if body.get('engine') == 'ollama_agent_demo' and 'policy' not in kwargs:
        kwargs['policy'] = APIPolicy(body['llm_parameters'], KEY, should_cancel=kwargs.get('should_cancel'))
    with patch('agent_model.random.Random', return_value=ZeroRandom()):
        return run_agent_simulation(data, body, **kwargs)


class NaturalModelTests(unittest.TestCase):
    def test_500_user_mock_chain_reaches_499_layers_and_stops_naturally(self):
        data = fixture((.8,) * 500)
        body = natural_request(data, max_posts_per_agent=1)
        progress = []
        result = controlled_run(data, body, policy=EagerPolicy(), progress_callback=lambda step, total: progress.append((step, total)))
        self.assertEqual(result['summary']['total_posts'], 500)
        self.assertEqual(result['summary']['total_activated_users'], 500)
        self.assertEqual(result['summary']['max_depth'], 499)
        self.assertEqual(result['summary']['max_post_depth'], 499)
        self.assertEqual(max(row['depth'] for row in result['propagation']['posts']), 499)
        self.assertEqual(result['summary']['steps_completed'], 500)
        self.assertEqual(result['summary']['extinct_step'], 500)
        self.assertEqual(result['summary']['finished_reason'], 'extinct')
        self.assertIsNone(result['summary']['requested_steps'])
        self.assertIsNone(result['metadata']['requested_steps'])
        self.assertEqual(result['summary']['simulated_duration_minutes'], 500)
        self.assertEqual(result['summary']['final_freshness_factor'], 2**(-500/43200))
        self.assertEqual(len(result['timeseries']['items']), 501)
        self.assertEqual(progress[-1], (500, None))
        self.assertTrue(all(total is None for _, total in progress))
        self.assertTrue(result['metadata']['run_until_extinct'])
        self.assertFalse(result['metadata']['partial_result'])
        self.assertEqual(result['metadata']['stopping_reason'], 'extinct')
        self.assertEqual(len(result['propagation']['edges']), 499)
        json.dumps(result, ensure_ascii=False, allow_nan=False)

    def test_empty_frontier_waits_for_future_plan_without_a_horizon(self):
        data = fixture((.8, .2), edges=[(1, 2), (2, 1)])
        result = controlled_run(data, natural_request(data, max_posts_per_agent=2, cooldown_steps=4), policy=EagerPolicy())
        self.assertEqual([row['step'] for row in result['propagation']['posts']], [0, 1, 4, 5])
        self.assertEqual(result['timeseries']['items'][3]['new_posts'], 0)
        self.assertEqual(result['summary']['extinct_step'], 6)
        self.assertEqual(result['summary']['steps_completed'], 6)
        self.assertEqual(result['summary']['repeated_publications'], 2)

    def test_future_plan_beyond_old_110_step_schema_bound_executes(self):
        data = fixture((.8,) * 120, edges=[(i, i+1) for i in range(1, 120)] + [(120, 119)])
        result = controlled_run(data, natural_request(data, max_posts_per_agent=2, cooldown_steps=10), policy=EagerPolicy())
        schedules = [row['scheduled_step'] for row in result['agents']['decisions'] if row['scheduled_step'] is not None]
        self.assertIn(128, schedules)
        self.assertEqual(result['summary']['steps_completed'], 130)
        self.assertEqual(result['summary']['finished_reason'], 'extinct')
        self.assertTrue(all(item['plan'] is None for item in result['agents']['items']))

    def test_repeated_authors_deepen_post_path_beyond_first_participation_tree(self):
        data = fixture((.8, .2), edges=[(1, 2), (2, 1)])
        result = controlled_run(data, natural_request(data, max_posts_per_agent=3), policy=EagerPolicy())
        self.assertEqual(result['summary']['total_activated_users'], 2)
        self.assertEqual(result['summary']['total_posts'], 6)
        self.assertEqual(result['summary']['max_depth'], 1)
        self.assertEqual(result['summary']['max_post_depth'], 5)
        self.assertGreater(result['summary']['max_post_depth'], result['summary']['max_depth'])

    def test_fixed_rule_full_results_match_saved_pre_change_hashes(self):
        # Captured from committed Qwen baseline 1533b23; ignore version only.
        expected = {7: '15deded86ea865913736b665431159ffaea21e99e7106a6d05c496826d40cf3b',
                    11: '293e9552d180834fed59b4b9ea893def126883172379feaadea931cf231068b8',
                    20261029: 'd613b0f94efdbc83017d5065244b2b447c23ecf4f395156c605b2a5d03c20b30'}
        data = fixture(edges=[(1, 2), (2, 3), (3, 1)])
        for seed, digest in expected.items():
            body = request(data); body['random_seed'] = seed
            result = run_agent_simulation(data, body)
            result['metadata'].pop('engine_version')
            actual = hashlib.sha256(json.dumps(result, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
            self.assertEqual(actual, digest, seed)
            self.assertNotIn('run_until_extinct', result['metadata'])

    def test_pre_cancel_returns_seed_only_valid_zero_round_output(self):
        data = fixture()
        policy = EagerPolicy()
        progress = []
        result = controlled_run(data, policy=policy, should_cancel=lambda: True,
                                progress_callback=lambda step, total: progress.append((step, total)))
        summary = result['summary']
        self.assertEqual(summary['steps_completed'], 0)
        self.assertEqual(summary['simulated_duration_minutes'], 0)
        self.assertEqual(summary['final_freshness_factor'], 1)
        self.assertIsNone(summary['peak_step'])
        self.assertIsNone(summary['peak_time_minutes'])
        self.assertIsNone(summary['extinct_step'])
        self.assertEqual(summary['finished_reason'], 'cancelled')
        self.assertEqual(len(result['timeseries']['items']), 1)
        self.assertEqual(policy.contexts, [])
        self.assertEqual(progress, [(0, None)])
        self.assertEqual(result['metadata']['stopping_reason'], 'user_cancelled')
        self.assertTrue(result['metadata']['partial_result'])
        self.assertEqual(summary['total_posts'], 1)

    def test_fixed_mode_can_cancel_before_start_without_losing_requested_window(self):
        data = fixture()
        result = controlled_run(data, request(data, steps=8), policy=EagerPolicy(), should_cancel=lambda: True)
        self.assertEqual(result['summary']['requested_steps'], 8)
        self.assertEqual(result['summary']['steps_completed'], 0)
        self.assertFalse(result['metadata']['run_until_extinct'])
        self.assertEqual(result['summary']['finished_reason'], 'cancelled')

    def test_cancel_mid_round_preserves_all_contacts_and_synchronous_updates(self):
        data = fixture((.8, 0, .2, -.5), edges=[(1, 2), (1, 3), (1, 4)])
        stopped = threading.Event()
        class StopAfterFirst(EagerPolicy):
            def decide(self, source, rng):
                proposal = super().decide(source, rng)
                stopped.set()
                return proposal
        policy = StopAfterFirst()
        result = controlled_run(data, policy=policy, should_cancel=stopped.is_set)
        self.assertEqual(len(policy.contexts), 1)
        self.assertEqual(result['summary']['steps_completed'], 1)
        self.assertEqual(result['summary']['total_posts'], 2)
        self.assertEqual(result['summary']['simulated_contacts'], 3)
        self.assertEqual(result['summary']['finished_reason'], 'cancelled')
        self.assertIsNone(result['summary']['extinct_step'])
        values = {row['user_id']: row['final_opinion'] for row in result['opinions']['items']}
        for uid, value in [('u2', .2), ('u3', .35), ('u4', -.175)]:
            self.assertAlmostEqual(values[uid], value)
        self.assertEqual(len(result['opinions']['events']), 3)
        self.assertEqual(sum(row['contact_count'] for row in result['opinions']['items']), 3)
        self.assertEqual(len(result['agents']['decisions']), 1)

    def test_cancel_preserves_unexecuted_future_plan_and_current_records(self):
        data = fixture((.8, .2), edges=[(1, 2), (2, 1)])
        stopped = threading.Event()
        def progress(step, total):
            if step == 2: stopped.set()
        result = controlled_run(data, natural_request(data, cooldown_steps=4), policy=EagerPolicy(),
                                progress_callback=progress, should_cancel=stopped.is_set)
        self.assertEqual(result['summary']['steps_completed'], 2)
        self.assertEqual(result['summary']['finished_reason'], 'cancelled')
        plan = next(row['plan'] for row in result['agents']['items'] if row['user_id'] == 'u1')
        self.assertEqual(plan['scheduled_step'], 4)
        self.assertEqual(len(result['propagation']['posts']), 2)


class NaturalAPITests(unittest.TestCase):
    def test_null_budget_allows_more_than_old_500_mock_calls(self):
        policy = APIPolicy({**PARAMETERS, 'max_calls': None}, KEY)
        fake = FakeHTTP([response()] * 501)
        with patch.object(policy, '_request_json', side_effect=fake):
            for _ in range(501): policy.decide(context(), random.Random(7))
        report = policy.report()
        self.assertIsNone(report['parameters']['max_calls'])
        self.assertEqual(report['summary']['call_count'], 501)

    def test_pre_cancel_qwen_never_connects_or_claims_inference(self):
        data = fixture()
        with patch('api_policy.APIPolicy._request_json') as network:
            result = controlled_run(data, natural_request(data, qwen=True), should_cancel=lambda: True)
        network.assert_not_called()
        self.assertEqual(result['summary']['steps_completed'], 0)
        self.assertEqual(result['summary']['llm_calls'], 0)
        self.assertFalse(result['metadata']['llm_used'])
        self.assertIsNone(result['llm']['parameters']['max_calls'])

    def test_cancel_current_mock_call_can_finish_but_no_next_call_starts(self):
        data = fixture((.8, 0, .2, -.5), edges=[(1, 2), (1, 3), (1, 4)])
        stopped = threading.Event()
        fake = DynamicHTTP()
        def transport(path, body=None):
            value = fake(path, body)
            if path == '/api/chat': stopped.set()
            return value
        with patch('api_policy.APIPolicy._request_json', side_effect=transport):
            result = controlled_run(data, natural_request(data, qwen=True), should_cancel=stopped.is_set)
        self.assertEqual(result['summary']['llm_calls'], 1)
        self.assertEqual(result['summary']['total_posts'], 2)
        self.assertEqual(len(result['opinions']['events']), 3)
        self.assertEqual(len([row for row in fake.requests if row[0] == '/api/chat']), 1)
        self.assertTrue(result['metadata']['llm_used'])
        self.assertEqual(result['summary']['finished_reason'], 'cancelled')

    def test_cancel_during_network_failure_keeps_failed_audit_and_partial_output(self):
        data = fixture((.8, 0, .2), edges=[(1, 2), (1, 3)])
        stopped = threading.Event()
        fake = FakeHTTP()
        def transport(path, body=None):
            if path == '/api/chat':
                stopped.set()
                raise APIPolicyError('api_connection_lost', 'mock connection loss')
            return fake(path, body)
        with patch('api_policy.APIPolicy._request_json', side_effect=transport):
            result = controlled_run(data, natural_request(data, qwen=True), should_cancel=stopped.is_set)
        self.assertEqual(result['summary']['llm_calls'], 1)
        self.assertFalse(result['metadata']['llm_used'])
        self.assertEqual(result['summary']['finished_reason'], 'cancelled')
        self.assertEqual(result['llm']['calls'][0]['error']['code'], 'api_connection_lost')
        self.assertEqual(len(result['opinions']['events']), 2)
        self.assertEqual(result['agents']['decisions'], [])

    def test_cancel_after_invalid_output_does_not_start_correction_retry(self):
        data = fixture()
        stopped = threading.Event()
        fake = FakeHTTP([response(source_memory_id='never-seen')])
        def transport(path, body=None):
            value = fake(path, body)
            if path == '/api/chat': stopped.set()
            return value
        with patch('api_policy.APIPolicy._request_json', side_effect=transport):
            result = controlled_run(data, natural_request(data, qwen=True), should_cancel=stopped.is_set)
        self.assertEqual(result['summary']['llm_calls'], 1)
        self.assertEqual(len([row for row in fake.requests if row[0] == '/api/chat']), 1)
        self.assertEqual(result['summary']['finished_reason'], 'cancelled')
        self.assertEqual(result['llm']['calls'][0]['error']['code'], 'api_decision_invalid')

    def test_cancel_while_waiting_for_inference_lock_is_not_a_chat_attempt(self):
        data = fixture()
        stopped = threading.Event()
        fake = FakeHTTP()
        class StopLock:
            def __enter__(self):
                stopped.set()
            def __exit__(self, *_):
                return False
        with patch('api_policy.APIPolicy._request_json', side_effect=fake), patch('api_policy._INFERENCE_LOCK', StopLock()):
            result = controlled_run(data, natural_request(data, qwen=True), should_cancel=stopped.is_set)
        self.assertFalse(any(path == '/api/chat' for path, _ in fake.requests))
        self.assertEqual(result['summary']['llm_calls'], 0)
        self.assertFalse(result['metadata']['llm_used'])
        self.assertEqual(result['summary']['finished_reason'], 'cancelled')


if __name__ == '__main__':
    unittest.main()
