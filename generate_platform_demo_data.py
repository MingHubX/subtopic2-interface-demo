#!/usr/bin/env python3
"""Generate selectable platform-bound datasets for the web catalog."""

import argparse
import json
from copy import deepcopy
from pathlib import Path

from contracts import validate_dataset
from generate_demo_data import DEFAULT_SEED
from generate_qwen_demo_data import build_qwen_demo


def build_xiaohongshu_synthetic(seed=DEFAULT_SEED):
    """Adapt the maintained 500-user synthetic profile network to Xiaohongshu."""
    source, _request = build_qwen_demo(seed, population=500)
    dataset = deepcopy(source)
    dataset['dataset_id'] = f'synthetic-xiaohongshu-zhaotong-wedding-500-v2-{seed}'
    dataset['data_version'] = f'xiaohongshu-synthetic-profile-v2-seed-{seed}'
    dataset['platform'] = {
        'platform_id': 'xiaohongshu',
        'name': '小红书',
        'metadata': {
            'profile_source': 'synthetic',
            'recommendation_mode': 'xiaohongshu_public_v2',
            'empirically_calibrated': False,
        },
    }
    dataset['provenance']['description'] = (
        '小红书平台仿真的合成用户画像与关系网络样例。事件和待发布内容依据公开报道人工整理；'
        '500个用户、圈层、态度、兴趣、活跃度、关系和传播概率均由固定规则生成，不是真实小红书用户或日志。'
    )
    dataset['provenance'].setdefault('metadata', {}).update(
        catalog_data_kind='synthetic',
        platform_bundle='xiaohongshu',
        user_profile_source_kind='synthetic',
        recommendation_parameters_calibrated=False,
    )
    dataset.setdefault('metadata', {})['platform_binding'] = {
        'platform_id': 'xiaohongshu',
        'recommendation_mode': 'xiaohongshu_public_v2',
        'binding_version': 'platform-bundle-2',
    }
    return validate_dataset(dataset)


def main(argv=None):
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed', type=int, default=DEFAULT_SEED)
    parser.add_argument(
        '--output',
        type=Path,
        default=root / 'data' / 'synthetic' / 'xiaohongshu' / 'zhaotong_wedding_500.json',
    )
    args = parser.parse_args(argv)
    dataset = build_xiaohongshu_synthetic(args.seed)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(dataset, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
        encoding='utf-8',
    )
    print(json.dumps({
        'path': str(args.output),
        'dataset_id': dataset['dataset_id'],
        'platform_id': dataset['platform']['platform_id'],
        'users': len(dataset['users']),
        'relations': len(dataset['relations']),
    }, ensure_ascii=False))


if __name__ == '__main__':
    main()
