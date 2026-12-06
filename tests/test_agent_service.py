"""Contract and persisted-task checks for the local agent engine; no network calls."""

import copy
import json
from pathlib import Path
import tempfile
import time
import unittest

from contracts import AGENT_DEFAULTS, AGENT_ENGINE, OPINION_DEFAULTS, TIME_DEFAULTS, ValidationError, validate_simulation
from generate_agent_demo_data import build_agent_demo
from generate_demo_data import build_demo
from server import Store

ROOT = Path(__file__).resolve().parents[1]


class AgentContractTests(unittest.TestCase):
    def test_new_engine_fills_independent_agent_opinion_and_clock_defaults(self):
        data, sample = build_agent_demo()
        request = {key: sample[key] for key in ('dataset_id', 'content_id', 'publisher_ids', 'engine')}
        normalized = validate_simulation(request, data)
        self.assertEqual(normalized['agent_parameters'], AGENT_DEFAULTS)
        self.assertEqual(normalized['opinion_parameters'], OPINION_DEFAULTS)
        self.assertEqual(normalized['time_parameters'], TIME_DEFAULTS)
        legacy_request = {**request, 'agent_parameters': {'max_posts_per_agent': 1}}
        self.assertEqual(validate_simulation(legacy_request, data), normalized)
        normalized['agent_parameters']['cooldown_steps'] = 1
        self.assertEqual(validate_simulation(request, data)['agent_parameters'], AGENT_DEFAULTS)

    def test_integer_limits_cross_constraints_and_unknown_parameters_are_rejected(self):
        data, request = build_agent_demo()
        bounds = {'memory_limit': (5, 100), 'retrieval_count': (1, 10), 'cooldown_steps': (1, 10),
                  'reflection_interval': (1, 20)}
        for name, (lower, upper) in bounds.items():
            for value in [True, False, None, '3', 2.0, lower - 1, upper + 1, 10**400]:
                with self.subTest(name=name, value=str(value)[:20]), self.assertRaises(ValidationError) as caught:
                    validate_simulation({**request, 'agent_parameters': {name: value}}, data)
                self.assertEqual(caught.exception.field, 'simulation.agent_parameters.' + name)
        for parameters in [None, [], {'unknown': 1}, {'memory_limit': 5, 'retrieval_count': 6}, {'policy': 'llm'}]:
            with self.subTest(parameters=parameters), self.assertRaises(ValidationError):
                validate_simulation({**request, 'agent_parameters': parameters}, data)

    def test_older_engines_reject_agent_settings_without_changing_their_clock(self):
        data, request = build_agent_demo()
        for engine in ['ic_demo', 'ic_deffuant_demo']:
            body = {key: request[key] for key in ('dataset_id', 'content_id', 'publisher_ids')}
            body.update(engine=engine, agent_parameters={})
            with self.subTest(engine=engine), self.assertRaises(ValidationError) as caught:
                validate_simulation(body, data)
            self.assertEqual(caught.exception.field, 'simulation.agent_parameters')
            body.pop('agent_parameters')
            normalized = validate_simulation(body, data)
            self.assertNotIn('time_parameters', normalized)
            self.assertNotIn('agent_parameters', normalized)

    def test_behavior_profiles_have_explicit_engine_specific_validation(self):
        data, request = build_agent_demo()
        cases = [('activity_level', True), ('activity_level', -0.1), ('activity_level', float('inf')),
                 ('interests', '旅游'), ('interests', ['']), ('interests', [1]),
                 ('interests', ['a'] * 31)]
        for key, value in cases:
            bad = copy.deepcopy(data)
            bad['users'][0]['profile'][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValidationError) as caught:
                validate_simulation(request, bad)
            self.assertIn('.profile.' + key, caught.exception.field)
        data['users'][0].pop('profile')
        self.assertEqual(validate_simulation(request, data)['engine'], AGENT_ENGINE)


class AgentDataTests(unittest.TestCase):
    def test_fixture_is_reproducible_and_does_not_overwrite_older_inputs(self):
        dataset, request = build_agent_demo()
        self.assertEqual((dataset, request), build_agent_demo())
        for name, value in [('sample_agent_dataset.json', dataset), ('sample_agent_simulation.json', request)]:
            self.assertEqual(json.loads((ROOT / 'data' / name).read_text()), value)
        older, older_request, _ = build_demo()
        self.assertNotEqual(older['dataset_id'], dataset['dataset_id'])
        self.assertEqual(older['relations'], dataset['relations'])
        self.assertEqual(older['contents'], dataset['contents'])
        self.assertEqual([(u['user_id'], u['opinion']) for u in older['users']],
                         [(u['user_id'], u['opinion']) for u in dataset['users']])
        self.assertEqual(older_request['engine'], 'ic_deffuant_demo')
        self.assertIn('不是真实人口调查', older['users'][0]['profile']['description'])


class AgentServiceTests(unittest.TestCase):
    def test_agent_outputs_and_observation_evidence_survive_restart(self):
        dataset, request = build_agent_demo()
        with tempfile.TemporaryDirectory() as directory:
            runtime = Path(directory)
            store = Store(runtime)
            try:
                store.import_dataset(dataset)
                invalid = {**request, 'agent_parameters': {'cooldown_steps': 0}}
                with self.assertRaises(ValidationError):
                    store.submit(invalid)
                self.assertEqual(store.jobs, {})
                job_id = store.submit(request)['job_id']
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    state = store.state(job_id)
                    if state['status'] in ('completed', 'failed'):
                        break
                    time.sleep(.01)
                self.assertEqual(state['status'], 'completed', state)
                result = store.result(job_id)
                self.assertEqual(set(state['outputs']), {'timeseries', 'graph', 'cohorts', 'opinions', 'agents', 'propagation', 'evaluation', 'bundle'})
                self.assertEqual(result['metadata']['agent_policy'], 'local_rules')
                self.assertFalse(result['metadata']['llm_used'])
                self.assertEqual(result['evaluation']['model'], 'posim_hotness_calibration_v1')
                self.assertFalse(result['evaluation']['hotness']['comparison']['reference_available'])
                self.assertIsNone(result['evaluation']['hotness']['comparison']['hotness_correlation_coefficient'])
                self.assertEqual(
                    result['evaluation']['hotness']['simulation']['stats']['total_activity'],
                    result['summary']['total_posts'],
                )
                self.assertEqual(len(result['agents']['items']), len(dataset['users']))
                self.assertEqual(len(result['propagation']['posts']), result['summary']['total_posts'])
                self.assertEqual(result['summary']['simulated_duration_minutes'], 360)
                self.assertEqual(result['summary']['final_freshness_factor'], .25)
                json.dumps(result, ensure_ascii=False, allow_nan=False)
            finally:
                store.executor.shutdown(wait=True)
            recovered = Store(runtime)
            try:
                self.assertEqual(recovered.result(job_id), result)
                self.assertEqual(recovered.state(job_id)['request']['agent_parameters'], AGENT_DEFAULTS)
            finally:
                recovered.executor.shutdown(wait=True)


if __name__ == '__main__':
    unittest.main()
