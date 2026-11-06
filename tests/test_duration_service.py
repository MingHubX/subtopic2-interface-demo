"""Persisted finite-time tasks and cancellation through the service Store."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent_model import run_agent_simulation
from server import Store
from test_agent_model import fixture
from test_duration_model import duration_request
from test_natural_service import BlockingModelDouble, terminal


class DurationStoreTests(unittest.TestCase):
    def test_three_day_request_runs_and_survives_service_reload(self):
        data = fixture(edges=[])
        body = duration_request(data)
        with tempfile.TemporaryDirectory() as folder:
            runtime = Path(folder)
            store = Store(runtime)
            try:
                store.import_dataset(data)
                job_id = store.submit(body)['job_id']
                state = terminal(store, job_id)
                self.assertEqual(state['status'], 'completed', state)
                self.assertEqual(state['progress'], {'completed_steps': 144, 'total_steps': 144})
                self.assertEqual(state['request']['steps'], 144)
                self.assertEqual(state['request']['time_parameters']['duration_minutes'], 4320)
                result = store.result(job_id)
                self.assertEqual(result['summary']['simulated_duration_minutes'], 4320)
                self.assertEqual(result['summary']['finished_reason'], 'horizon_reached')
                self.assertEqual(result['metadata']['stopping_reason'], 'time_horizon_reached')
                self.assertEqual(result['timeseries']['items'][-1]['elapsed_minutes'], 4320)
            finally:
                store.executor.shutdown(wait=True)
            recovered = Store(runtime)
            try:
                self.assertEqual(recovered.result(job_id), result)
                self.assertEqual(recovered.state(job_id)['request'], state['request'])
            finally:
                recovered.executor.shutdown(wait=True)

    def test_cancel_timed_api_task_preserves_original_horizon_and_partial_result(self):
        data = fixture()
        body = duration_request(data)
        body['engine'] = 'ollama_agent_demo'
        body['llm_parameters'] = {'provider': 'deepseek', 'model': 'deepseek-flash',
                                  'max_calls': 80, 'timeout_seconds': 60,
                                  'temperature': 0.2, 'max_output_tokens': 384}
        provider = BlockingModelDouble(body['llm_parameters'])
        def simulate(dataset, normalized, progress, *, decision_callback=None, should_cancel=None, policy=None):
            return run_agent_simulation(dataset, normalized, progress, policy=provider, should_cancel=should_cancel)
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder))
            try:
                store.import_dataset(data)
                with patch('server.run_simulation', side_effect=simulate):
                    job_id = store.submit(body, api_key='sk-duration-test')['job_id']
                    self.assertTrue(provider.entered.wait(2))
                    self.assertEqual(store.cancel(job_id)['status'], 'cancelling')
                    provider.release.set()
                    state = terminal(store, job_id)
                self.assertEqual(state['status'], 'cancelled', state)
                self.assertEqual(state['progress']['total_steps'], 144)
                result = store.result(job_id)
                self.assertEqual(result['summary']['requested_duration_minutes'], 4320)
                self.assertEqual(result['summary']['simulated_duration_minutes'], 30)
                self.assertEqual(result['summary']['finished_reason'], 'cancelled')
                self.assertEqual(result['metadata']['stopping_reason'], 'user_cancelled')
                self.assertTrue(result['metadata']['partial_result'])
                self.assertEqual(len(provider.calls), 1)
            finally:
                provider.release.set()
                store.executor.shutdown(wait=True)


if __name__ == '__main__':
    unittest.main()
