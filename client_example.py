#!/usr/bin/env python3
"""课题三调用示例：导入课题一数据，提交方案，读取并保存仿真结果。"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def api(base_url: str, path: str, payload: dict | None = None) -> dict:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    request = urllib.request.Request(base_url.rstrip("/") + path, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            error = json.loads(raw).get("error", {})
            message = error.get("message", raw)
            field = error.get("field")
            if field:
                message = f"{message}（字段：{field}）"
        except (json.JSONDecodeError, AttributeError):
            message = raw
        raise RuntimeError(f"接口返回 HTTP {exc.code}：{message}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"无法连接 {base_url}，请先启动演示服务。{exc.reason}") from exc


def read_object(path: Path) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"无法读取 JSON 文件 {path}：{exc}") from exc
    if not isinstance(payload, dict):
        raise RuntimeError(f"JSON 文件 {path} 的最外层必须是对象。")
    return payload


def save_json(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8765", help="演示服务地址")
    parser.add_argument("--dataset", type=Path, default=ROOT / "data" / "sample_qwen_dataset.json", help="课题一标准数据 JSON，默认使用千问24用户样例")
    parser.add_argument("--request", type=Path, default=ROOT / "data" / "sample_qwen_simulation.json", help="课题三候选方案 JSON，默认使用本机千问方案")
    parser.add_argument("--output", type=Path, default=ROOT / "output" / "client_example", help="结果保存目录，每次运行新建 job_id 子目录")
    parser.add_argument("--timeout", type=float, default=1800, help="等待任务完成的最长秒数，本地推理可能需要数分钟")
    args = parser.parse_args(argv)
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout 必须是大于 0 的有限秒数")
    try:
        dataset = read_object(args.dataset)
        scenario = read_object(args.request)
        print("1/4 导入课题一数据……")
        imported = api(args.base_url, "/api/v1/datasets", dataset)
        scenario["dataset_id"] = imported["dataset_id"]
        print(f"    数据集：{imported['dataset_id']}；来源类型：{imported['data_kind']}")

        print("2/4 提交课题三候选发布方案……")
        submitted = api(args.base_url, "/api/v1/simulations", scenario)
        job_id = submitted["job_id"]
        safe_id = urllib.parse.quote(job_id, safe="")
        status_path = "/api/v1/simulations/" + safe_id
        print(f"    任务编号：{job_id}")

        print("3/4 等待仿真完成……")
        deadline = time.monotonic() + args.timeout
        displayed_calls = -1
        while True:
            status = api(args.base_url, status_path)
            state = status["status"]
            progress = status.get('llm_progress')
            if progress and progress['completed_calls'] != displayed_calls:
                displayed_calls = progress['completed_calls']
                print(f"    本地千问：已完成 {displayed_calls} 次调用；上限 {progress['max_calls']}。", flush=True)
            if state == "completed":
                break
            if state == "failed":
                error = status.get("error") or {}
                raise RuntimeError(f"仿真任务失败：{error}")
            if time.monotonic() >= deadline:
                raise RuntimeError(f"等待任务超时。任务仍可用编号 {job_id} 查询。")
            time.sleep(0.2)

        print("4/4 获取课题三需要的数据接口结果……")
        results = {name: api(args.base_url, f"{status_path}/{name}") for name in ("timeseries", "graph", "cohorts", "bundle")}
        for name in ('opinions', 'agents', 'propagation', 'llm'):
            if name in status.get('outputs', {}):
                results[name] = api(args.base_url, f"{status_path}/{name}")
        output_dir = args.output.expanduser().resolve() / job_id
        output_dir.mkdir(parents=True, exist_ok=False)
        save_json(output_dir / "import_response.json", imported)
        save_json(output_dir / "submitted_request.json", scenario)
        save_json(output_dir / "status.json", status)
        for name, payload in results.items():
            save_json(output_dir / f"{name}.json", payload)
        summary = results["bundle"]["summary"]
        print(f"完成：模拟激活 {summary['total_activated_users']} / {summary['population_users']} 个节点。")
        print(f"结果目录：{output_dir}")
        if 'opinions' in results:
            print(f"态度变化：{summary['opinion_changed_users']} 人；平均态度 {summary['initial_mean_opinion']:.3f} → {summary['final_mean_opinion']:.3f}。")
        if 'simulated_duration_minutes' in summary:
            print(f"仿真时长：{summary['simulated_duration_minutes']:g} 分钟；期末信息新鲜度 {summary['final_freshness_factor']:.1%}。")
        if 'agents' in results:
            print(f"用户 Agent：{len(results['agents']['items'])} 人；策略 {results['agents']['policy']}；帖子 {summary['total_posts']} 条；重复发表 {summary['repeated_publications']} 次。")
        if 'llm' in results:
            print(f"本地模型：{results['llm']['model']}；实际调用 {results['llm']['summary']['call_count']} 次。")
        print("说明：这是机制仿真，激活数不等于真实曝光或播放量；大模型仅在千问引擎参与行为决策，模型解释未经真实数据校准。")
        return 0
    except (RuntimeError, KeyError, ValueError, OSError) as exc:
        print(f"运行失败：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
