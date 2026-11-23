"""Natural-run contracts and cooperative Store cancellation, using a model double."""
import copy
import contextlib
import io
import json
from pathlib import Path
import tempfile
import threading
import sys
import time
import unittest
from unittest.mock import patch

from agent_model import run_agent_simulation
from contracts import OLLAMA_ENGINE, ValidationError, validate_simulation
from generate_qwen_demo_data import build_qwen_demo
from server import APIError, Store, write_json


def fixture():
    data, request = build_qwen_demo(population=24)
    users = data['users'][:3]
    data.update(dataset_id='natural-cancel-model-double', users=users,
                relations=[{'source_user_id': users[0]['user_id'], 'target_user_id': user['user_id'],
                            'activation_probability': 1.0} for user in users[1:]])
    for user in users: user['opinion'] = 0.0
    data['contents'][0]['stance'] = .6
    request.update(dataset_id=data['dataset_id'], steps=None, run_until_extinct=True, random_seed=0,
                   time_parameters={'step_minutes': 1, 'half_life_minutes': 43200})
    request['opinion_parameters'].update(confidence_threshold=2, convergence_rate=.5)
    request['llm_parameters']['max_calls'] = None
    return data, request


class BlockingModelDouble:
    def __init__(self, parameters):
        self.parameters = parameters
        self.entered, self.release = threading.Event(), threading.Event()
        self.calls = []

    def decide(self, context, rng):
        self.entered.set()
        if not self.release.wait(5): raise RuntimeError('model double was not released')
        memory = context['memories'][0]
        proposal = {'action': 'endorse', 'source_post_id': memory['post_id'],
                    'observation_id': memory['observation_id'], 'evidence_memory_ids': [memory['memory_id']],
                    'scheduled_step': None, 'reason': 'explicit offline model double',
                    '_publication_probability': None, 'decision_source': 'api', 'model_call_id': 'mock-1'}
        self.calls.append({'call_id': 'mock-1', 'user_id': context['user_id'], 'step': context['step'],
                           'request': {'model': self.parameters['model']},
                           'response': {'model': self.parameters['model'], 'message': {'content': '{}'}, 'done': True},
                           'elapsed_seconds': .01, 'decision': dict(proposal), 'error': None})
        return proposal

    def report(self):
        return {'provider': self.parameters['provider'], 'model': self.parameters['model'], 'model_digest': '',
                'prompt_version': 'yunnan-api-agent-2.0', 'endpoint': 'test-policy',
                'parameters': self.parameters, 'calls': self.calls,
                'summary': {'call_count': len(self.calls), 'prompt_tokens': 0, 'completion_tokens': 0,
                            'total_duration_seconds': .01 * len(self.calls)}}


def terminal(store, job_id):
    for _ in range(500):
        state = store.state(job_id)
        if state['status'] in ('completed', 'cancelled', 'failed'): return state
        time.sleep(.01)
    raise AssertionError('task did not reach a terminal state')


class NaturalContractTests(unittest.TestCase):
    def test_natural_mode_has_no_horizon_or_budget_and_rejects_ambiguous_steps(self):
        data, request = fixture()
        normalized = validate_simulation(request, data)
        self.assertIsNone(normalized['steps'])
        self.assertTrue(normalized['run_until_extinct'])
        self.assertIsNone(normalized['llm_parameters']['max_calls'])
        request.pop('steps')
        self.assertIsNone(validate_simulation(request, data)['steps'])
        for value in [1, 100, 101, True, '6']:
            with self.subTest(steps=value), self.assertRaises(ValidationError):
                validate_simulation({**request, 'steps': value}, data)
        for value in [None, 0, 1, 'true']:
            with self.subTest(flag=value), self.assertRaises(ValidationError):
                validate_simulation({**request, 'run_until_extinct': value}, data)
        for engine in ['ic_demo', 'ic_deffuant_demo']:
            body = {key: request[key] for key in ['dataset_id', 'content_id', 'publisher_ids']}
            with self.subTest(engine=engine), self.assertRaises(ValidationError):
                validate_simulation({**body, 'engine': engine, 'run_until_extinct': True}, data)

    def test_500_fixture_is_new_reproducible_network_and_fits_request_size(self):
        data, request = build_qwen_demo()
        again, repeated = build_qwen_demo()
        self.assertEqual((data, request), (again, repeated))
        self.assertEqual(len(data['users']), 500)
        self.assertEqual(len({user['user_id'] for user in data['users']}), 500)
        self.assertEqual(len({user['display_name'] for user in data['users']}), 500)
        self.assertEqual(len(data['relations']), 5065)
        self.assertEqual(data['dataset_id'], 'mixed-yunnan-zhaotong-wedding-qwen500-v1-20261031')
        self.assertEqual(data['provenance']['kind'], 'mixed')
        self.assertEqual(data['event']['event_id'], 'yunnan-zhaotong-wedding-invitation-20261031')
        self.assertEqual([item['content_id'] for item in data['contents']], ['content-001'])
        self.assertEqual(data['contents'][0]['stance'], 0.0)
        self.assertIn('正在核实', data['contents'][0]['text'])
        self.assertEqual(sorted(sum(user['cohort_id'] == cohort['cohort_id'] for user in data['users'])
                                for cohort in data['cohorts']), [33, 58, 75, 92, 108, 134])
        self.assertLess(len(json.dumps(data, ensure_ascii=False).encode()), 4 * 1024 * 1024)
        self.assertEqual(request['engine'], OLLAMA_ENGINE)
        self.assertEqual(request['steps'], 144)
        self.assertFalse(request['run_until_extinct'])
        self.assertEqual(request['time_parameters']['duration_minutes'], 4320)
        root = Path(__file__).resolve().parents[1]
        self.assertEqual(json.loads((root / 'data/sample_qwen_dataset.json').read_text()), data)
        self.assertEqual(json.loads((root / 'data/sample_qwen_simulation.json').read_text()), request)


