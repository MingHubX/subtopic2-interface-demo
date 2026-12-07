> 2026-11-18 更新：维护版网页已加入POSIM三阶段BDI，原单次决策保留为对照；可通过JSON接口替换1～500人的画像。身份描述、心理倾向、初始观点和情绪字段及实际作用见 [BDI与用户画像接入](POSIM-BDI与用户画像接入.md)。旧任务不补造BDI记录；原单次模型或规则机制的描述仍仅适用于对应模式。

# 外部模型 API Agent 接入与调用记录

适用引擎：`ollama_agent_demo`。这个 ID 是历史名称，**本机 Ollama 调用已移除**；当前唯一模型路径是页面列出的外部模型 API（OpenAI / DeepSeek / 通义千问）。旧任务中保存的 `provider=ollama` 结果仍可只读查看，但不能用旧请求重新运行。

## 接入范围

| 部分 | 当前执行方式 |
|---|---|
| 信息接触 | 程序沿有向关系投递新帖，基础接触概率乘原始话题新鲜度 |
| 行为决策 | POSIM BDI按活跃用户和时间步汇总本步接触；直接对照模式逐条接触；模型在本人已见证据范围内选择行为 |
| 来源与动作约束 | 程序核验本人接触记录、来源时间和冷却间隔 |
| 已记录计划 | 到期由程序核验并执行，不再让模型重复决定已经确定的计划 |
| 数值态度 | 仍按轮初态度执行一次 Deffuant 思想的单向有界信任更新 |
| 规则反思 | 仍是已见证据的规则摘要，未改为模型生成的心理推理 |
| 发表正文 | 仍采用可辨认的规则模板，未让模型生成新新闻事实或自由评论 |

模型接入借鉴 [Generative Agents](https://arxiv.org/abs/2304.03442) 的独立经历、记忆与行动组织思路，没有复现原论文小镇环境或行为可信度实验。

## 请求参数与密钥

`llm_parameters` 只适用于 `ollama_agent_demo`，且 `provider`、`model` 必填：

```json
{
  "llm_parameters": {
    "provider": "deepseek",
    "model": "deepseek-flash",
    "max_calls": null,
    "timeout_seconds": 60,
    "temperature": 0.2,
    "max_output_tokens": 384
  }
}
```

| 字段 | 规则 |
|---|---|
| `provider` | 必填；`openai`、`deepseek` 或 `qwen`。`ollama` 会返回 422，因为本机调用已移除 |
| `model` | 必填；1–100 位字母、数字或 `. _ : / -`；由调用方按服务商填写 |
| `max_calls` | null 或 1–500 整数；null 表示不设本任务总调用上限 |
| `timeout_seconds` | 5–180 整数，默认 60 |
| `temperature` | 0–1 有限数值，默认 0.2 |
| `max_output_tokens` | 128–1024 整数，默认 384 |

`POST /api/v1/simulations` 还必须携带请求头：

```text
X-Model-Api-Key: <所选服务商的 API 密钥>
```

服务端只接受页面列出的固定服务商端点，不接受任意 URL、代理地址或模型下载地址。密钥只在本次任务的进程内存中使用；不写入请求快照、`llm_calls/` 审计、结果或浏览器存储。任务提交后页面会清空密钥输入框；修改输入或重新加载历史任务不会恢复密钥。

## 模型输出与审计

- 关系分享成功或推荐展示后打开都会形成成功接触。POSIM BDI把同一活跃用户同一步的全部成功接触合成一个感知批次，`trigger_memory_ids`记录该批次；直接决策模式仍以`trigger_memory_id`逐条处理。
- POSIM每个用户—时间步感知批次依次执行Belief、Desire、Intention，正常为三次请求；批次中有多条接触也不重复三阶段。跨用户按阶段并发：先完成全部Belief，再处理Desire，最后处理Intention，每阶段最多16个并发请求。只迁入该认知和调用机制，不替换现有传播与推荐环境。输出纠错会增加实际请求。
- 同一步内仍只允许同一用户发表一次。到期计划先由环境执行，不重复调用模型；已有计划时本步认知链仍可处理新感知，但公开动作限制为阅读或忽略。
- 模型返回严格四字段 JSON：`action`、`source_memory_id`、`evidence_memory_ids`、`reason`。
- 来源和证据只能来自本次允许集合；证据必须包含所选来源；理由 1–120 字。
- 仅“证据漏列自己选中的已知来源”可机械补全，保留修复前后记录；其他错误带字段反馈重试，单次决策最多 3 次实际请求。
- 3 次仍无效则 `validation_skip`：不发表、不创建计划、不退回规则，继续其他用户。跳过会改变后续传播，必须与结果一起报告。
- 连接失败、密钥无效、服务商 HTTP 错误、超时和有限预算耗尽仍明确失败；不会用规则结果冒充模型决策。
- `GET /api/v1/simulations/{job_id}/llm` 和 `bundle.llm` 提供提供方、模型名、端点、提示词版本、每次请求/响应、耗时、token、纠正/重试/跳过计数；不包含密钥或请求头。
- 模型选择不是转发概率估计；首次参与边的 `probability`/`action_probability` 为 `null`，`probability_kind=not_estimated`。

## 隐私、费用与边界

- 请求文本和合成用户画像会发送给所选第三方服务，可能产生费用；使用前请阅读该服务商的隐私与计费条款。
- 不要填入真实个人数据或生产密钥；本项目只保存调用记录，不保存密钥。
- 外部模型的文本判断尚未经真实数据验证；不代表真实心理、情绪或经过校准的云南人群行为。
- 固定随机种子控制程序中的接触等随机过程，但不能保证外部模型逐字重现；应保存模型摘要（若提供）、提示词版本、参数和实际返回。
- 本版不包含事实核验、模态理解、跨平台、真实平台推荐或自动校准；模拟路径不等于真实曝光、转发或因果链。

## 从旧本机版本迁移

1. 旧任务仍可通过历史记录查看；其 `llm.provider=ollama`、`agent_policy=compatible_api` 只表示历史结果，当前代码不再产生这些值。
2. 旧请求如果省略 `provider`/`model` 或写 `provider=ollama`，会返回 422；请按上表补 `provider`、`model`，并通过 `X-Model-Api-Key` 提交密钥。
3. 样例 `data/sample_qwen_simulation.json` / `sample_qwen24_simulation.json` 已改为 `provider=deepseek`、`model=deepseek-flash`；运行前设置 `DEMO_MODEL_API_KEY` 或传 `--api-key`。
4. `GET /api/v1/local-model-status` 已移除；调用前请直接确认所选外部服务可访问。
