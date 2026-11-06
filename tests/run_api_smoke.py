#!/usr/bin/env python3
"""Explicit real external-model acceptance; never invoked by offline unittest discovery."""

import argparse
import json
import os
from pathlib import Path
import time
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', default='http://127.0.0.1:8765')
    parser.add_argument('--timeout', type=float, default=1200)
    parser.add_argument('--api-key', default=os.environ.get('DEMO_MODEL_API_KEY', ''))
    args = parser.parse_args()
    parsed = urlsplit(args.base_url)
    if parsed.scheme != 'http' or parsed.hostname != '127.0.0.1':
        parser.error('只允许明确的本机演示服务地址')
    base = args.base_url.rstrip('/')
    if not args.api_key:
        parser.error('请传 --api-key 或设置 DEMO_MODEL_API_KEY；本机 Ollama 调用已移除')

    def api(path, body=None, key=None):
        data = None if body is None else json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
        headers = {'Content-Type': 'application/json'}
        if key:
            headers['X-Model-Api-Key'] = key
        with urlopen(Request(base + path, data=data, headers=headers), timeout=20) as response:
            return json.load(response)

    # Deliberately keep live acceptance small; the product fixture is now 500
    # users with no global horizon and must not be launched by a smoke check.
    dataset = json.loads((ROOT / 'data/sample_qwen24_dataset.json').read_text())
    request = json.loads((ROOT / 'data/sample_qwen24_simulation.json').read_text())
    api('/api/v1/datasets', dataset)
    submitted = api('/api/v1/simulations', request, key=args.api_key)
    print('Real external model task:', submitted['job_id'], flush=True)
    deadline = time.monotonic() + args.timeout
    previous = None
    while time.monotonic() < deadline:
        state = api(submitted['status_url'])
        progress = state.get('llm_progress', {})
        current = (state['status'], progress.get('completed_calls'), progress.get('active_user_id'))
        if current != previous:
            print('Progress:', current, flush=True)
            previous = current
        if state['status'] in ('completed', 'failed'):
            break
        time.sleep(1)
    assert state['status'] == 'completed', state.get('error') or state
    bundle = api(submitted['status_url'] + '/bundle')
    report = bundle['llm']
    assert report['provider'] == request['llm_parameters']['provider']
    assert report['model'] == request['llm_parameters']['model'] and report['summary']['call_count'] > 0
    assert bundle['metadata']['llm_used'] and bundle['agents']['policy'] == 'compatible_api'
    calls = {row['call_id']: row for row in report['calls']}
    successful = [row for row in report['calls'] if row['error'] is None]
    assert successful and all(row['response']['model'] == request['llm_parameters']['model'] and row['response']['done'] for row in successful)
    observations = {row['observation_id']: row for row in bundle['propagation']['observations']}
    memories = {row['memory_id']: row for row in observations.values()}
    posts = {row['post_id']: row for row in bundle['propagation']['posts']}
    for post in posts.values():
        if post['parent_post_id'] is None:
            continue
        parent = posts[post['parent_post_id']]
        observed = observations[post['source_observation_id']]
        assert observed['target_user_id'] == post['author_id'] and observed['post_id'] == parent['post_id']
        assert parent['step'] < observed['step'] <= post['step']
    for decision in bundle['agents']['decisions']:
        assert all(memories[mid]['target_user_id'] == decision['user_id'] and
                   memories[mid]['step'] <= decision['step'] for mid in decision['evidence_memory_ids'])
        if decision['decision_source'] == 'api':
            assert calls[decision['model_call_id']]['error'] is None
    for edge in bundle['graph']['edges']:
        assert edge['probability'] is None and edge['action_probability'] is None
        assert edge['probability_kind'] == 'not_estimated'
    output = ROOT / 'output/api_validation' / submitted['job_id']
    output.mkdir(parents=True, exist_ok=True)
    (output / 'bundle.json').write_text(json.dumps(bundle, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    evidence = {'status': 'pass', 'job_id': submitted['job_id'], 'provider': report['provider'],
                'model': report['model'], 'model_digest': report['model_digest'], 'users': len(dataset['users']),
                'steps': request['steps'], 'calls': report['summary']['call_count'],
                'successful_calls': len(successful), 'summary': bundle['summary'],
                'token_usage': report['summary'], 'real_inference': True}
    (output / 'validation.json').write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + '\n')
    print('PASS real inference, all source/evidence references and null behavior probabilities', flush=True)
    print(json.dumps(evidence, ensure_ascii=False), flush=True)
    print('Saved:', output, flush=True)


if __name__ == '__main__':
    main()