class NaturalStoreTests(unittest.TestCase):
    def test_running_cancel_preserves_round_updates_partial_paths_and_restart(self):
        data, request = fixture()
        provider = BlockingModelDouble(request['llm_parameters'])
        def simulate(dataset, normalized, progress, *, decision_callback=None, should_cancel=None, policy=None):
            return run_agent_simulation(dataset, normalized, progress, policy=provider, should_cancel=should_cancel)
        with tempfile.TemporaryDirectory() as folder:
            runtime = Path(folder)
            store = Store(runtime)
            try:
                store.import_dataset(data)
                with patch('server.run_simulation', side_effect=simulate):
                    job_id = store.submit(request, api_key='sk-natural-test')['job_id']
                    self.assertTrue(provider.entered.wait(2))
                    self.assertEqual(store.cancel(job_id)['status'], 'cancelling')
                    self.assertEqual(store.cancel(job_id)['status'], 'cancelling')
                    with self.assertRaises(APIError) as caught: store.submit(request, api_key='sk-natural-test')
                    self.assertEqual(caught.exception.code, 'model_api_busy')
                    provider.release.set()
                    state = terminal(store, job_id)
                self.assertEqual(state['status'], 'cancelled', state)
                result = store.result(job_id)
                self.assertTrue(result['metadata']['partial_result'])
                self.assertEqual(result['summary']['finished_reason'], 'cancelled')
                self.assertEqual(result['summary']['steps_completed'], 1)
                self.assertIsNone(state['progress']['total_steps'])
                self.assertEqual(len(provider.calls), 1)
                targets = {user['user_id'] for user in data['users'][1:]}
                self.assertTrue(all(row['final_opinion'] == .3 for row in result['opinions']['items'] if row['user_id'] in targets))
                self.assertEqual(result['summary']['simulated_contacts'], 2)
                self.assertFalse(store.cancel(job_id)['cancel_requested'])
            finally:
                provider.release.set(); store.executor.shutdown(wait=True)
            recovered = Store(runtime)
            try: self.assertEqual(recovered.result(job_id), result)
            finally: recovered.executor.shutdown(wait=True)

    def test_shutdown_cancels_before_first_round_without_a_model_call(self):
        data, request = fixture()
        entered, release = threading.Event(), threading.Event()
        provider = BlockingModelDouble(request['llm_parameters'])
        def simulate(dataset, normalized, progress, *, decision_callback=None, should_cancel=None, policy=None):
            entered.set(); release.wait(5)
            return run_agent_simulation(dataset, normalized, progress, policy=provider, should_cancel=should_cancel)
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder))
            try:
                store.import_dataset(data)
                with patch('server.run_simulation', side_effect=simulate):
                    job_id = store.submit(request, api_key='sk-natural-test')['job_id']
                    self.assertTrue(entered.wait(2)); store.begin_shutdown()
                    with self.assertRaises(APIError) as caught: store.submit(request, api_key='sk-natural-test')
                    self.assertEqual(caught.exception.code, 'service_stopping')
                    release.set(); state = terminal(store, job_id)
                self.assertEqual(state['status'], 'cancelled', state)
                result = store.result(job_id)
                self.assertEqual(result['summary']['steps_completed'], 0)
                self.assertEqual(len(result['timeseries']['items']), 1)
                self.assertIsNone(result['summary']['peak_step'])
                self.assertEqual(provider.calls, [])
            finally:
                release.set(); provider.release.set(); store.executor.shutdown(wait=True)

    def test_service_restart_marks_cancelling_task_failed_without_losing_audit(self):
        with tempfile.TemporaryDirectory() as folder:
            runtime, job_id = Path(folder), 'a' * 32
            write_json(runtime / 'jobs' / job_id / 'state.json', {'job_id': job_id, 'status': 'cancelling'})
            record = runtime / 'jobs' / job_id / 'llm_calls/000001.json'
            write_json(record, {'mock': True})
            store = Store(runtime)
            try:
                self.assertEqual(store.state(job_id)['error']['code'], 'service_restarted')
                self.assertTrue(record.exists())
            finally: store.executor.shutdown(wait=True)


@unittest.skipIf(sys.platform == 'win32', 'the launcher uses POSIX file locking')
class DrainingLauncherTests(unittest.TestCase):
    def test_start_and_stop_report_draining_without_spawning_or_signalling(self):
        import launcher
        with patch('launcher.read_state', return_value={'stopping': True}), \
             patch('launcher.owned_health', return_value=True), \
             patch('launcher.subprocess.Popen') as spawn, \
             patch('launcher.os.kill') as kill, \
             patch('launcher.webbrowser.open') as browser, \
             contextlib.redirect_stdout(io.StringIO()) as output:
            launcher.start()
            launcher.stop()
            spawn.assert_not_called(); kill.assert_not_called(); browser.assert_not_called()
            self.assertIn('当前模型调用', output.getvalue())


if __name__ == '__main__': unittest.main()
