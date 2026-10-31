"""History access uses saved inputs and never submits a simulation."""
import copy
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from server import APIError, Store, write_json

ROOT = Path(__file__).resolve().parents[1]


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.runtime = Path(self.temp.name)
        self.store = Store(self.runtime)
        self.dataset = json.loads((ROOT / 'data/sample_dataset.json').read_text())
        self.request = json.loads((ROOT / 'data/sample_simulation.json').read_text())

    def tearDown(self):
        self.store.executor.shutdown(wait=True)
        self.temp.cleanup()

    def test_empty_history_and_unknown_snapshot_do_not_start_work(self):
        with patch('server.run_simulation') as run:
            self.assertEqual(self.store.history(), {'items': [], 'total': 0})
            for job in ['f' * 32, '../datasets', 1]:
                with self.subTest(job=job), self.assertRaises(APIError) as caught:
                    self.store.job_dataset(job)
                self.assertEqual(caught.exception.status, 404)
            run.assert_not_called()

    def test_history_is_sorted_and_returned_data_cannot_mutate_saved_state(self):
        for index, status in enumerate(['failed', 'completed', 'cancelled']):
            job = str(index + 1) * 32
            self.store.jobs[job] = {
                'status': status, 'created_at': f'2026-10-31T12:0{index}:00+00:00',
                'request': {**self.request, 'scenario_name': f'方案{index}'},
                'summary': {'total_activated_users': index}, 'error': None,
            }
        with patch('server.run_simulation') as run:
            history = self.store.history()
            self.assertEqual(history['total'], 3)
            self.assertEqual([item['status'] for item in history['items']], ['cancelled', 'completed', 'failed'])
            self.assertEqual(history['items'][1]['scenario_name'], '方案1')
            history['items'][1]['summary']['total_activated_users'] = 999
            self.assertEqual(self.store.jobs['2' * 32]['summary']['total_activated_users'], 1)
            self.assertNotIn('llm_progress', history['items'][1])
            run.assert_not_called()

    def test_completed_result_and_snapshot_stay_readable_without_global_dataset(self):
        self.store.import_dataset(self.dataset)
        job = self.store.submit(self.request)['job_id']
        for _ in range(500):
            state = self.store.state(job)
            if state['status'] in ('completed', 'failed'):
                break
            time.sleep(.01)
        self.assertEqual(state['status'], 'completed')
        snapshot = self.store.job_dataset(job)
        result = self.store.result(job)
        self.store.dataset_path(self.dataset['dataset_id']).unlink()
        with patch('server.run_simulation') as run:
            self.assertEqual(self.store.job_dataset(job), snapshot)
            self.assertEqual(self.store.result(job), result)
            self.assertEqual(self.store.history()['items'][0]['job_id'], job)
            run.assert_not_called()
        self.store.executor.shutdown(wait=True)
        self.store = Store(self.runtime)
        self.assertEqual(self.store.job_dataset(job), snapshot)
        self.assertEqual(self.store.history()['items'][0]['status'], 'completed')

    def test_failed_task_snapshot_is_readable_but_missing_snapshot_is_explicit(self):
        job = 'a' * 32
        self.store.jobs[job] = {'job_id': job, 'status': 'failed', 'request': self.request,
                                'error': {'code': 'example', 'message': 'synthetic test'}}
        with self.assertRaises(APIError) as caught:
            self.store.job_dataset(job)
        self.assertEqual(caught.exception.code, 'job_dataset_not_found')
        write_json(self.runtime / 'jobs' / job / 'dataset.json', copy.deepcopy(self.dataset))
        self.assertEqual(self.store.job_dataset(job)['dataset_id'], self.dataset['dataset_id'])


if __name__ == '__main__':
    unittest.main()
