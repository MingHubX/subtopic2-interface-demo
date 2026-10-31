"""Time configuration and persisted API task integration, without open ports."""

import copy
import json
from pathlib import Path
import tempfile
import time
import unittest

from contracts import TIME_DEFAULTS, ValidationError, validate_simulation
from model import run_simulation
from server import Store, read_json

ROOT = Path(__file__).resolve().parents[1]


def sample():
    dataset = json.loads((ROOT / 'data/sample_opinion_dataset.json').read_text(encoding='utf-8'))
    request = json.loads((ROOT / 'data/sample_opinion_simulation.json').read_text(encoding='utf-8'))
    return dataset, request


class TimeContractTests(unittest.TestCase):
    def test_partial_parameters_receive_independent_defaults(self):
        dataset, request = sample()
        normalized = validate_simulation({**request, 'time_parameters': {}}, dataset)
        self.assertEqual(normalized['time_parameters'], TIME_DEFAULTS)
        normalized['time_parameters']['step_minutes'] = 1
        again = validate_simulation({**request, 'time_parameters': {'half_life_minutes': 60}}, dataset)
        self.assertEqual(again['time_parameters'], {'step_minutes': 30.0, 'half_life_minutes': 60.0})
        self.assertEqual(TIME_DEFAULTS['step_minutes'], 30)

    def test_omitted_time_configuration_preserves_legacy_request_semantics(self):
        dataset, request = sample()
        request.pop('time_parameters', None)
        normalized = validate_simulation(request, dataset)
        self.assertNotIn('time_parameters', normalized)
        result = run_simulation(dataset, normalized)
        self.assertNotIn('elapsed_time_unit', result['timeseries'])
        self.assertNotIn('elapsed_minutes', result['timeseries']['items'][0])
        self.assertNotIn('simulated_duration_minutes', result['summary'])

    def test_invalid_time_values_are_rejected_before_model_execution(self):
        dataset, request = sample()
        for name, maximum in [('step_minutes', 1440), ('half_life_minutes', 43200)]:
            for value in [True, False, None, '30', 0, -1, 0.99, maximum + 0.01,
                          float('nan'), float('inf'), 10**400]:
                with self.subTest(name=name, value=str(value)[:20]), self.assertRaises(ValidationError) as caught:
                    validate_simulation({**request, 'time_parameters': {name: value}}, dataset)
                self.assertIn(name, caught.exception.field)
        for value in [None, [], {'unknown': 1}]:
            with self.subTest(configuration=value), self.assertRaises(ValidationError):
                validate_simulation({**request, 'time_parameters': value}, dataset)

    def test_historical_ic_does_not_silently_accept_time_parameters(self):
        dataset, request = sample()
        request['engine'] = 'ic_demo'
        request.pop('opinion_parameters')
        with self.assertRaises(ValidationError) as caught:
            validate_simulation(request, dataset)
        self.assertEqual(caught.exception.field, 'simulation.time_parameters')

    def test_fractional_minutes_and_boundaries_remain_explicit(self):
        dataset, request = sample()
        for parameters in [{'step_minutes': 1, 'half_life_minutes': 1},
                           {'step_minutes': 1440, 'half_life_minutes': 43200},
                           {'step_minutes': 1.5, 'half_life_minutes': 7.5}]:
            with self.subTest(parameters=parameters):
                self.assertEqual(validate_simulation({**request, 'time_parameters': parameters}, dataset)['time_parameters'], parameters)


class TimeServiceTests(unittest.TestCase):
    def test_time_request_results_and_metadata_survive_service_restart(self):
        dataset, request = sample()
        request['time_parameters'] = {'step_minutes': 30, 'half_life_minutes': 180}
        with tempfile.TemporaryDirectory() as folder:
            runtime = Path(folder)
            store = Store(runtime)
            try:
                store.import_dataset(dataset)
                bad = copy.deepcopy(request)
                bad['time_parameters']['half_life_minutes'] = 0
                with self.assertRaises(ValidationError):
                    store.submit(bad)
                self.assertEqual(store.jobs, {})
                job_id = store.submit(request)['job_id']
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    state = store.state(job_id)
                    if state['status'] in ('completed', 'failed'):
                        break
                    time.sleep(0.01)
                self.assertEqual(state['status'], 'completed', state)
                result = store.result(job_id)
                self.assertTrue(state['metadata']['time_decay_modeled'])
                self.assertEqual(result['metadata']['time_parameters'], TIME_DEFAULTS)
                self.assertEqual(result['summary']['simulated_duration_minutes'], 360)
                self.assertEqual(result['summary']['final_freshness_factor'], 0.25)
                self.assertEqual(result['timeseries']['items'][6]['elapsed_minutes'], 180)
                self.assertEqual(result['timeseries']['items'][6]['freshness_factor'], 0.5)
                saved = read_json(runtime / 'jobs' / job_id / 'request.json')
                self.assertEqual(saved['time_parameters'], TIME_DEFAULTS)
                json.dumps(result, ensure_ascii=False, allow_nan=False)
            finally:
                store.executor.shutdown(wait=True)
            recovered = Store(runtime)
            try:
                self.assertEqual(recovered.result(job_id), result)
                self.assertEqual(recovered.state(job_id)['request']['time_parameters'], TIME_DEFAULTS)
            finally:
                recovered.executor.shutdown(wait=True)


if __name__ == '__main__':
    unittest.main()
