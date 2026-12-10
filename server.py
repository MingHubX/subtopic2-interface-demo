#!/usr/bin/env python3
"""Local, dependency-free Task 1 -> Task 2 -> Task 3 demonstration service."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import signal
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from contracts import AGENT_ENGINE, DEMO_API_PROVIDER, MAX_REQUEST_BYTES, OLLAMA_ENGINE, OPINION_ENGINE, RECOMMENDATION_MODES, ValidationError, validate_dataset, validate_simulation
from model import run_simulation
from capabilities import service_capabilities
from hotness_evaluation import build_hotness_evaluation
from platform_registry import DATA_KINDS, platform_config, public_platforms
from weibo_release_plans import PLAN_FILE, POPULATION_FILE, plan_dataset, plan_index
from xiaohongshu_import import read_docx, read_wechat

ROOT = Path(__file__).resolve().parent
APP_ID = 'subtopic2-interface-demo'
ROOT_ID = hashlib.sha256(str(ROOT).encode()).hexdigest()[:16]
MAX_BODY_BYTES = MAX_REQUEST_BYTES
ID_PATTERN = re.compile(r'^[A-Za-z0-9_-]{1,80}$')
JOB_PATTERN = re.compile(r'^[0-9a-f]{32}$')


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2).encode('utf-8')


def content_hash(value):
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.' + path.name + '.', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(encode(value))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def read_json(path):
    if path.suffix == '.gz':
        with gzip.open(path, 'rt', encoding='utf-8') as stream:
            return json.load(stream)
    with path.open(encoding='utf-8') as stream:
        return json.load(stream)


def _platform_dataset_files(platform_id):
    """Yield catalog-owned datasets, keeping synthetic and real roots separate."""
    for storage_kind, data_kind in (('synthetic', 'synthetic'), ('real', 'real'), ('local', 'real')):
        folder = ROOT / 'data' / storage_kind / platform_id
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob('*.json')):
            if path.is_file():
                yield data_kind, path


def _platform_dataset_kind_name(dataset, data_kind):
    """Describe the content/profile composition without changing storage roots."""
    metadata = dataset.get('provenance', {}).get('metadata', {})
    if metadata.get('synthetic_users') is True and 'evaluation_reference' in dataset:
        return '观测曲线＋合成用户'
    if metadata.get('real_content') is True and metadata.get('synthetic_users') is True:
        return '真实内容＋合成用户'
    return DATA_KINDS[data_kind]


def platform_catalog():
    """Return platform bundles and selectable, validated local datasets."""
    items, errors = [], []
    for platform in public_platforms():
        datasets = []
        for data_kind, path in _platform_dataset_files(platform['platform_id']):
            try:
                dataset = validate_dataset(read_json(path))
                if dataset['platform']['platform_id'] != platform['platform_id']:
                    raise ValidationError(
                        'dataset.platform.platform_id',
                        '与所在平台数据目录不一致',
                    )
                datasets.append({
                    'dataset_id': dataset['dataset_id'],
                    'data_version': dataset['data_version'],
                    'data_kind': data_kind,
                    'data_kind_name': _platform_dataset_kind_name(dataset, data_kind),
                    'provenance_kind': dataset['provenance']['kind'],
                    'event_id': dataset['event']['event_id'],
                    'event_title': dataset['event']['title'],
                    'stats': {key: len(dataset[key]) for key in ('users', 'relations', 'contents', 'cohorts')},
                })
            except (OSError, ValueError, ValidationError) as error:
                errors.append({
                    'platform_id': platform['platform_id'],
                    'data_kind': data_kind,
                    'file': path.name,
                    'message': getattr(error, 'message', str(error)),
                })
        platform['datasets'] = sorted(
            datasets,
            key=lambda row: (row['data_kind'] != 'real', row['event_title'], row['dataset_id']),
        )
        items.append(platform)
    return {'items': items, 'errors': errors}


def platform_dataset(platform_id, dataset_id):
    """Read one catalog dataset without allowing caller-controlled paths."""
    if platform_config(platform_id) is None:
        raise APIError(404, 'platform_not_found', '找不到该仿真平台。')
    if not ID_PATTERN.fullmatch(dataset_id or ''):
        raise APIError(422, 'invalid_dataset_id', '数据集编号格式不正确。', field='dataset_id')
    matches = []
    for _data_kind, path in _platform_dataset_files(platform_id):
        try:
            dataset = validate_dataset(read_json(path))
        except (OSError, ValueError, ValidationError):
            continue
        if dataset['platform']['platform_id'] == platform_id and dataset['dataset_id'] == dataset_id:
            matches.append(dataset)
    if not matches:
        raise APIError(404, 'platform_dataset_not_found', '该平台下找不到所选数据集。')
    if len(matches) > 1:
        raise APIError(409, 'platform_dataset_conflict', '合成数据与真实数据目录中存在重复的数据集编号。')
    return matches[0]


class APIError(Exception):
    def __init__(self, http_status, code, message, **details):
        self.status, self.code, self.message, self.details = http_status, code, message, details
        super().__init__(message)


class Store:
    def __init__(self, runtime):
        self.runtime = runtime
        self.lock = threading.RLock()
        self.jobs = {}
        self.cancel_events = {}
        self.stopping = False
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='simulation')
        (runtime / 'datasets').mkdir(parents=True, exist_ok=True)
        (runtime / 'jobs').mkdir(parents=True, exist_ok=True)
        for path in (runtime / 'jobs').glob('*/state.json'):
            try:
                state = read_json(path)
                job_id = state['job_id']
                if not JOB_PATTERN.fullmatch(job_id):
                    continue
                if state['status'] in ('queued', 'running', 'cancelling'):
                    state.update(status='failed', finished_at=now(), error={
                        'code': 'service_restarted',
                        'message': '上次运行因服务停止而中断，请重新提交；已完成任务仍可读取。',
                    })
                    write_json(path, state)
                self.jobs[job_id] = state
            except (OSError, ValueError, KeyError):
                logging.exception('Cannot recover job state: %s', path)

    def dataset_path(self, dataset_id, platform_id=None):
        if not isinstance(dataset_id, str) or not ID_PATTERN.fullmatch(dataset_id):
            raise APIError(422, 'invalid_dataset_id', '数据集编号格式不正确。', field='dataset_id')
        if platform_id is not None and (not isinstance(platform_id, str) or not ID_PATTERN.fullmatch(platform_id)):
            raise APIError(422, 'invalid_platform_id', '平台编号格式不正确。', field='platform_id')
        root = self.runtime / 'datasets'
        if platform_config(platform_id) is not None:
            root = root / platform_id
        return root / (dataset_id + '.json')

    def _weibo_population_files(self):
        roots = (self.runtime / 'populations' / 'weibo', ROOT / POPULATION_FILE.parent)
        populations = {}
        for root in roots:
            for manifest in sorted(root.glob('*.manifest.json')):
                try:
                    item = read_json(manifest)
                    identifier = item['population_id']
                    if (not ID_PATTERN.fullmatch(identifier)
                            or manifest.name != identifier + '.manifest.json'
                            or not isinstance(item['users'], int) or item['users'] < 1):
                        continue
                    path = root / (identifier + '.json')
                    if not path.is_file():
                        path = root / (identifier + '.json.gz')
                    if path.is_file():
                        populations.setdefault(identifier, (item['users'], path))
                except (OSError, TypeError, ValueError, KeyError):
                    logging.warning('Invalid Weibo population manifest: %s', manifest)
        return populations

    def weibo_populations(self):
        """Return population choices without loading the user and edge arrays."""
        return [
            {'population_id': identifier, 'users': users}
            for identifier, (users, _) in sorted(self._weibo_population_files().items())
        ]

    def with_weibo_population(self, dataset, identifier):
        option = self._weibo_population_files().get(identifier)
        if option is None or dataset['platform']['platform_id'] != 'weibo':
            raise APIError(404, 'population_not_found', '没有找到该微博人群。')
        users, path = option
        population = validate_dataset(read_json(path))
        if population['platform']['platform_id'] != 'weibo' or len(population['users']) != users:
            raise APIError(422, 'population_mismatch', '微博人群文件与目录信息不一致。')

        fingerprint = content_hash([dataset['dataset_id'], dataset['data_version'],
                                    population['dataset_id'], population['data_version']])[:12]
        provenance = dataset['provenance']
        metadata = {
            key: value for key, value in dataset.get('metadata', {}).items()
            if key not in ('release_plan', 'baseline_replicate', 'public_profile_basis', 'scenario_assumptions',
                           'generation_seed', 'generator_version', 'simulation_sample', 'weibo_population', 'region_calibration')
        }
        metadata.update(
            preferred_engine=AGENT_ENGINE,
            simulation_sample={'source_dataset_id': dataset['dataset_id'], 'source_data_version': dataset['data_version'],
                               'source_users': len(dataset['users'])},
            weibo_population={'population_id': identifier, 'data_version': population['data_version'],
                              'users': users, 'source': population['provenance'].get('source', '')},
        )
        region_calibration = population.get('metadata', {}).get('region_calibration')
        if isinstance(region_calibration, dict):
            metadata['region_calibration'] = region_calibration
        return {
            **dataset,
            'dataset_id': f"{dataset['dataset_id'][:48]}-pop-{fingerprint}",
            'data_version': 'weibo-population-v1-' + fingerprint,
            'provenance': {
                **provenance,
                'kind': 'synthetic' if provenance['kind'] == 'synthetic' else 'mixed',
                'description': f"保留原数据集的事件、内容及观测对照，使用 {users:,} 名合成用户及其关注网络。",
                'metadata': {**provenance.get('metadata', {}), 'synthetic_users': True, 'synthetic_relations': True},
            },
            'users': population['users'],
            'relations': population['relations'],
            'cohorts': population['cohorts'],
            'metadata': metadata,
        }

    def import_dataset(self, payload):
        dataset = validate_dataset(payload)
        dataset_id = dataset['dataset_id']
        platform_id = dataset['platform']['platform_id']
        path = self.dataset_path(dataset_id, platform_id)
        legacy = self.dataset_path(dataset_id)
        fingerprint = content_hash(dataset)
        with self.lock:
            for candidate in dict.fromkeys((path, legacy)):
                if not candidate.is_file():
                    continue
                saved = validate_dataset(read_json(candidate))
                if candidate == path or saved['platform']['platform_id'] == platform_id:
                    if content_hash(saved) != fingerprint:
                        raise APIError(409, 'dataset_conflict', '该平台的数据集编号已用于不同内容，请修改 dataset_id 后重新导入。', field='dataset_id')
            write_json(path, dataset)
        return {
            'dataset_id': dataset['dataset_id'], 'data_version': dataset['data_version'],
            'data_kind': dataset['provenance']['kind'], 'content_hash': fingerprint,
            'stats': {key: len(dataset[key]) for key in ('users', 'relations', 'contents', 'cohorts')},
            'warnings': [
                '计算字段取决于所选引擎，请查看 capabilities；千问对文本的解释尚未经真实数据验证。',
                '圈层比例的分母是本次导入的用户，不代表现实平台全部人群。',
            ],
        }

    def dataset(self, dataset_id, platform_id=None):
        legacy = self.dataset_path(dataset_id)
        paths = [self.dataset_path(dataset_id, platform_id)] if platform_id is not None else [
            self.dataset_path(dataset_id, platform['platform_id']) for platform in public_platforms()
        ]
        matches = {}
        with self.lock:
            for path in dict.fromkeys((*paths, legacy)):
                if not path.is_file():
                    continue
                dataset = validate_dataset(read_json(path))
                saved_platform = dataset['platform']['platform_id']
                if path != legacy and path.parent.name != saved_platform:
                    raise APIError(409, 'dataset_platform_conflict', '数据集的平台与存储目录不一致。')
                if platform_id == saved_platform:
                    return dataset
                if platform_id is None:
                    matches.setdefault(saved_platform, dataset)
        if not matches:
            raise APIError(404, 'dataset_not_found', '该平台下找不到该数据集，请先导入。')
        if len(matches) > 1:
            raise APIError(409, 'dataset_platform_required', '多个平台使用该数据集编号，请指定 platform_id。', field='platform_id')
        return next(iter(matches.values()))

    def submit(self, payload, *, api_key=None, require_deepseek=False):
        if not isinstance(payload, dict):
            raise APIError(422, 'invalid_request', '请求必须是 JSON 对象。')
        if require_deepseek and payload.get('engine') != OLLAMA_ENGINE:
            raise APIError(422, 'deepseek_required', '新仿真必须使用 DeepSeek API Agent。', field='simulation.engine')
        dataset = self.dataset(payload.get('dataset_id'), payload.get('platform_id'))
        request = validate_simulation(payload, dataset)
        provider = None
        if request['engine'] == OLLAMA_ENGINE:
            provider = request['llm_parameters']['provider']
            if require_deepseek and provider != DEMO_API_PROVIDER:
                raise APIError(422, 'deepseek_required', '新仿真的模型服务必须为 DeepSeek。', field='simulation.llm_parameters.provider')
            if not isinstance(api_key, str) or not api_key or len(api_key) > 512 or any(ord(char) < 33 or ord(char) > 126 for char in api_key):
                raise APIError(422, 'api_key_required', '请提供本次任务的模型 API 密钥。')
        elif api_key is not None:
            raise APIError(422, 'api_key_not_allowed', '仅外部 API Agent 任务使用 API 密钥。')
        job_id = uuid.uuid4().hex
        with self.lock:
            if self.stopping:
                raise APIError(503, 'service_stopping', '服务正在结束已有任务，请待停止完成后重新启动。')
            active = sum(j['status'] in ('queued', 'running', 'cancelling') for j in self.jobs.values())
            if active >= 8:
                raise APIError(429, 'queue_full', '当前演示队列已满，请稍后重试。')
            if request['engine'] == OLLAMA_ENGINE and any(
                job['status'] in ('queued', 'running', 'cancelling') and job.get('request', {}).get('engine') == OLLAMA_ENGINE
                for job in self.jobs.values()
            ):
                raise APIError(429, 'model_api_busy', '已有外部模型 API 任务进行中，请等待完成后再提交。')
            folder = self.runtime / 'jobs' / job_id
            folder.mkdir(parents=True)
            metadata = {
                'engine': request['engine'], 'dataset_id': dataset['dataset_id'],
                'data_version': dataset['data_version'], 'data_kind': dataset['provenance']['kind'],
                'platform_id': dataset['platform']['platform_id'],
                'platform_name': dataset['platform']['name'],
                'dataset_content_hash': content_hash(dataset), 'time_unit': 'step',
                'content_effect_modeled': request['engine'] in (OPINION_ENGINE, AGENT_ENGINE, OLLAMA_ENGINE),
                'opinion_effect_modeled': request['engine'] in (OPINION_ENGINE, AGENT_ENGINE, OLLAMA_ENGINE),
            }
            bundle = platform_config(dataset['platform']['platform_id'])
            if bundle is not None:
                metadata.update(platform_bundle_version='platform-bundle-1',
                                platform_recommendation_bound=True,
                                platform_recommendation_mode=bundle['recommendation_mode'])
            if 'time_parameters' in request:
                metadata.update(time_parameters=dict(request['time_parameters']),
                                time_decay_modeled=True, elapsed_time_unit='minute')
            if request['engine'] in (AGENT_ENGINE, OLLAMA_ENGINE):
                metadata.update(agent_parameters=dict(request['agent_parameters']),
                                agent_policy='local_rules', agent_effect_modeled=True,
                                profile_effect_modeled=True, llm_used=False,
                                memory_retrieval_mode='recency_importance_structured_relevance',
                                reflection_mode='evidence_based_rule_summary')
                recommendation_mode = request.get('recommendation_parameters', {}).get('mode')
                if recommendation_mode in RECOMMENDATION_MODES:
                    metadata.update(recommendation_mode=recommendation_mode,
                                    recommendation_parameters=dict(request['recommendation_parameters']),
                                    platform_recommendation_modeled=True, modality_effect_modeled=False)
            if request['engine'] == OLLAMA_ENGINE:
                from api_policy import model_api_concurrency, prompt_version_for
                metadata.update(agent_policy='compatible_api', llm_used=False,
                                llm_parameters=dict(request['llm_parameters']),
                                llm_model=request['llm_parameters']['model'], llm_provider=provider,
                                llm_prompt_version=prompt_version_for(request['llm_parameters']), decision_mode='api',
                                llm_max_concurrent_calls=model_api_concurrency(dataset['platform']['platform_id'], request['llm_parameters']),
                                cognitive_architecture=request['llm_parameters'].get('decision_architecture', 'direct'),
                                llm_corrected_decisions=0, llm_retried_calls=0,
                                llm_skipped_decisions=0, llm_invalid_calls=0)
            if request.get('activity_parameters', {}).get('mode') == 'hawkes_circadian_v1':
                metadata.update(activity_model='hawkes_circadian_v1', activity_version='hawkes-circadian-online-1',
                                activity_parameters=dict(request['activity_parameters']))
            state = {
                'job_id': job_id, 'status': 'queued', 'created_at': now(),
                'started_at': None, 'finished_at': None,
                'progress': {'completed_steps': 0, 'total_steps': request['steps']},
                'request': request, 'metadata': metadata, 'summary': None, 'error': None,
            }
            if request['engine'] == OLLAMA_ENGINE:
                state['llm_progress'] = {'completed_calls': 0, 'max_calls': request['llm_parameters']['max_calls'],
                                         'active_user_id': None, 'model': request['llm_parameters']['model'],
                                         'max_concurrent_calls': metadata['llm_max_concurrent_calls'],
                                         'status': 'generating', 'last_call_seconds': None,
                                         'corrected_decisions': 0, 'retried_calls': 0,
                                         'skipped_decisions': 0, 'invalid_calls': 0}
            write_json(folder / 'dataset.json', dataset)
            write_json(folder / 'request.json', request)
            write_json(folder / 'state.json', state)
            self.jobs[job_id] = state
            self.cancel_events[job_id] = threading.Event()
            self.executor.submit(self._run, job_id, dataset, request, api_key)
        return {'job_id': job_id, 'status': 'queued', 'status_url': '/api/v1/simulations/' + job_id}

    def cancel(self, job_id):
        with self.lock:
            if not isinstance(job_id, str) or not JOB_PATTERN.fullmatch(job_id) or job_id not in self.jobs:
                raise APIError(404, 'job_not_found', '找不到该任务。')
            state = self.jobs[job_id]
            if state.get('request', {}).get('engine') not in (AGENT_ENGINE, OLLAMA_ENGINE):
                raise APIError(409, 'cancel_not_supported', '历史基础模型不支持协作停止，请等待当前有限任务结束。')
            if state['status'] in ('completed', 'cancelled', 'failed'):
                return {'job_id': job_id, 'status': state['status'], 'cancel_requested': False}
            self.cancel_events[job_id].set()
            if state['status'] != 'cancelling':
                self._update(job_id, status='cancelling', cancel_requested=True, cancel_requested_at=now())
            return {'job_id': job_id, 'status': 'cancelling', 'cancel_requested': True}

    def delete(self, job_id):
        """Remove one finished task and its saved inputs, outputs, and model audit."""
        with self.lock:
            if not isinstance(job_id, str) or not JOB_PATTERN.fullmatch(job_id) or job_id not in self.jobs:
                raise APIError(404, 'job_not_found', '找不到该任务。')
            if self.jobs[job_id]['status'] not in ('completed', 'cancelled', 'failed'):
                raise APIError(409, 'job_not_finished', '任务仍在运行，请先停止或等待完成后再删除。')
            folder = self.runtime / 'jobs' / job_id
            if folder.exists():
                shutil.rmtree(folder)
            del self.jobs[job_id]
            self.cancel_events.pop(job_id, None)
        return {'job_id': job_id, 'deleted': True}

    def begin_shutdown(self):
        """Keep status reads available while current calls drain cooperatively."""
        with self.lock:
            self.stopping = True
            for job_id, state in list(self.jobs.items()):
                if state['status'] in ('queued', 'running', 'cancelling') and state.get('request', {}).get('engine') in (AGENT_ENGINE, OLLAMA_ENGINE):
                    self.cancel(job_id)

    def _update(self, job_id, **changes):
        with self.lock:
            self.jobs[job_id].update(changes)
            write_json(self.runtime / 'jobs' / job_id / 'state.json', self.jobs[job_id])

    def _run(self, job_id, dataset, request, api_key=None):
        try:
            stop_event = self.cancel_events.get(job_id)
            should_cancel = lambda: stop_event is not None and stop_event.is_set()
            self._update(job_id, status='cancelling' if should_cancel() else 'running', started_at=now())

            def progress(step, total):
                self._update(job_id, progress={'completed_steps': step, 'total_steps': total})

            if request['engine'] == OLLAMA_ENGINE:
                from api_policy import APIPolicy, APIPolicyError
                audit_count = 0
                def decision_progress(event):
                    nonlocal audit_count
                    event = dict(event)
                    record = event.pop('audit_record', None)
                    if record is not None:
                        audit_count += 1
                        write_json(self.runtime / 'jobs' / job_id / 'llm_calls' / f'{audit_count:06d}.json', record)
                    with self.lock:
                        metadata = dict(self.jobs[job_id]['metadata'])
                    for name in ('corrected_decisions', 'retried_calls', 'skipped_decisions', 'invalid_calls'):
                        if name in event:
                            metadata['llm_' + name] = event[name]
                    if record is not None:
                        metadata['llm_attempted'] = True
                        response = record.get('response')
                        generated = isinstance(response, dict) and isinstance(response.get('message'), dict)
                        metadata['llm_used'] = bool(metadata.get('llm_used') or generated)
                    self._update(job_id, llm_progress=event, metadata=metadata)
                try:
                    policy = APIPolicy(
                        request['llm_parameters'], api_key,
                        progress_callback=decision_progress, should_cancel=should_cancel,
                        max_concurrent_calls=self.jobs[job_id]['metadata']['llm_max_concurrent_calls'],
                    )
                    with closing(policy):
                        result = run_simulation(dataset, request, progress, decision_callback=decision_progress,
                                                should_cancel=should_cancel, policy=policy)
                except APIPolicyError as exc:
                    logging.warning('Model API task failed %s: %s', job_id, exc.code)
                    self._update(job_id, status='failed', finished_at=now(),
                                 error={'code': exc.code, 'message': exc.message})
                    return
            elif request['engine'] == AGENT_ENGINE:
                result = run_simulation(dataset, request, progress, should_cancel=should_cancel)
            else:
                result = run_simulation(dataset, request, progress)
            result['job_id'] = job_id
            result['request'] = request
            result['metadata']['dataset_content_hash'] = content_hash(dataset)
            result['metadata']['schema_version'] = '1.0'
            evaluation = build_hotness_evaluation(dataset, result)
            if evaluation is not None:
                result['evaluation'] = evaluation
                result['metadata'].update(
                    evaluation_model=evaluation['model'],
                    evaluation_version=evaluation['version'],
                    hotness_reference_available=evaluation['hotness']['comparison']['reference_available'],
                )
            write_json(self.runtime / 'jobs' / job_id / 'result.json', result)
            terminal_status = 'cancelled' if result['summary']['finished_reason'] == 'cancelled' else 'completed'
            self._update(job_id, status=terminal_status, finished_at=now(), metadata=result['metadata'],
                         summary=result['summary'], progress={
                             'completed_steps': result['summary']['steps_completed'], 'total_steps': request['steps'],
                         })
        except Exception:
            logging.exception('Simulation failed: %s', job_id)
            self._update(job_id, status='failed', finished_at=now(), error={
                'code': 'simulation_failed', 'message': '仿真运行失败，详细原因已记录在本地服务日志中。',
            })

    def history(self, platform_id=None):
        """List saved task summaries without loading results or starting work."""
        with self.lock:
            rows = []
            for job_id, state in self.jobs.items():
                request = state.get('request') or {}
                metadata = state.get('metadata') or {}
                job_platform = metadata.get('platform_id') or request.get('platform_id')
                if platform_id is not None and job_platform != platform_id:
                    continue
                rows.append({
                    'job_id': job_id, 'status': state['status'],
                    'created_at': state.get('created_at'), 'started_at': state.get('started_at'),
                    'finished_at': state.get('finished_at'),
                    'scenario_name': request.get('scenario_name', ''),
                    'engine': request.get('engine'), 'dataset_id': request.get('dataset_id'),
                    'platform_id': job_platform,
                    'summary': state.get('summary'), 'error': state.get('error'),
                })
            rows = json.loads(json.dumps(rows))
        rows.sort(key=lambda item: (item.get('created_at') or '', item['job_id']), reverse=True)
        return {'items': rows, 'total': len(rows)}

    def job_dataset(self, job_id):
        if not isinstance(job_id, str):
            raise APIError(404, 'job_not_found', '找不到该任务。')
        with self.lock:
            self.state(job_id)
            path = self.runtime / 'jobs' / job_id / 'dataset.json'
            if not path.is_file():
                raise APIError(404, 'job_dataset_not_found', '该任务的输入快照不存在，无法恢复原始输入。')
            return validate_dataset(read_json(path))

    def state(self, job_id):
        with self.lock:
            if not JOB_PATTERN.fullmatch(job_id) or job_id not in self.jobs:
                raise APIError(404, 'job_not_found', '找不到该任务。')
            state = json.loads(json.dumps(self.jobs[job_id]))
        prefix = '/api/v1/simulations/' + job_id
        state['outputs'] = {name: prefix + '/' + name for name in ('timeseries', 'graph', 'cohorts', 'bundle')}
        if state.get('request', {}).get('engine') in (OPINION_ENGINE, AGENT_ENGINE, OLLAMA_ENGINE):
            state['outputs']['opinions'] = prefix + '/opinions'
        if state.get('request', {}).get('engine') in (AGENT_ENGINE, OLLAMA_ENGINE):
            state['outputs'].update(agents=prefix + '/agents', propagation=prefix + '/propagation',
                                    evaluation=prefix + '/evaluation')
        if state.get('request', {}).get('engine') == OLLAMA_ENGINE:
            state['outputs']['llm'] = prefix + '/llm'
        if state.get('request', {}).get('activity_parameters', {}).get('mode') == 'hawkes_circadian_v1':
            state['outputs']['activity'] = prefix + '/activity'
        return state

    def result(self, job_id):
        with self.lock:
            state = self.state(job_id)
            if state['status'] not in ('completed', 'cancelled'):
                raise APIError(409, 'result_not_ready', '任务尚未完成，当前没有可读取的完整结果。',
                               job_id=job_id, status=state['status'], task_error=state['error'])
            result = read_json(self.runtime / 'jobs' / job_id / 'result.json')
            if state.get('request', {}).get('engine') in (AGENT_ENGINE, OLLAMA_ENGINE) and 'evaluation' not in result:
                dataset = validate_dataset(read_json(self.runtime / 'jobs' / job_id / 'dataset.json'))
                evaluation = build_hotness_evaluation(dataset, result)
                if evaluation is not None:
                    result['evaluation'] = evaluation
                    result['metadata'].update(
                        evaluation_model=evaluation['model'],
                        evaluation_version=evaluation['version'],
                        hotness_reference_available=evaluation['hotness']['comparison']['reference_available'],
                    )
            return result


class Handler(BaseHTTPRequestHandler):
    server_version = 'Task2Demo/2.0'

    @staticmethod
    def _query_platform(query):
        values = parse_qs(query, keep_blank_values=True).get('platform_id')
        if values is None:
            return None
        if len(values) != 1 or not ID_PATTERN.fullmatch(values[0]):
            raise APIError(422, 'invalid_platform_id', '请提供一个有效的平台编号。', field='platform_id')
        return values[0]

    def log_message(self, fmt, *args):
        logging.info('%s %s', self.address_string(), fmt % args)

    def _headers(self, status, content_type, length, attachment=None):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(length))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        if attachment:
            self.send_header('Content-Disposition', 'attachment; filename="' + attachment + '"')
        origin = self.headers.get('Origin')
        if origin:
            parsed = urlsplit(origin)
            if parsed.scheme in ('http', 'https') and parsed.hostname in ('127.0.0.1', 'localhost', '::1'):
                self.send_header('Access-Control-Allow-Origin', origin)
                self.send_header('Vary', 'Origin')
        self.end_headers()

    def _json(self, status, value, attachment=None):
        data = encode(value)
        self._headers(status, 'application/json; charset=utf-8', len(data), attachment)
        self.wfile.write(data)

    def _body(self, max_bytes=MAX_BODY_BYTES):
        if self.headers.get('Transfer-Encoding'):
            raise APIError(400, 'invalid_body', '请使用带 Content-Length 的 JSON 请求。')
        if self.headers.get_content_type() != 'application/json':
            raise APIError(415, 'unsupported_media_type', '请使用 application/json。')
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            raise APIError(400, 'invalid_length', '请求长度不正确。')
        if length <= 0:
            raise APIError(400, 'empty_body', '请求体不能为空。')
        if max_bytes is not None and length > max_bytes:
            raise APIError(413, 'body_too_large', f'单次请求正文最大为 {max_bytes // (1024 * 1024)} MiB。')
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise APIError(400, 'invalid_body', '请求体不完整。')
        try:
            def reject_constant(value):
                raise ValueError('Non-finite JSON number: ' + value)
            value = json.loads(raw.decode('utf-8-sig'), parse_constant=reject_constant)
            # Escaped lone surrogates are legal to parse in Python, but cannot
            # be saved as UTF-8, including when they occur in unknown keys.
            json.dumps(value, ensure_ascii=False).encode('utf-8')
            return value
        except (UnicodeDecodeError, ValueError, RecursionError):
            raise APIError(400, 'invalid_json', 'JSON 格式不正确，请检查引号、逗号和数值。')

    def _dispatch(self, method):
        url = urlsplit(self.path)
        path = url.path.rstrip('/') or '/'
        store = self.server.store
        if method == 'GET' and path == '/api/v1/health':
            return self._json(200, {
                'app_id': APP_ID, 'root_id': ROOT_ID, 'pid': os.getpid(),
                'boot_id': self.server.boot_id, 'status': 'ok', 'engine': 'ic_demo',
                'stopping': store.stopping,
            })
        if method == 'GET' and path == '/api/v1/platforms':
            catalog = platform_catalog()
            for platform in catalog['items']:
                if platform['platform_id'] == 'weibo':
                    platform['populations'] = store.weibo_populations()
            return self._json(200, catalog)
        release_plan_route = re.fullmatch(r'/api/v1/platforms/weibo/release-plans(?:/([^/]+))?', path)
        if release_plan_route and (method == 'GET' or (method == 'POST' and release_plan_route.group(1))):
            try:
                library = read_json(ROOT / PLAN_FILE)
            except FileNotFoundError:
                raise APIError(404, 'release_plans_unavailable', '本机尚未生成课题一微博原帖库。')
            content_id = release_plan_route.group(1)
            if content_id is None:
                return self._json(200, plan_index(library))
            plan = next((row for row in library['plans'] if row['content']['content_id'] == content_id), None)
            if plan is None:
                raise APIError(404, 'release_plan_not_found', '找不到该微博待发布方案。')
            if method == 'POST' and self._body() != {}:
                raise ValidationError('release_plan', '载入原帖的请求体应为空 JSON 对象。')
            try:
                population = read_json(ROOT / POPULATION_FILE)
            except FileNotFoundError:
                raise APIError(404, 'weibo_population_unavailable', '找不到微博原帖库绑定的合成人群。')
            try:
                dataset = plan_dataset(library, population, plan)
            except ValueError as error:
                raise APIError(409, 'weibo_population_mismatch', str(error))
            validate_simulation(plan['request'], dataset)
            if method == 'POST':
                return self._json(201, store.import_dataset(dataset))
            return self._json(200, validate_dataset(dataset))
        match = re.fullmatch(r'/api/v1/platforms/([^/]+)/datasets/([^/]+)', path)
        if method == 'GET' and match:
            dataset = platform_dataset(*match.groups())
            populations = parse_qs(url.query, keep_blank_values=True).get('population')
            if populations is not None:
                if len(populations) != 1 or not ID_PATTERN.fullmatch(populations[0]):
                    raise APIError(422, 'invalid_population_id', '请提供一个有效的人群编号。')
                dataset = store.with_weibo_population(dataset, populations[0])
            return self._json(200, dataset)
        if method == 'GET' and path == '/api/v1/example-dataset':
            return self._json(200, read_json(ROOT / 'data' / 'sample_dataset.json'))
        if method == 'GET' and path == '/api/v1/example-opinion-dataset':
            return self._json(200, read_json(ROOT / 'data' / 'sample_opinion_dataset.json'))
        if method == 'GET' and path == '/api/v1/example-agent-dataset':
            return self._json(200, read_json(ROOT / 'data' / 'sample_agent_dataset.json'))
        if method == 'GET' and path == '/api/v1/example-bdi-dataset':
            return self._json(200, read_json(ROOT / 'data' / 'sample_bdi_dataset.json'))
        if method == 'GET' and path == '/api/v1/example-qwen-dataset':
            return self._json(200, read_json(ROOT / 'data' / 'sample_qwen_dataset.json'))
        if method == 'GET' and path == '/api/v1/capabilities':
            return self._json(200, service_capabilities())
        if method == 'GET' and path == '/api/v1/openapi.json':
            return self._json(200, read_json(ROOT / 'docs' / 'openapi.json'))
        if method == 'GET' and path == '/api/v1/input-schema':
            return self._json(200, read_json(ROOT / 'docs' / 'input.schema.json'))
        if method == 'GET' and path == '/api/v1/simulations':
            return self._json(200, store.history(self._query_platform(url.query)))
        if method == 'POST' and path == '/api/v1/datasets':
            return self._json(201, store.import_dataset(self._body(max_bytes=None)))
        if method == 'POST' and path == '/api/v1/publish/xiaohongshu/article':
            body = self._body()
            if (not isinstance(body, dict) or len(body) != 1
                    or not isinstance(next(iter(body.values())), str)):
                raise APIError(422, 'invalid_article', '请提供一个公众号链接或一个 Word 文档。')
            try:
                if 'url' in body:
                    article = read_wechat(body['url'])
                elif 'docx' in body:
                    article = read_docx(body['docx'])
                else:
                    raise ValueError('请提供一个公众号链接或一个 Word 文档。')
            except ValueError as error:
                raise APIError(422, 'invalid_article', str(error)) from error
            return self._json(200, article)
        if method == 'POST' and path == '/api/v1/simulations':
            credentials = self.headers.get_all('X-Model-Api-Key', [])
            if len(credentials) > 1:
                raise APIError(400, 'duplicate_api_key', 'API 密钥请求头不能重复。')
            return self._json(202, store.submit(
                self._body(), api_key=credentials[0] if credentials else None, require_deepseek=True,
            ))
        match = re.fullmatch(r'/api/v1/simulations/([^/]+)/cancel', path)
        if method == 'POST' and match:
            body = self._body()
            if not isinstance(body, dict) or body:
                raise ValidationError('cancel', '停止请求应为一个空 JSON 对象')
            return self._json(202, store.cancel(match.group(1)))
        match = re.fullmatch(r'/api/v1/simulations/([^/]+)', path)
        if method == 'DELETE' and match:
            return self._json(200, store.delete(match.group(1)))
        match = re.fullmatch(r'/api/v1/datasets/([^/]+)', path)
        if method == 'GET' and match:
            return self._json(200, store.dataset(match.group(1), self._query_platform(url.query)))
        match = re.fullmatch(r'/api/v1/simulations/([^/]+)/dataset', path)
        if method == 'GET' and match:
            return self._json(200, store.job_dataset(match.group(1)))
        match = re.fullmatch(r'/api/v1/simulations/([^/]+)(?:/(timeseries|graph|cohorts|opinions|agents|propagation|llm|activity|evaluation|bundle))?', path)
        if method == 'GET' and match:
            job_id, resource = match.groups()
            if resource is None:
                return self._json(200, store.state(job_id))
            result = store.result(job_id)
            if resource == 'bundle':
                return self._json(200, result, 'simulation-' + job_id + '.json')
            if resource not in result:
                raise APIError(409, 'output_not_available', '本次任务没有该类输出，请按任务引擎与 outputs 列表读取结果。')
            return self._json(200, {'job_id': job_id, **result[resource], 'metadata': result['metadata']})
        if method == 'GET' and path in ('/', '/index.html', '/style.css', '/app.js', '/xiaohongshu-composer.js', '/xiaohongshu-composer.css'):
            name = 'index.html' if path == '/' else path[1:]
            target = ROOT / 'web' / name
            if not target.is_file():
                raise APIError(404, 'not_found', '找不到该页面。')
            data = target.read_bytes()
            kind = {'html': 'text/html', 'css': 'text/css', 'js': 'text/javascript'}[name.split('.')[-1]]
            self._headers(200, kind + '; charset=utf-8', len(data))
            return self.wfile.write(data)
        if method == 'GET' and path == '/favicon.ico':
            self._headers(204, 'image/x-icon', 0)
            return
        raise APIError(404, 'not_found', '找不到该接口或页面。')

    def _safe(self, method):
        try:
            self._dispatch(method)
        except ValidationError as exc:
            self._json(422, {'error': {'code': 'validation_error', 'message': exc.message, 'field': exc.field}})
        except APIError as exc:
            self._json(exc.status, {'error': {'code': exc.code, 'message': exc.message, **exc.details}})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            logging.exception('Request failed: %s %s', method, self.path)
            try:
                self._json(500, {'error': {'code': 'internal_error', 'message': '服务处理失败，请检查本地日志。'}})
            except (BrokenPipeError, ConnectionResetError):
                pass

    def do_GET(self):
        self._safe('GET')

    def do_POST(self):
        self._safe('POST')

    def do_DELETE(self):
        self._safe('DELETE')

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, DELETE, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type, X-Model-Api-Key')
        origin = self.headers.get('Origin', '')
        parsed = urlsplit(origin)
        if parsed.hostname in ('127.0.0.1', 'localhost', '::1') and parsed.scheme in ('http', 'https'):
            self.send_header('Access-Control-Allow-Origin', origin)
            self.send_header('Vary', 'Origin')
        self.send_header('Content-Length', '0')
        self.end_headers()


def main():
    parser = argparse.ArgumentParser(description='课题二输入输出接口演示服务')
    parser.add_argument('--host', default='127.0.0.1', choices=['127.0.0.1'])
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--runtime', type=Path, default=ROOT / 'runtime')
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error('port must be in 0..65535')
    runtime = args.runtime.resolve()
    runtime.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    store = Store(runtime)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.daemon_threads = True
    server.store = store
    server.boot_id = uuid.uuid4().hex
    port = server.server_address[1]
    descriptor = {
        'app_id': APP_ID, 'root_id': ROOT_ID, 'pid': os.getpid(), 'host': args.host,
        'port': port, 'boot_id': server.boot_id, 'url': f'http://{args.host}:{port}', 'started_at': now(),
    }
    write_json(runtime / 'server.json', descriptor)

    shutdown_started = threading.Event()
    def stop(_signum, _frame):
        if shutdown_started.is_set():
            return
        shutdown_started.set()
        store.begin_shutdown()
        try:
            write_json(runtime / 'server.json', {**descriptor, 'stopping': True})
        except OSError:
            logging.exception('Cannot save shutdown state')
        def drain():
            store.executor.shutdown(wait=True)
            server.shutdown()
        threading.Thread(target=drain, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    print('课题二接口演示已启动：' + descriptor['url'], flush=True)
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()
        store.executor.shutdown(wait=True)
        try:
            state = read_json(runtime / 'server.json')
            if state.get('boot_id') == server.boot_id:
                (runtime / 'server.json').unlink()
        except (OSError, ValueError):
            pass


if __name__ == '__main__':
    main()
