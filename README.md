# 课题二输入输出接口演示

这是用于两人共同开发的 GitHub 协作目录，Python服务需要Python 3.10+标准库；本版还需要本机Ollama及已安装的qwen2.5:7b，无需云端API密钥。开始共同开发前请阅读 [GitHub 协作入门](docs/GitHub协作入门.md) 和 [修改约定](CONTRIBUTING.md)；上传范围见 [上传文件说明](docs/上传文件说明.md)。

了解 Demo 的技术、参考论文、数据来源和运行方法，请阅读 [简易手册](docs/简易手册.md)。

这个 Demo 跑通两个交付边界：课题一提供标准数据，课题三提交发布方案并通过接口取得仿真结果。当前演示为**云南旅游正负面舆论的合成案例**：围绕同一条虚构旅游线路，设置正面、中性观望和负面评价，不指真实景区、商家或实际投诉。真实数据来源仍待确认。

本版页面固定使用本机千问 Agent 引擎 `ollama_agent_demo`（`ollama-agent-demo-1.0`）。各用户保留独立记忆与上下文，共享同一份 `qwen2.5:7b` 模型权重。模型只根据本人已见信息选择行为并给出简短依据；环境负责来源核验、冷却、上限、模板发表和Deffuant数值态度更新，反思仍是规则摘要。历史三类引擎保留API和已完成结果兼容，页面只有一个入口。模型服务固定本机11434，不自动下载或调用云模型。

信息仍随首发时间衰减：默认每步30分钟、信息半衰期3小时，首发3小时后新鲜度50%，6小时后25%，按该比例降低接触概率。转发、反驳和评论均不重置话题年龄。时间尺度是未经真实平台日志校准的演示假设。[用户 Agent 模型说明](docs/用户Agent模型说明.md)介绍既有规则与路径证据；[千问接入说明](docs/千问本地Agent接入说明.md)介绍实际模型调用；[时间衰减说明](docs/时间衰减论文与实现说明.md)说明论文与当前半衰期的区别。

## 直接体验（macOS）

1. 双击本文件夹里的 **一键启动.command**，启动本机服务并打开网页。
2. 确认本机Ollama已运行并已安装 `qwen2.5:7b`；页面的模型检查只读取安装状态。点击 **加载千问 Agent 示例**，载入24名合成用户、6圈层、72条有向关系及3条内容。该输入从原240人场景明确抽取为版本化诱导子图，每圈4人，控制本地推理耗时。
3. 选择内容、发布者及参数，点击开始仿真；默认6步、每步30分钟、每人最多2帖，调用预算80次。页面显示当前用户与调用进度，本地推理可能需要数分钟。
4. 查看信息新鲜度、用户首次参与概览和完整帖子传播路径；选择用户查看其独立记忆、规则反思、待办及决策。展开课题三接口查看JSON或下载完整结果。
5. 改选其他发布用户，可在相同模型设定下再跑一遍。随机种子控制接触抽样；大模型重新推理可能不同，应同时保存实际请求和响应，不能以单次结果判断真实效果排序。

页面保留单一用户 Agent 态度传播模式。当前数值轴表示“对本合成云南旅游案例的总体评价”：−1为负面、0为中性观望、+1为正面，不推断全省人群看法。赞同／反驳针对所接触的消息，**赞同负面消息仍可能是负面评价**。输入与公式见 [态度模型说明](docs/态度模型说明.md)，数据生成、假设和结构审计见 [云南旅游合成演示数据说明](docs/云南旅游合成演示数据说明.md)。

网页支持搜索并勾选多个初始发布用户。曲线和传播图保持可读尺寸，较大图形在各自区域内滚动；修改输入后须重新应用，避免使用未确认的数据运行。

默认地址为 `http://127.0.0.1:8765`。如果端口被其他程序使用，启动器会选择空闲端口，并显示实际地址。再次双击会复用本目录已有服务。双击 **停止服务.command** 可停止；已完成任务和导入数据仍保留。

