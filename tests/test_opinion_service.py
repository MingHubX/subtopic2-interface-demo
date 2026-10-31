"""Opinion contracts and persisted task integration, without a listening port."""

import copy
import json
from pathlib import Path
import tempfile
import time
import unittest

from contracts import OPINION_DEFAULTS, ValidationError, validate_dataset, validate_simulation
from model import run_simulation
from server import Store, read_json
from capabilities import service_capabilities

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    return json.loads((ROOT / 'data' / name).read_text(encoding='utf-8'))


class OpinionContractTests(unittest.TestCase):
    def setUp(self):
        self.data = load('sample_opinion_dataset.json')
        self.request = load('sample_opinion_simulation.json')

    def test_optional_scores_are_preserved_and_defaults_are_reproducible(self):
        data = validate_dataset(self.data)
        self.assertEqual(data['users'][0]['opinion'], self.data['users'][0]['opinion'])
        self.assertEqual(data['contents'][0]['stance'], 0.8)
        request = {k: v for k, v in self.request.items() if k != 'opinion_parameters'}
        normalized = validate_simulation(request, data)
        self.assertEqual(normalized['opinion_parameters'], OPINION_DEFAULTS)
        normalized['opinion_parameters']['convergence_rate'] = 0
        self.assertEqual(validate_simulation(request, data)['opinion_parameters']['convergence_rate'], 0.25)

    def test_opinion_engine_requires_explicit_scores_only_for_selected_content(self):
        missing = copy.deepcopy(self.data)
        del missing['users'][0]['opinion']
        with self.assertRaises(ValidationError) as caught:
            validate_simulation(self.request, validate_dataset(missing))
        self.assertEqual(caught.exception.field, 'dataset.users[0].opinion')
        missing = copy.deepcopy(self.data)
        del missing['contents'][0]['stance']
        with self.assertRaises(ValidationError):
            validate_simulation(self.request, validate_dataset(missing))
        other = copy.deepcopy(missing['contents'][0])
        other['content_id'] = 'unselected'
        self.data['contents'].append(other)
        validate_simulation(self.request, validate_dataset(self.data))

    def test_invalid_scores_and_parameters_are_rejected_before_simulation(self):
        for value in [True, False, '0.2', None, -1.01, 1.01, float('nan'), float('inf'), 10**400]:
            for section, field in [('users', 'opinion'), ('contents', 'stance')]:
                with self.subTest(section=section, value=str(value)[:20]):
                    data = copy.deepcopy(self.data)
                    data[section][0][field] = value
                    with self.assertRaises(ValidationError):
                        validate_dataset(data)
        for key in OPINION_DEFAULTS:
            maximum = 2 if key == 'confidence_threshold' else 1
            for value in [True, None, '0.2', -0.01, maximum + 0.01, float('nan'), float('inf'), 10**400]:
                with self.subTest(parameter=key, value=str(value)[:20]):
                    request = copy.deepcopy(self.request)
                    request['opinion_parameters'][key] = value
                    with self.assertRaises(ValidationError):
                        validate_simulation(request, self.data)
        for parameters in [None, [], {'unknown': 1}]:
            with self.subTest(parameters=parameters), self.assertRaises(ValidationError):
                validate_simulation({**self.request, 'opinion_parameters': parameters}, self.data)

    def test_legacy_engine_ignores_scores_but_never_silently_ignores_opinion_parameters(self):
        legacy_data = load('sample_dataset.json')
        request = load('sample_simulation.json')
        scored = copy.deepcopy(legacy_data)
        for user in scored['users']:
            user['opinion'] = 0.8
        scored['contents'][0]['stance'] = -0.8
        before, after = run_simulation(legacy_data, request), run_simulation(scored, request)
        for section in ['summary', 'timeseries', 'graph', 'cohorts']:
            self.assertEqual(before[section], after[section])
        self.assertNotIn('opinions', after)
        with self.assertRaises(ValidationError):
            validate_simulation({**request, 'opinion_parameters': {}}, legacy_data)


class OpinionServiceTests(unittest.TestCase):
    def test_opinion_result_and_normalized_parameters_survive_restart(self):
        data, request = load('sample_opinion_dataset.json'), load('sample_opinion_simulation.json')
        request.pop('opinion_parameters')
        with tempfile.TemporaryDirectory() as folder:
            runtime = Path(folder)
            store = Store(runtime)
            try:
                store.import_dataset(data)
                bad = copy.deepcopy(request)
                bad['opinion_parameters'] = {'convergence_rate': -1}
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
                self.assertTrue(result['metadata']['opinion_effect_modeled'])
                self.assertEqual(result['opinions']['parameters'], OPINION_DEFAULTS)
                self.assertEqual(len(result['opinions']['items']), len(data['users']))
                self.assertEqual(len(result['opinions']['timeseries']), request['steps'] + 1)
                self.assertTrue(state['outputs']['opinions'].endswith('/opinions'))
                self.assertEqual(read_json(runtime / 'jobs' / job_id / 'request.json')['opinion_parameters'], OPINION_DEFAULTS)
                json.dumps(result, ensure_ascii=False, allow_nan=False)
            finally:
                store.executor.shutdown(wait=True)
            recovered = Store(runtime)
            try:
                self.assertEqual(recovered.result(job_id), result)
                self.assertEqual(recovered.state(job_id)['status'], 'completed')
            finally:
                recovered.executor.shutdown(wait=True)

    def test_capabilities_distinguish_default_engine_from_attitude_engine(self):
        capabilities = service_capabilities()
        self.assertEqual(capabilities['engine'], 'ic_demo')
        self.assertFalse(capabilities['modeled_features']['content_effect'])
        engines = {item['engine']: item for item in capabilities['available_engines']}
        self.assertFalse(engines['ic_demo']['modeled_features']['opinion_dynamics'])
        self.assertTrue(engines['ic_deffuant_demo']['modeled_features']['opinion_dynamics'])
        self.assertIn('users[].opinion', engines['ic_deffuant_demo']['required_inputs'])


if __name__ == '__main__':
    unittest.main()
