#!/usr/bin/env python3
"""Versioned 24-agent induced subgraph for bounded local Qwen demonstrations."""

import argparse
import json
from pathlib import Path

from contracts import LLM_DEFAULTS, OLLAMA_ENGINE, validate_dataset, validate_simulation
from generate_agent_demo_data import build_agent_demo
from generate_demo_data import DEFAULT_SEED


def build_qwen_demo(seed=DEFAULT_SEED):
    dataset, request = build_agent_demo(seed)
    original_id = dataset['dataset_id']
    source = request['publisher_ids'][0]
    neighbors = {edge['target_user_id'] for edge in dataset['relations'] if edge['source_user_id'] == source}
    role_order = {'media': 0, 'opinion_leader': 1, 'community_organizer': 2, 'audience': 3}
    selected = set()
    for cohort in sorted(dataset['cohorts'], key=lambda row: row['cohort_id']):
        members = [user for user in dataset['users'] if user['cohort_id'] == cohort['cohort_id']]
        members.sort(key=lambda user: (user['user_id'] != source, user['user_id'] not in neighbors,
                                      role_order.get(user['role'], 3), user['user_id']))
        selected.update(user['user_id'] for user in members[:4])
    dataset['users'] = [user for user in dataset['users'] if user['user_id'] in selected]
    dataset['relations'] = [edge for edge in dataset['relations']
                            if edge['source_user_id'] in selected and edge['target_user_id'] in selected]
    dataset['dataset_id'] = f'synthetic-yunnan-qwen24-v1-{seed}'
    dataset['data_version'] = f'qwen24-induced-v1-seed-{seed}'
    dataset['provenance']['description'] = (
        '云南旅游本地千问小规模合成演示：从原240名虚构用户中按6个圈层各取4人，保留其诱导子图。'
        '确定性优先选择初始发布者的邻接用户和不同角色，便于检验传播；不按模型结果挑选，不是随机人口样本。'
        '全部内容、态度、关系和参数为合成假设，未经真实云南旅游数据校准。'
    )
    metadata = dataset['metadata']
    metadata['generator_version'] = 'qwen24-demo-data-1.0'
    metadata['qwen_subset'] = {'source_dataset_id': original_id, 'source_population': 240,
                               'selected_user_ids': sorted(selected), 'per_cohort': 4,
                               'selection': 'publisher_neighbors_then_role_then_id',
                               'relations': 'induced_subgraph_without_new_edges',
                               'outcome_selected': False}
    metadata['runtime_feature_usage'] = (
        '本地qwen2.5:7b读取本人角色、活跃度、兴趣、轮初态度、已见帖子、检索记忆与规则反思，选择行为。'
        '接触、冷却上限、来源核验、模板发表和Deffuant数值态度更新由程序执行。'
    )
    metadata['agent_inputs'].update(
        role='合成角色作为本地千问决策上下文，不代表特定角色必然赞同或反对',
        activity_level='合成活跃度作为决策上下文；不另行加权接触概率',
        interests='兴趣标签用于结构化记忆检索，也提供给本地千问作行为决策参考',
    )
    metadata['scenario_assumptions'] = [
        line for line in metadata['scenario_assumptions']
        if 'Agent另以角色' not in line
    ] + ['本版使用24人诱导子图控制本地推理耗时；缺失的其他216名用户不在本次任务的统计分母内。',
         '本地大模型仅决定行为与简短理由；反思仍是规则摘要，帖文仍为规则模板。']
    for user in dataset['users']:
        user['profile']['description'] = (
            '云南背景的虚构账号。角色、活跃度、兴趣及个人已见消息作为本地千问决策输入；'
            '数值态度、接触和冷却由程序管理。地区和职业描述不另作为态度推断依据。'
        )
    dataset = validate_dataset(dataset)
    request.update(dataset_id=dataset['dataset_id'], engine=OLLAMA_ENGINE, steps=6,
                   scenario_name='云南旅游千问24用户合成演示', llm_parameters=dict(LLM_DEFAULTS))
    request['agent_parameters']['max_posts_per_agent'] = 2
    return dataset, validate_simulation(request, dataset)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed', type=int, default=DEFAULT_SEED)
    parser.add_argument('--output-dir', type=Path, default=Path(__file__).resolve().parent / 'data')
    args = parser.parse_args(argv)
    dataset, request = build_qwen_demo(args.seed)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for name, payload in [('sample_qwen_dataset.json', dataset), ('sample_qwen_simulation.json', request)]:
        (args.output_dir / name).write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    print(json.dumps({'dataset_id': dataset['dataset_id'], 'users': len(dataset['users']),
                      'relations': len(dataset['relations']), 'engine': request['engine']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