如果双击提示没有执行权限，可在终端运行 `zsh 一键启动.command`，或运行 `python3 launcher.py start`。Linux 使用 `python3 launcher.py start` 启动、`python3 launcher.py stop` 停止。

Windows 安装 Python 3.10+ 后，可双击 `启动服务.bat`，或在项目目录运行：

```powershell
py -3 server.py --port 8765
```

若没有 `py` 命令，改用 `python server.py --port 8765`。保留运行窗口，在浏览器打开 `http://127.0.0.1:8765`，按 Ctrl+C 停止。Windows 不使用依赖 Unix 文件锁的 `launcher.py`；该入口尚未在 Windows 电脑实测。端口被占用时，将 `8765` 改为另一个空闲端口，并相应修改浏览器地址及客户端的 `--base-url`。

该服务只监听本机回环地址，用于本机联调。上传 GitHub 后，每位协作者各自在自己的电脑运行；课题三运行在其他电脑且需要访问同一个服务时，还需要单独部署并确定访问方式。

课题一/三的详细接入说明见 [数据接入](docs/handoff/课题一数据接入与使用说明.md) 和 [服务调用](docs/handoff/课题三仿真服务调用说明.md)。

## 课题一提供什么

推荐以 `data/sample_qwen_dataset.json` 为小规模模板，原240人输入仍在 `data/sample_agent_dataset.json`，以 `docs/input.schema.json` 为机器可读结构。导入接口为 `POST /api/v1/datasets`，上传内容就是该JSON对象，不需要套额外字段。

| 字段 | 内容 | 当前用途 |
| --- | --- | --- |
| `schema_version` | 数据格式版本，目前为 `1.0` | 校验接口格式 |
| `dataset_id` / `data_version` | 数据集编号与数据版本 | 追溯输入与输出 |
| `provenance` | 来源类型、来源说明，可选来源名称 | 区分合成、观测及混合数据 |
| `platform` | 单个平台的编号和名称 | 标识模拟环境，暂未复刻真实推荐机制 |
| `event` | 事件编号、标题和事实锚点 | 保留事件事实；本版不生成或改写新闻 |
| `contents` | 适配后内容、模态标签及 `stance` | 本版所选内容必须有数值立场；正文和模态仍不参与行为计算 |
| `cohorts` | 圈层编号、名称 | 给圈层统计提供定义 |
| `users` | 用户编号、名称、主圈层、角色及 `opinion`，画像可选 | 每个用户必须有初始态度；Agent行为使用角色、profile.activity_level和profile.interests，其他背景字段不另加权 |
| `relations` | 有向影响关系及概率 | 基础 IC 为激活概率；态度引擎为一次模拟接触的概率 |
| `behavior_rules` / `metadata` | 可选规则和补充信息 | 预留元数据，当前不改变激活过程 |

`source_user_id -> target_user_id` 表示前者可影响后者，并非“前者关注后者”。如果数据是关注关系，需要先确认传播方向，再转换。输入概率是演示参数，真实概率仍需估计；缺失时不能凭空补成真实观测。

一个用户在本版中归入一个主圈层。圈层可能来自画像标注或网络社区划分，需要在来源说明中写清。最多500名用户、10000条关系、30个内容版本、100个圈层，单次请求最大4MB。

导入会检查编号重复、缺失引用、自环、重复边、概率范围、整数类型等。错误返回中文说明及字段位置。相同 `dataset_id` 与相同内容可以重复导入；相同编号对应不同内容会返回409。修改数据时请使用新的 `dataset_id` 并更新 `data_version`，避免历史结果的来源被覆盖。每次任务另存完整输入快照和内容哈希。

数据格式不匹配时，后续增加“原始数据到本JSON”的适配器，保持课题三接口不变。

## 课题三调用什么

