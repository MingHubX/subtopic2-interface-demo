"""External API contracts, data and Store integration; every provider is mocked."""
import copy
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from contracts import API_PROVIDERS, OLLAMA_ENGINE, ValidationError, validate_simulation
from generate_agent_demo_data import build_agent_demo
from generate_qwen_demo_data import build_qwen_demo
from server import APIError, Store

ROOT = Path(__file__).resolve().parents[1]
KEY = 'sk-only-in-this-run-not-in-files'
BASE_LLM = {'provider': 'deepseek', 'model': 'deepseek-flash'}


class APIContractTests(unittest.TestCase):
    def test_external_provider_and_model_are_required(self):
        data, request = build_qwen_demo(population=24)
        normalized = validate_simulation({**request, 'llm_parameters': BASE_LLM}, data)
        self.assertEqual(normalized['llm_parameters']['provider'], 'deepseek')
        self.assertEqual(normalized['llm_parameters']['model'], 'deepseek-flash')
        self.assertEqual(normalized['llm_parameters']['max_calls'], 80)
        normalized['llm_parameters']['max_calls'] = 1
        self.assertEqual(validate_simulation({**request, 'llm_parameters': BASE_LLM}, data)['llm_parameters']['max_calls'], 80)
        for config in ({}, {'provider': 'deepseek'}, {'model': 'deepseek-flash'},
                       {'provider': 'ollama', 'model': 'legacy-local-model'},
                       {'provider': 'other', 'model': 'model'},
                       {'provider': 'openai', 'model': 'bad model'}):
            with self.subTest(config=config), self.assertRaises(ValidationError):
                validate_simulation({**request, 'llm_parameters': config}, data)

    def test_invalid_numbers_and_unknown_fields_are_rejected(self):
        data, request = build_qwen_demo(population=24)
        for name, low, high in [('max_calls', 1, 500), ('timeout_seconds', 5, 180), ('max_output_tokens', 128, 1024)]:
            for value in [True, False, '10', float(low), low - 1, high + 1, 10**400] + ([] if name == 'max_calls' else [None]):
                with self.subTest(name=name, value=str(value)[:20]), self.assertRaises(ValidationError) as caught:
                    validate_simulation({**request, 'llm_parameters': {**BASE_LLM, name: value}}, data)
                self.assertEqual(caught.exception.field, 'simulation.llm_parameters.' + name)
        for value in [True, None, -0.1, 1.1, float('nan'), float('inf')]:
            with self.subTest(temperature=value), self.assertRaises(ValidationError):
                validate_simulation({**request, 'llm_parameters': {**BASE_LLM, 'temperature': value}}, data)
        for parameters in [None, [], {'endpoint': 'https://example.com'}, {'api_key': 'unused'}]:
            with self.subTest(parameters=parameters), self.assertRaises(ValidationError):
                validate_simulation({**request, 'llm_parameters': parameters}, data)

    def test_supported_api_providers_validate_without_accepting_keys_in_body(self):
        data, request = build_qwen_demo(population=24)
        for provider, model in [('openai', 'gpt-4o-mini'), ('deepseek', 'deepseek-flash'), ('qwen', 'qwen-plus')]:
            with self.subTest(provider=provider):
                normalized = validate_simulation({**request, 'llm_parameters': {'provider': provider, 'model': model}}, data)
                self.assertEqual(normalized['llm_parameters']['provider'], provider)
                self.assertEqual(normalized['llm_parameters']['model'], model)
                self.assertNotIn('api_key', normalized['llm_parameters'])
        for config in ({'provider': 'other', 'model': 'model'}, {'provider': 'openai'},
                       {'provider': 'qwen', 'model': 'bad model'},
                       {'provider': 'deepseek', 'model': 'deepseek-flash', 'api_key': 'secret'}):
            with self.subTest(config=config), self.assertRaises(ValidationError):
                validate_simulation({**request, 'llm_parameters': config}, data)

    def test_old_engines_do_not_accept_or_acquire_llm_parameters(self):
        data, request = build_qwen_demo(population=24)
        for engine in ['ic_demo', 'ic_deffuant_demo', 'local_agent_demo']:
            body = {key: request[key] for key in ('dataset_id', 'content_id', 'publisher_ids')}
            body.update(engine=engine, llm_parameters={})
            with self.subTest(engine=engine), self.assertRaises(ValidationError) as caught:
                validate_simulation(body, data)
            self.assertEqual(caught.exception.field, 'simulation.llm_parameters')
            body.pop('llm_parameters')
            self.assertNotIn('llm_parameters', validate_simulation(body, data))


class APIFixtureTests(unittest.TestCase):
    def test_reproducible_induced_subgraph_preserves_source_edges(self):
        data, request = build_qwen_demo(population=24)
        source, _ = build_agent_demo()
        self.assertEqual((data, request), build_qwen_demo(population=24))
        for name, value in [('sample_qwen24_dataset.json', data), ('sample_qwen24_simulation.json', request)]:
            self.assertEqual(json.loads((ROOT / 'data' / name).read_text()), value)
        self.assertEqual(len(data['users']), 24)
        self.assertEqual(len(data['cohorts']), 6)
        self.assertTrue(all(sum(u['cohort_id'] == c['cohort_id'] for u in data['users']) == 4 for c in data['cohorts']))
        ids = {u['user_id'] for u in data['users']}
        self.assertEqual(data['relations'], [edge for edge in source['relations'] if edge['source_user_id'] in ids and edge['target_user_id'] in ids])
        self.assertNotEqual(data['dataset_id'], source['dataset_id'])
        self.assertEqual(len(source['users']), 240)
        self.assertEqual(request['engine'], OLLAMA_ENGINE)
        self.assertIn(request['llm_parameters']['provider'], API_PROVIDERS)


