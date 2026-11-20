> 2026-11-18 更新：维护版网页已加入POSIM三阶段BDI，原单次决策保留为对照；可通过JSON接口替换1～500人的画像。身份描述、心理倾向、初始观点和情绪字段及实际作用见 [BDI与用户画像接入](docs/POSIM-BDI与用户画像接入.md)。旧任务不补造BDI记录；原单次模型或规则机制的描述仍仅适用于对应模式。

# 课题二 Demo · Agent 交接

更新于 2026-11-18。本文面向接手本仓库的 agent 和协作者。路径和命令均以仓库根目录为起点。记录的代码基线为 `codex/qwen500-natural` 分支的 `227cc94`，后续以当前分支的代码和接口契约为准。本次同步记录完整工作区参考工程的清理和方法保留。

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

完整的「舆论传播」工作区保留抖音推荐实验和 POSIM 复现，当前推进根目录抖音的观看、点赞、评论与推荐反馈闭环。11 月 18 日按用户要求移除了 Generative Agents、OASIS、NDlib 的独立参考工程。本 Demo 不导入这些工程，独立实现的 IC、Agent 与推荐继续保留。

完整方法保留说明见工作区根目录 `AGENT_HANDOFF.md` 第 5 节，核心如下：

- Generative Agents：个人记忆、相关经历检索、带依据的反思与计划。当前 Demo 借鉴组织方式，不等于复现小镇及论文效果。[论文](https://arxiv.org/abs/2304.03442)
- OASIS：用户决策与平台推荐、动作执行和状态更新分开，用户只读取已见信息。观看时长等须另行适配。[论文](https://arxiv.org/abs/2411.11581)
- NDlib：用显式状态和简单规则构造对照，区分 IC 激活与展示、观看、互动；本 Demo 的 IC 不依赖上游安装。[官方 IC 文档](https://ndlib.readthedocs.io/en/latest/reference/models/epidemics/IndependentCascades.html)

POSIM 天价耳环是单独的研究实验，`ebdi` 组已保存 55／276 步，第 56 步遇到 HTTP 402 后中断。接手复现时，向完整工作区的维护者取得根目录交接说明和该组检查点，再按原输入与模型配置续跑。前 55 步的结果用于阶段分析，复现结论需注明窗口和数据口径。

继续交接时记录分支与提交、测试结果、产出位置，以及下一步所需的数据或环境。本机任务、运行日志和 API 密钥按既有约定留在本地。[协作约定](CONTRIBUTING.md#哪些文件可以提交)

2026-11-18 参考工程清理后再次运行 222 项离线测试，全部通过；本地 HTTP 验收受连接权限限制未完成，未调用真实模型。本轮仅修改本仓库交接文档，未自动提交或推送。

## 本轮POSIM BDI接入（2026-11-18）

用户确认的实际目标是本维护版500人网页Demo。bdi_policy.py为独立的标准库适配，不导入外层POSIM工程；api_policy.py复用现有模型请求、纠错、审计和取消。新网页默认三阶段，历史API省略decision_architecture时仍走direct；具体字段见前述接入说明。画像扩展字段经输入校验后，仅在BDI模式进入个人上下文。

agents保存当前状态与各次三阶段轨迹，运行审计新增stage/stage_output；元数据记录认知版本及提示版本，OpenAPI升至2.1.0。身份和心理倾向稳定，事件观点与情绪可更新；数值态度仍由环境更新，帖子仍为模板。失败或取消不提交半成品认知，不声称复现整套POSIM。

验证：230项离线测试、6项专用HTTP检查通过；独立浏览器以模型替身完成三用户BDI与direct对照、画像导入、历史恢复与移动端宽度检查。未调用付费模型，未自动运行真实500人。原有交接修改保留，未提交或推送。

## 本轮Hawkes与昼夜节律接入（2026-11-18）

维护版500人网页默认新增`hawkes_circadian_v1`上线调度，API省略或off沿用原模式。`activity_model.py`以个人活跃度、实际帖子指数激励和24小时系数计算窗口上线概率，是独立适配的离散窗口近似；必须有限时长。`agent_model.py`统一控制分享接收、推荐和决策的在线集合，离线分享暂存，下次上线尝试，过期待办也等待上线；只有实际发表的帖子增加后续激励。推荐不再重复抽样上线。在线不等于曝光或发帖，参数未经真实日志校准。

网页增加参数和活跃记录，API2.2.0新增activity子资源及bundle输出；旧任务不补造记录。字段、公式、对照、源码和样例见 [Hawkes与昼夜节律说明](docs/Hawkes与昼夜节律说明.md)。242项离线测试、6项HTTP验收通过；浏览器以模型替身验证BDI合用、在线约束、昼夜变化、历史恢复、关闭对照及移动端布局。未调用真实模型或自动运行真实500人任务，未提交或推送。