| 方法与路径 | 用途 |
| --- | --- |
| `GET /api/v1/capabilities` | 调用前确认模型能力、计算字段、指标口径与未实现功能 |
| `POST /api/v1/simulations` | 提交方案，返回任务编号，HTTP 202 |
| `GET /api/v1/simulations/{job_id}` | 查询状态、进度、输入参数及完成摘要 |
| `GET /api/v1/simulations/{job_id}/timeseries` | 逐步新增与累计节点激活曲线 |
| `GET /api/v1/simulations/{job_id}/graph` | 节点及本次成功激活边 |
| `GET /api/v1/simulations/{job_id}/cohorts` | 各圈层人数、激活人数、激活比例 |
| `GET /api/v1/simulations/{job_id}/opinions` | 态度引擎的用户态度、逐轮统计和更新记录 |
| `GET /api/v1/simulations/{job_id}/agents` | 用户记忆、规则反思、待办与行为记录 |
| `GET /api/v1/simulations/{job_id}/propagation` | 完整帖子、接触证据和传播路径 |
| `GET /api/v1/simulations/{job_id}/llm` | 实际模型请求／响应、耗时及token统计 |
| `GET /api/v1/simulations/{job_id}/bundle` | 下载包含参数和元数据的完整结果 |

推荐输入和方案见 `data/sample_qwen_dataset.json`、`data/sample_qwen_simulation.json`，页面和默认客户端明确提交 `engine=ollama_agent_demo`。模型固定qwen2.5:7b；每次请求超时默认60秒、温度0.2、输出上限384 token，任务最多80次调用（含格式纠正重试）。参数范围和失败含义见[千问接入说明](docs/千问本地Agent接入说明.md)。新引擎补齐态度、时间及Agent默认参数；所选内容必须有stance、每位用户必须有opinion，缺失不补为中立。旧API省略engine仍按基础IC处理。

任务状态为 `queued`、`running`、`completed`、`failed`。只有 `completed` 后才能读取完整结果；提前取结果返回409，不存在的任务返回404。若运行中服务被意外终止，重启后该任务标为失败，可重新提交；已经完成的结果仍可查询。

无需网页的课题三调用示例：

```sh
python3 client_example.py --base-url http://127.0.0.1:8765
```

脚本默认导入千问24人样例、提交本机千问方案、轮询状态，读取激活曲线、用户图、圈层、态度、Agent记忆及完整帖子路径，并下载完整JSON。结果按每次 `job_id` 分目录保存到 `output/client_example/`，不会覆盖之前结果。使用其他数据时传入 `--dataset` 和 `--request`。默认端口发生变化时，替换 `--base-url`。

机器可读接口说明为 `docs/openapi.json`，也可通过服务的 `/api/v1/openapi.json` 读取。详细字段说明见 `docs/接口说明.md`。

## 结果怎样解释

每条新帖在下一轮沿作者的有向关系尝试模拟接触。用户只根据自己的画像、已接触消息及检索记忆作出行为决策，可阅读、忽略、赞同传播、反驳或评论；冷却期间可保留待办。每条非种子帖都引用该作者实际收到的来源帖子和接触记录，环境核验后写入完整路径。用户可以多次发表；首次参与的父边另存作人数概览。

第0步含初始发布节点。请求12步时，返回第0至12步的曲线；传播提前停止后，剩余步数补零新增。`peak_step` 计算发布后新增激活人数的峰值，不包含第0步；没有后续新增时为 `null`。

Agent把过程分为模拟接触、记忆检索与行为决策、同步态度更新。已参与用户仍可接触、改变态度并在上限内再次发表。同轮态度更新仅执行一次；规则反思是已有消息的证据摘要，不会再额外修改数值态度。图中的首次参与用户数与完整帖子数应分别统计。

**节点激活和赞同／反驳行为均为模拟代理，不是实际曝光、阅读、转发、播放或完播。** 真实曝光和播放字段为 `null`，不能补成0。圈层激活率以导入用户为分母；空圈层比例为 `null`，显示为“—”。页面将轮次按设定时长换算为仿真分钟／小时，不能据此解释为真实时间预测，也不同于程序计算耗时。

