#!/usr/bin/env python3
"""Derive a versioned local-agent fixture from the existing synthetic Yunnan network."""

import argparse
import json
from pathlib import Path

from contracts import AGENT_DEFAULTS, AGENT_ENGINE, validate_dataset, validate_simulation
from generate_demo_data import DEFAULT_SEED, build_demo


def build_agent_demo(seed=DEFAULT_SEED, *, population=240):
    dataset, request, _ = build_demo(seed, population=population)
    dataset['dataset_id'] = f'synthetic-yunnan-agents-v1-{seed}' if population == 240 else f'synthetic-yunnan-agents-v2-{population}-{seed}'
    dataset['data_version'] = f'structured-agent-synthetic-v1-seed-{seed}' if population == 240 else f'structured-agent-synthetic-v2-{population}-seed-{seed}'
    dataset['provenance']['description'] += ' 本版本另将角色、活跃度和兴趣用于本地 Agent 行为规则；不调用大模型。'
    metadata = dataset.setdefault('metadata', {})
    metadata['network_generator_version'] = metadata['generator_version']
    metadata['generator_version'] = 'local-agent-demo-data-1.0'
    metadata['scenario_assumptions'] = [
        ('活跃度和关系强度在生成阶段影响网络及接触概率；Agent另以角色、活跃度和兴趣标签参与发表决策，不额外加权接触概率。'
         if 'profile本身不新增运行时行为机制' in line else line)
        for line in metadata['scenario_assumptions']
    ]
    metadata['runtime_feature_usage'] = '本地Agent读取边概率、opinion、stance、角色、活跃度与兴趣标签；仅用自己的已接触消息、有限记忆和规则反思作决策。地区、职业与reach_weight不另行加权。'
    metadata['agent_inputs'] = {
        'role': '行为系数的合成分类，不推断现实身份的观点',
        'activity_level': '在关系生成之外，另用于模拟发表倾向；无真实校准',
        'interests': '接收者与来源作者的兴趣标签重合用于记忆检索和决策，不理解正文语义',
        'region_and_occupation': '仅作背景，不决定态度与行为',
    }
    for user in dataset['users']:
        user['profile']['description'] = (
            '云南背景的虚构账号。本地 Agent 以角色、合成活跃度和兴趣匹配参与行为计算；'
            '地区、职业描述和潜在影响权重不另行加权。全部参数未经真实数据校准。'
        )
    dataset = validate_dataset(dataset)
    request.update(dataset_id=dataset['dataset_id'], engine=AGENT_ENGINE,
                   scenario_name='云南旅游用户 Agent 合成演示', agent_parameters=dict(AGENT_DEFAULTS))
    return dataset, validate_simulation(request, dataset)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed', type=int, default=DEFAULT_SEED)
    parser.add_argument('--output-dir', type=Path, default=Path(__file__).resolve().parent / 'data')
    args = parser.parse_args(argv)
    dataset, request = build_agent_demo(args.seed)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for filename, value in [('sample_agent_dataset.json', dataset), ('sample_agent_simulation.json', request)]:
        (args.output_dir / filename).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    print(json.dumps({'dataset_id': dataset['dataset_id'], 'users': len(dataset['users']),
                      'relations': len(dataset['relations']), 'engine': request['engine']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
