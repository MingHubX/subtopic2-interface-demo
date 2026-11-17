# 课题二 Demo · Agent 交接

更新于 2026-11-17。本文面向接手本仓库的 agent 和协作者。路径和命令均以仓库根目录为起点。记录的代码基线为 `codex/qwen500-natural` 分支的 `227cc94`，后续以当前分支的代码和接口契约为准。

## 项目和当前状态

本仓库是云南省融媒体项目子课题二的传播仿真 Demo。课题一提供标准数据、模态标签和适配后的内容。课题二模拟分享、信息流推荐与用户行为，向课题三提供传播路径、参与规模、圈层统计和时间曲线，供发布前预演及方案比较。当前使用合成云南旅游案例，主要用于工程联调和机制实验。[项目入口](README.md) · [任务书要求核对](docs/课题二要求核对.md)

- 默认 Web 样例包含 500 名合成用户、5,065 条有向关系、6 个圈层和 3 条内容。500 是输入规模，实际参与规模看每次任务的结果。24 人样例可用于外部 API 小规模验证，240 人样例用于规则 Agent 和历史兼容检查。[500 人样例](data/sample_qwen_dataset.json) · [合成数据说明](docs/云南旅游合成演示数据说明.md)
- Web 沿用 `ollama_agent_demo` 引擎 ID，实际通过 `api_policy.py` 调用所选外部模型服务，支持 OpenAI、DeepSeek 和通义千问。每次任务通过 `X-Model-Api-Key` 提供密钥。API 同时保留 `ic_demo`、`ic_deffuant_demo`、`local_agent_demo`。[外部 API 说明](docs/外部API-Agent接入说明.md)
- 网页新方案默认启用 `xiaohongshu_like_v1`。原关系分享继续运行，信息流推荐提供额外接触机会。旧 API 请求省略 `recommendation_parameters` 时沿用原关系传播。新记录以 `delivery_channel=share` 或 `recommendation` 区分渠道，历史 `relation` 表示旧版关系内推荐。[推荐机制](docs/小红书式推荐机制说明.md)
- 默认步长 30 分钟、话题半衰期 3 小时、模拟总时长 3 天。新鲜度从首发计算，分别影响分享接触概率与推荐展示后的打开概率。回放显示用户首次参与，完整帖子及其来源另看 `propagation.posts` 和 `propagation.edges`。[时间衰减](docs/时间衰减论文与实现说明.md) · [Agent 模型](docs/用户Agent模型说明.md)
- `propagation.impressions` 记录模拟展示，`propagation.observations` 记录成功接触。推荐打开可用 `impression_id` 回连展示。用户首次参与数和帖子数分别统计。真实曝光与播放等缺失指标保留 `null`。真实平台校准与独立回测、跨模态传播和跨平台机制仍待开展。

## 按任务找代码和材料

| 要接手的工作 | 先看这里 |
| --- | --- |
| 导入课题一数据 | [数据接入说明](docs/handoff/课题一数据接入与使用说明.md)、[输入 schema](docs/input.schema.json)、[校验逻辑](contracts.py)。先核对数据来源、授权、字段字典、统计窗口与空值口径。 |
| 与课题三联调 | [服务调用说明](docs/handoff/课题三仿真服务调用说明.md)、[OpenAPI](docs/openapi.json)、[请求示例](client_example.py)、[服务端](server.py)。先确认接口版本、数据与内容 ID，以及课题三可达的服务地址。 |
| 调整传播、态度或用户行为 | [引擎入口](model.py)、[态度引擎](opinion_model.py)、[Agent 仿真](agent_model.py)、[规则策略](agent_policy.py)、[外部模型策略](api_policy.py)。改动后检查来源证据、时间参数、历史结果兼容及规则／模型替身回归。 |
| 调整信息流、回放或历史任务界面 | [推荐引擎](xhs_recommendation.py)、[网页](web/index.html)、[服务端](server.py)。用相关测试核对渠道筛选、回放、任务恢复与结果读取。 |
| 修改 API 或能力声明 | [请求契约](contracts.py)、[能力声明](capabilities.py)、[接口文档生成](generate_contract_docs.py)、[接口说明](docs/接口说明.md)。同步检查接口文档、样例和测试。 |

课题一通过 `POST /api/v1/datasets` 导入数据。课题三通过 `POST /api/v1/simulations` 提交方案，收到 HTTP 202 后用 `job_id` 查询 `GET /api/v1/simulations/{job_id}`，完成后读取 `timeseries`、`graph`、`cohorts` 或 `bundle`。任务快照与结果保存在本机 `runtime/jobs/{job_id}/`，可用 `/?job={job_id}` 打开已有任务。仓库的合成样例可用于新环境联调。[交付联调说明](docs/handoff/课题二交付课题三接口联调说明.md)

## 本地运行和验证

服务使用 Python 3.10+ 标准库。`python3 launcher.py start` 可启动本机演示服务，默认地址为 `http://127.0.0.1:8765`，实际端口以启动输出为准。跨机器联调需要另行确认部署地址与访问方式。

接口验收会导入合成样例并创建任务，可用独立端口和临时运行目录进行。先启动专用服务。

```sh
python3 server.py --port 8877 --runtime "$(mktemp -d)"
```

在另一个终端执行验收。

```sh
python3 tests/test_http_acceptance.py --base-url http://127.0.0.1:8877
```

2026-11-17 在上述代码基线实跑了 222 项离线 Python 测试，均通过。浏览器、真实外部 API 与跨机器联调需以各自的运行记录为准。24 人 API 检查会实际调用模型服务；500 人长链和取消一致性的替身测试验证的是程序行为。离线分组、浏览器检查及 API 验收入口见 [协作约定](CONTRIBUTING.md#提交前检查)。

## 独立实验与协作记录

抖音推荐实验、Generative Agents 参考代码和 POSIM 复现位于完整的「舆论传播」工作区，Demo 可独立运行。POSIM 天价耳环是单独的研究实验，`ebdi` 组已保存 55／276 步，第 56 步遇到 HTTP 402 后中断。接手复现时，向完整工作区的维护者取得根目录交接说明和该组检查点，再按原输入与模型配置续跑。前 55 步的结果用于阶段分析，复现结论需注明窗口和数据口径。

继续交接时记录分支与提交、测试结果、产出位置，以及下一步所需的数据或环境。本机任务、运行日志和 API 密钥按既有约定留在本地。[协作约定](CONTRIBUTING.md#哪些文件可以提交)
