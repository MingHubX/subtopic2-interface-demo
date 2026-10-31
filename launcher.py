#!/usr/bin/env python3
"""Start and stop only this demo's identified local service."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen
import webbrowser

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / 'runtime'
ROOT_ID = hashlib.sha256(str(ROOT).encode()).hexdigest()[:16]


def read_state():
    try:
        return json.loads((RUNTIME / 'server.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def owned_health(state):
    if not state or state.get('app_id') != 'subtopic2-interface-demo' or state.get('root_id') != ROOT_ID:
        return False
    try:
        with urlopen(state['url'] + '/api/v1/health', timeout=1) as response:
            health = json.load(response)
        return all(health.get(k) == state.get(k) for k in ('app_id', 'root_id', 'pid', 'boot_id'))
    except (URLError, OSError, ValueError, KeyError):
        return False


def start(open_browser=True):
    state = read_state()
    if owned_health(state):
        if state.get('stopping'):
            print('服务正在保存并停止当前任务，请等待当前模型调用结束后再启动。')
            return state
        print('演示服务已在运行：' + state['url'])
    else:
        preferred = socket.socket()
        try:
            preferred.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            preferred.bind(('127.0.0.1', 8765))
            port = 8765
        except OSError:
            port = 0
        finally:
            preferred.close()
        with (RUNTIME / 'service.log').open('ab') as log:
            process = subprocess.Popen(
                [sys.executable, str(ROOT / 'server.py'), '--port', str(port)],
                cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        for _ in range(100):
            state = read_state()
            if state and state.get('pid') == process.pid and owned_health(state):
                break
            if process.poll() is not None:
                raise RuntimeError('启动失败，请查看 runtime/service.log。')
            time.sleep(0.1)
        else:
            # The spawned process belongs to this invocation, so it is safe to stop.
            process.terminate()
            raise RuntimeError('服务未能及时启动，请查看 runtime/service.log。')
        print('演示服务已启动：' + state['url'])
    if open_browser:
        webbrowser.open(state['url'])
    return state


def stop():
    state = read_state()
    if not owned_health(state):
        print('没有检测到本目录正在运行的演示服务。')
        return
    if state.get('stopping'):
        print('停止请求已提交，正在等待当前模型调用结束并保存记录；完成后可重新启动。')
        return
    os.kill(state['pid'], signal.SIGTERM)
    for _ in range(80):
        if not owned_health(state):
            print('演示服务已停止。已完成任务和导入数据已保留。')
            return
        time.sleep(0.1)
    print('停止请求已提交，当前模型调用仍在结束；服务会保存记录后自动退出，请稍后再启动。')


def main():
    parser = argparse.ArgumentParser(description='课题二演示服务启动器')
    parser.add_argument('action', choices=['start', 'stop', 'status'])
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    RUNTIME.mkdir(parents=True, exist_ok=True)
    with (RUNTIME / 'launcher.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.action == 'start':
            start(not args.no_browser)
        elif args.action == 'stop':
            stop()
        else:
            state = read_state()
            if owned_health(state):
                print('服务正在停止，请等待当前模型调用结束。' if state.get('stopping') else state['url'])
            else:
                print('服务未运行。')


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