class APIStoreTests(unittest.TestCase):
    def test_failure_keeps_audit_and_progress_without_rule_fallback(self):
        from api_policy import APIPolicyError
        data, request = build_qwen_demo(population=24)
        record = {'call_id': 'mock-call', 'user_id': 'u001', 'step': 1,
                  'request': {'model': 'deepseek-flash'}, 'response': None,
                  'elapsed_seconds': .01, 'decision': None,
                  'error': {'code': 'api_unavailable', 'message': 'mock failure'}}
        def failed(dataset, normalized, progress, *, decision_callback, should_cancel=None, policy=None):
            decision_callback({'completed_calls': 1, 'max_calls': 80, 'active_user_id': 'u001',
                               'model': 'deepseek-flash', 'status': 'failed', 'last_call_seconds': .01,
                               'audit_record': copy.deepcopy(record)})
            raise APIPolicyError('api_unavailable', '外部模型 API 不可用（mock）')
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory))
            try:
                store.import_dataset(data)
                with patch('server.run_simulation', side_effect=failed) as run:
                    job_id = store.submit(request, api_key=KEY)['job_id']
                    for _ in range(300):
                        state = store.state(job_id)
                        if state['status'] == 'failed': break
                        time.sleep(.01)
                    self.assertEqual(state['status'], 'failed', state)
                    self.assertEqual(state['error']['code'], 'api_unavailable')
                    self.assertEqual(state['llm_progress']['completed_calls'], 1)
                    self.assertTrue(state['metadata']['llm_attempted'])
                    self.assertFalse(state['metadata']['llm_used'])
                    self.assertNotIn('audit_record', state['llm_progress'])
                    self.assertEqual(run.call_count, 1)
                saved = json.loads((Path(directory) / 'jobs' / job_id / 'llm_calls/000001.json').read_text())
                self.assertEqual(saved, record)
                with self.assertRaises(APIError) as caught: store.result(job_id)
                self.assertEqual(caught.exception.code, 'result_not_ready')
                self.assertIn('llm', state['outputs'])
            finally:
                store.executor.shutdown(wait=True)

    def test_api_key_is_only_used_in_worker_memory_and_never_persisted(self):
        data, request = build_qwen_demo(population=24)
        body = {**request, 'llm_parameters': {'provider': 'deepseek', 'model': 'deepseek-flash'}}
        captured = []
        def fake_run(dataset, normalized, progress, *, decision_callback, should_cancel, policy):
            captured.append(policy)
            self.assertEqual(policy._api_key, KEY)
            self.assertEqual(normalized['llm_parameters']['provider'], 'deepseek')
            result = {'summary': {'finished_reason': 'horizon_reached', 'steps_completed': normalized['steps']},
                      'metadata': {'engine': normalized['engine'], 'llm_provider': policy.provider,
                                   'llm_model': policy.model}}
            return result
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory))
            try:
                store.import_dataset(data)
                with patch('server.run_simulation', side_effect=fake_run):
                    with self.assertRaises(APIError) as caught:
                        store.submit(body)
                    self.assertEqual(caught.exception.code, 'api_key_required')
                    with self.assertRaises(ValidationError):
                        store.submit({**body, 'llm_parameters': {**body['llm_parameters'], 'api_key': KEY}})
                    job_id = store.submit(body, api_key=KEY)['job_id']
                    for _ in range(300):
                        state = store.state(job_id)
                        if state['status'] in ('completed', 'failed'): break
                        time.sleep(.01)
                self.assertEqual(state['status'], 'completed', state)
                self.assertEqual(state['metadata']['llm_provider'], 'deepseek')
                self.assertEqual(state['llm_progress']['model'], 'deepseek-flash')
                self.assertNotIn(KEY, json.dumps(store.state(job_id), ensure_ascii=False))
                self.assertNotIn(KEY, json.dumps(store.result(job_id), ensure_ascii=False))
                for saved in (Path(directory) / 'jobs' / job_id).rglob('*.json'):
                    self.assertNotIn(KEY, saved.read_text(), saved.name)
            finally:
                store.executor.shutdown(wait=True)
        self.assertEqual(len(captured), 1)

    def test_only_one_active_api_job_is_admitted(self):
        data, request = build_qwen_demo(population=24)
        entered, release = threading.Event(), threading.Event()
        def held(*args, **kwargs):
            from api_policy import APIPolicyError
            entered.set(); release.wait(5)
            raise APIPolicyError('mock_finished', 'mock task finished')
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory))
            try:
                store.import_dataset(data)
                with patch('server.run_simulation', side_effect=held):
                    store.submit(request, api_key=KEY)
                    self.assertTrue(entered.wait(2))
                    with self.assertRaises(APIError) as caught: store.submit(request, api_key=KEY)
                    self.assertEqual(caught.exception.code, 'model_api_busy')
                    self.assertEqual(caught.exception.status, 429)
                    self.assertEqual(len(store.jobs), 1)
                    release.set(); store.executor.shutdown(wait=True)
            finally:
                release.set(); store.executor.shutdown(wait=True)


if __name__ == '__main__':
    unittest.main()
