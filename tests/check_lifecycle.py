#!/usr/bin/env python3
"""Manual local-service acceptance: reuse, stop, port fallback and persistence."""
import json
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def invoke(action):
    return subprocess.run([sys.executable, str(ROOT / 'launcher.py'), action, '--no-browser'],
                          cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def state():
    return json.loads((ROOT / 'runtime/server.json').read_text(encoding='utf-8'))


def api(url, path, payload=None):
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode('utf-8')
    request = Request(url + path, data=data, headers={'Content-Type': 'application/json'})
    with urlopen(request, timeout=10) as response:
        return json.load(response)


def main():
    invoke('start')
    initial = state()
    url = initial['url']
    dataset = json.loads((ROOT / 'data/sample_dataset.json').read_text(encoding='utf-8'))
    request = json.loads((ROOT / 'data/sample_simulation.json').read_text(encoding='utf-8'))
    api(url, '/api/v1/datasets', dataset)
    submitted = api(url, '/api/v1/simulations', request)
    job_path = '/api/v1/simulations/' + submitted['job_id']
    for _ in range(100):
        if api(url, job_path)['status'] == 'completed':
            break
        time.sleep(0.05)
    before = api(url, job_path + '/bundle')
    invoke('start')
    assert state()['pid'] == initial['pid'], 'Repeated start spawned another service'
    invoke('stop')
    with socket.socket() as collision:
        collision.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        collision.bind(('127.0.0.1', 8765))
        collision.listen(1)
        invoke('start')
        alternate = state()
        assert alternate['port'] != 8765, 'Occupied port was not avoided'
        assert api(alternate['url'], job_path + '/bundle') == before, 'Results changed after restart'
        invoke('stop')
    invoke('start')
    final = state()
    assert final['port'] == 8765, 'Default port was not restored'
    assert api(final['url'], job_path + '/bundle') == before, 'Persistent result is not readable'
    report = {
        'repeated_start_reuses_service': True,
        'stop_succeeds': True,
        'occupied_port_uses_another_port': True,
        'completed_result_survives_restart': True,
        'final_url': final['url'], 'verified_job_id': submitted['job_id'],
        'summary': before['summary'],
    }
    destination = ROOT / 'output/lifecycle_verification.json'
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