新鲜度为 `2**(-elapsed_minutes/half_life_minutes)`，种子在第0步首发；第k步接触使用 `k*step_minutes` 的话题年龄。转发和反驳不会重置年龄。衰减仅乘在关系的接触概率上；接触成功后仍使用原有态度更新与传播规则，不让用户态度随时间自动归零。历史 `ic_deffuant_demo` 请求完全省略 `time_parameters` 时保持旧的抽象轮次行为；新用户 Agent 引擎始终补齐仿真时钟。

即使输入标为真实观测数据，输出仍是 `result_kind=simulation`。千问读取本人已见帖子文本和结构化画像作行为判断，其解释未经真实人群校准；程序不执行事实核验，不根据地区或职业推断态度。角色、活跃度与兴趣提供给模型，α/β为提示偏好（两者都为0时禁止表达），ε/μ仍控制程序数值态度更新。发表文字继续使用模板，不是千问生成的自由评论。

后续仍需实证校准参数并验证文本决策，再按数据条件扩展大模型评论正文与反思、平台曝光机制及真实数据回测。本版不包含策略寻优、跨平台仿真或自动校准。

对照任务书的逐项核对见 [课题二要求核对](docs/课题二要求核对.md)。当前只能说明输入输出工程原型可联调，尚不满足课题二全部研究与验证要求。

## 文件与验证

| 路径 | 用途 |
| --- | --- |
| `data/` | 当前Agent合成输入与请求，以及旧态度／基础IC回归样例 |
| `generate_demo_data.py` | 用固定种子重建态度传播输入、请求和审计报告 |
| `contracts.py` | 数据与方案校验 |
| `model.py` | 引擎入口、基础 IC 与结果统计 |
| `opinion_model.py` | 历史态度引擎，有界信任更新与立场相关传播 |
| `agent_model.py` / `agent_policy.py` | 用户独立记忆、规则策略、待办与有证据的帖子路径；未来策略接口 |
| `generate_agent_demo_data.py` | 保留240人规则Agent样例 |
| `generate_qwen_demo_data.py` | 从240人场景确定性派生24人千问小样例 |
| `ollama_policy.py` | 本机千问结构化决策、超时预算及实际调用审计 |
| `server.py` | 输入、异步任务、持久化和输出接口 |
| `web/` | 演示网页 |
| `docs/` | 数据结构、接口说明、OpenAPI |
| `client_example.py` | 课题三无网页调用示例 |
| `runtime/jobs/{job_id}/` | 每次任务的输入快照、参数、状态和完整结果 |
| `output/` | 调用样例输出和验收材料 |

开发或检查时可在本目录运行：

```sh
python3 -m unittest discover -s tests -p test_model.py -v
python3 -m unittest discover -s tests -p test_opinion_model.py -v
python3 -m unittest discover -s tests -p 'test_time*.py' -v
python3 -m unittest discover -s tests -p 'test_agent*.py' -v
python3 -m unittest discover -s tests -p 'test_ollama*.py' -v
python3 tests/test_http_acceptance.py --base-url http://127.0.0.1:8765
```

HTTP验收前须启动服务。命令行启动可以用 `python3 launcher.py start --no-browser`，或 `python3 server.py --port 8765` 前台运行。前台运行用 Ctrl+C 停止。

本模型机制参考 [NDlib 的 IndependentCascadesModel](https://github.com/GiulioRossetti/ndlib/blob/master/ndlib/models/epidemics/IndependentCascadesModel.py)。本版代码为独立实现，没有复制上游源文件；本 Demo 的运行不需要下载 NDlib 或其他参考仓库。

千问连接、模型缺失、超时、预算耗尽或非法输出会明确失败，不自动退回规则。模型选择不是发表概率估计，Qwen首次参与边的 `probability`／`action_probability` 为 `null`（未估计），不能补成0或1。每个实际调用及失败记录保存在任务目录；完整结果含 `llm`。固定随机种子不保证重新推理完全一致，保存的真实请求和响应用于审计。

独立真实模型验收可运行 `python3 tests/run_qwen_smoke.py --base-url http://127.0.0.1:8765`，会使用本机模型并保存证据到 `output/qwen_validation/`。离线单测不推理，六组浏览器回归使用明确的测试适配／mock；真实运行与mock结果分别记录。
