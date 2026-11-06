#!/usr/bin/env python3
"""Versioned 500-user timed demo and the historical 24-user fixture."""

import argparse
import json
from pathlib import Path

from contracts import LLM_DEFAULTS, OLLAMA_ENGINE, validate_dataset, validate_simulation

API_DEFAULTS = {'provider': 'deepseek', 'model': 'deepseek-flash'}
from generate_agent_demo_data import build_agent_demo
from generate_demo_data import DEFAULT_SEED


def _build_full_demo(seed):
    dataset, request = build_agent_demo(seed, population=500)
    source_id = dataset['dataset_id']
    dataset['dataset_id'] = f'synthetic-yunnan-qwen500-v2-{seed}'
    dataset['data_version'] = f'qwen500-natural-v1-seed-{seed}'
    dataset['provenance']['description'] = (
        '云南旅游外部API 500用户合成演示：重新按固定规则生成500个不同账号与其有向关系，'
        '包含6个不等规模圈层和正面、中性、负面评价；不是复制用户或抽取24人子集。'
        '全部内容、画像、态度、关系和概率均为合成假设，不是真实平台样本，未经实证校准。'
    )
    metadata = dataset['metadata']
    metadata['generator_version'] = 'qwen500-demo-data-2.0'
    metadata['qwen_population'] = {'source_dataset_id': source_id, 'users': 500,
                                   'network': 'newly_generated_500_user_network', 'outcome_selected': False}
    metadata['runtime_feature_usage'] = (
        '外部模型 API 读取本人画像、态度、已见消息和记忆选择行为；环境管理接触、来源核验、冷却与数值态度。'
        '自然传播不设轮数、深度和模型调用总数上限，直到无新帖与待办或用户主动停止。'
    )
    metadata['agent_inputs'].update(
        role='合成角色作为外部模型行为上下文，不代表某类身份必然赞同或反对',
        activity_level='合成活跃度作为决策上下文，不额外加权接触概率',
        interests='兴趣标签用于记忆检索和外部模型决策参考',
    )
    metadata['scenario_assumptions'] = [line for line in metadata['scenario_assumptions'] if 'Agent另以角色' not in line] + [
        '500人是本次导入用户数，不代表500人都会实际参与传播。',
        '不设置传播层数和总轮数上限；个人发表上限和冷却仍是行为约束，手动停止保留部分结果。',
        '外部模型只选择行为和简短依据，反思与发表正文仍由程序规则生成。',
    ]
    for user in dataset['users']:
        user['profile']['description'] = (
            '云南背景的虚构账号；角色、活跃度、兴趣和本人已见消息作为千问决策输入。'
            '地区、职业描述不单独作为态度推断依据；数据未经真实人群校准。'
        )
    dataset = validate_dataset(dataset)
    # Preserve the original dataset identity and provenance for saved imports;
    # the stopping condition belongs to this run's request, not the input data.
    request.pop('steps', None)
    request['time_parameters']['duration_minutes'] = 3 * 24 * 60.0
    request.update(dataset_id=dataset['dataset_id'], engine=OLLAMA_ENGINE,
                   run_until_extinct=False, scenario_name='云南旅游外部API500用户定时传播演示',
                   llm_parameters={**LLM_DEFAULTS, **API_DEFAULTS, 'max_calls': None})
    request['agent_parameters']['max_posts_per_agent'] = 2
    return dataset, validate_simulation(request, dataset)


def build_qwen_demo(seed=DEFAULT_SEED, *, population=500):
    if type(population) is not int:
        raise ValueError('Qwen demo population must be an integer')
    if population == 500:
        return _build_full_demo(seed)
    if type(population) is not int or population != 24:
        raise ValueError('Qwen demo population must be 24 or 500')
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
    dataset['dataset_id'] = f'synthetic-yunnan-qwen24-v2-{seed}'
    dataset['data_version'] = f'qwen24-induced-v1-seed-{seed}'
    dataset['provenance']['description'] = (
        '云南旅游外部API小规模合成演示：从原240名虚构用户中按6个圈层各取4人，保留其诱导子图。'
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
        '外部模型 API 读取本人角色、活跃度、兴趣、轮初态度、已见帖子、检索记忆与规则反思，选择行为。'
        '接触、冷却上限、来源核验、模板发表和Deffuant数值态度更新由程序执行。'
    )
    metadata['agent_inputs'].update(
        role='合成角色作为外部模型决策上下文，不代表特定角色必然赞同或反对',
        activity_level='合成活跃度作为决策上下文；不另行加权接触概率',
        interests='兴趣标签用于结构化记忆检索，也提供给外部模型作行为决策参考',
    )
    metadata['scenario_assumptions'] = [
        line for line in metadata['scenario_assumptions']
        if 'Agent另以角色' not in line
    ] + ['本版使用24人诱导子图控制模型调用耗时；缺失的其他216名用户不在本次任务的统计分母内。',
         '外部模型仅决定行为与简短理由；反思仍是规则摘要，帖文仍为规则模板。']
    for user in dataset['users']:
        user['profile']['description'] = (
            '云南背景的虚构账号。角色、活跃度、兴趣及个人已见消息作为外部模型决策输入；'
            '数值态度、接触和冷却由程序管理。地区和职业描述不另作为态度推断依据。'
        )
    dataset = validate_dataset(dataset)
    request.update(dataset_id=dataset['dataset_id'], engine=OLLAMA_ENGINE, steps=6,
                   scenario_name='云南旅游外部API24用户合成演示', llm_parameters={**LLM_DEFAULTS, **API_DEFAULTS})
    request['agent_parameters']['max_posts_per_agent'] = 2
    return dataset, validate_simulation(request, dataset)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed', type=int, default=DEFAULT_SEED)
    parser.add_argument('--population', type=int, choices=[24, 500], default=500)
    parser.add_argument('--output-dir', type=Path, default=Path(__file__).resolve().parent / 'data')
    args = parser.parse_args(argv)
    dataset, request = build_qwen_demo(args.seed, population=args.population)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    prefix = 'sample_qwen' if args.population == 500 else 'sample_qwen24'
    for name, payload in [(prefix + '_dataset.json', dataset), (prefix + '_simulation.json', request)]:
        (args.output_dir / name).write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    print(json.dumps({'dataset_id': dataset['dataset_id'], 'users': len(dataset['users']),
                      'relations': len(dataset['relations']), 'engine': request['engine']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
