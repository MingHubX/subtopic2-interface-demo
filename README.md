# 课题二输入输出接口演示

这是用于两人共同开发的 GitHub 协作目录，需要 Python 3.10+，不需要第三方依赖或 API 密钥。开始共同开发前请阅读 [GitHub 协作入门](docs/GitHub协作入门.md) 和 [修改约定](CONTRIBUTING.md)；上传范围见 [上传文件说明](docs/上传文件说明.md)。

了解 Demo 的技术、参考论文、数据来源和运行方法，请阅读 [简易手册](docs/简易手册.md)。

这个 Demo 跑通两个交付边界：课题一提供标准数据，课题三提交发布方案并通过接口取得仿真结果。数据来源暂未确定，所以先附一份明确标为合成的样例；以后按同一格式接入真实数据。

默认引擎为独立实现的简化独立级联模型 `ic_demo`；另可选择 `ic_deffuant_demo`，按用户态度和内容数值立场模拟赞同／反驳传播，并借鉴 Deffuant 的有界信任思想更新态度。两种引擎都只用 Python 标准库，没有调用 NDlib、OASIS 或大模型。Python 3.10 及以上可运行。

## 直接体验（macOS）

1. 双击本文件夹里的 **一键启动.command**，启动本机服务并打开网页。
2. 点击 **使用示例数据**，导入36名模拟用户、3个圈层和128条有向影响关系。
3. 选择待发内容和发布用户，点击开始仿真。
4. 查看节点激活曲线、模拟激活图、圈层统计，展开课题三接口查看JSON或下载完整结果。
5. 改选其他发布用户，可在相同模型设定下再跑一遍。固定随机种子用于复现演示，不代表真实效果排序。

体验态度功能时，点击 **体验态度模型**，选择带初始态度的合成样例，设置可接受观点差距、态度调整幅度和两类传播系数后运行。结果增加逐轮平均态度、用户初始／最终态度，以及模拟赞同和反驳传播数量。输入要求、更新公式和模型边界见 [态度模型说明](docs/态度模型说明.md)。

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

先以 `data/sample_dataset.json` 为输入模板，以 `docs/input.schema.json` 为机器可读结构。导入接口为 `POST /api/v1/datasets`，上传内容就是该JSON对象，不需要套额外字段。

| 字段 | 内容 | 当前用途 |
| --- | --- | --- |
| `schema_version` | 数据格式版本，目前为 `1.0` | 校验接口格式 |
| `dataset_id` / `data_version` | 数据集编号与数据版本 | 追溯输入与输出 |
| `provenance` | 来源类型、来源说明，可选来源名称 | 区分合成、观测及混合数据 |
| `platform` | 单个平台的编号和名称 | 标识模拟环境，暂未复刻真实推荐机制 |
| `event` | 事件编号、标题和事实锚点 | 保留事件事实；本版不生成或改写新闻 |
| `contents` | 适配后内容、模态标签，可选 `stance` | 态度引擎使用所选内容的数值立场；正文和模态仍不参与行为计算 |
| `cohorts` | 圈层编号、名称 | 给圈层统计提供定义 |
| `users` | 用户编号、名称、主圈层、角色，可选画像及 `opinion` | 态度引擎使用初始态度；画像和角色暂不改变概率 |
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
| `GET /api/v1/simulations/{job_id}/bundle` | 下载包含参数和元数据的完整结果 |

基础方案见 `data/sample_simulation.json`；态度样例和方案见 `data/sample_opinion_dataset.json`、`data/sample_opinion_simulation.json`。必填 `dataset_id`、`content_id`、`publisher_ids`；可设置步数、种子及方案名称。`engine` 默认 `ic_demo`，也接受 `ic_deffuant_demo`。使用态度引擎时，每个用户必须提供 `opinion`，所选内容必须提供 `stance`，均为 −1 至 1 的有限数值；缺失不会补成中立。`opinion_parameters` 只允许用于态度引擎。

任务状态为 `queued`、`running`、`completed`、`failed`。只有 `completed` 后才能读取完整结果；提前取结果返回409，不存在的任务返回404。若运行中服务被意外终止，重启后该任务标为失败，可重新提交；已经完成的结果仍可查询。

无需网页的课题三调用示例：

```sh
python3 client_example.py --base-url http://127.0.0.1:8765
```

脚本会导入数据、提交方案、轮询状态、读取三类结果并下载完整JSON。结果按每次 `job_id` 分目录保存到 `output/client_example/`，不会覆盖之前结果。使用其他数据时传入 `--dataset` 和 `--request`。默认端口发生变化时，替换 `--base-url`。

机器可读接口说明为 `docs/openapi.json`，也可通过服务的 `/api/v1/openapi.json` 读取。详细字段说明见 `docs/接口说明.md`。

## 结果怎样解释

基础 IC 中，每个新激活节点在下一轮沿有向关系尝试激活未激活邻居，每个节点只在首次激活后的下一轮传播一次。轮次同步，成功激活时保存父节点和父边。节点及邻居按固定顺序处理，多个来源同时影响同一目标时，只记录该顺序下首次成功的来源，因此传播图是本次仿真的激活记录。

第0步含初始发布节点。请求12步时，返回第0至12步的曲线；传播提前停止后，剩余步数补零新增。`peak_step` 计算发布后新增激活人数的峰值，不包含第0步；没有后续新增时为 `null`。

态度引擎把一次过程分为“模拟接触、模拟传播行为、态度更新”。已激活用户不重复传播，但仍可被其他新激活来源接触而改变态度；没有传播的接收者也可能改变态度。同轮接触使用轮初态度，先决定传播，再同步更新态度。

**节点激活和赞同／反驳行为均为模拟代理，不是实际曝光、阅读、转发、播放或完播。** 真实曝光和播放字段为 `null`，不能补成0。圈层激活率以导入用户为分母；空圈层比例为 `null`，显示为“—”。仿真轮次不是小时或分钟。

即使输入标为真实观测数据，输出仍是 `result_kind=simulation`。基础 IC 不使用态度或内容立场；态度引擎使用显式 `opinion` 和 `stance`，不理解正文语义。仅改文字、模态、事实锚点、画像或预留行为规则，而不改实际计算字段，不会改变同一种子下的结果。这不是内容优化模型。

后续仍需实证校准数值态度与行为参数，再按数据条件扩展正文语义、平台曝光机制及真实数据回测。本版不包含策略寻优、跨平台仿真或自动参数校准。

对照任务书的逐项核对见 [课题二要求核对](docs/课题二要求核对.md)。当前只能说明输入输出工程原型可联调，尚不满足课题二全部研究与验证要求。

## 文件与验证

| 路径 | 用途 |
| --- | --- |
| `data/` | 课题一合成样例和课题三请求样例 |
| `contracts.py` | 数据与方案校验 |
| `model.py` | 引擎入口、基础 IC 与结果统计 |
| `opinion_model.py` | 有界信任态度更新与立场相关传播 |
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
python3 tests/test_http_acceptance.py --base-url http://127.0.0.1:8765
```

HTTP验收前须启动服务。命令行启动可以用 `python3 launcher.py start --no-browser`，或 `python3 server.py --port 8765` 前台运行。前台运行用 Ctrl+C 停止。

本模型机制参考 [NDlib 的 IndependentCascadesModel](https://github.com/GiulioRossetti/ndlib/blob/master/ndlib/models/epidemics/IndependentCascadesModel.py)。本版代码为独立实现，没有复制上游源文件；本 Demo 的运行不需要下载 NDlib 或其他参考仓库。
