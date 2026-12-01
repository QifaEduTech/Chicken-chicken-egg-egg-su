# AGENTS.md

> **给接手这个仓库的人或智能体**：读完这一页就能改代码，不必先读 4498 行 Python。
> 版本：灵眸智检 · 学生一键部署版（2026-11-26 包 + 2026-11-28 启动修复）。行号/哈希对应此快照；若指纹不符，以源码为准。
> 配套参考：[`docs/API.md`](docs/API.md)（接口契约）、[`docs/schema.sql`](docs/schema.sql)（真实表结构）、[`docs/FRONTEND.md`](docs/FRONTEND.md)（前端协议）、[`工程认知手册.md`](工程认知手册.md)（人读的完整版，含链路追踪与逐行注释）。

---

## 1. 这是什么

**一台 Windows 上离线运行的单机"巡检证据链"工作台**：把机器人/板卡上报的采集数据，变成可核查、可交接、可导出的巡检记录，并附带 ONNX 视觉检测与大屏投屏。

三个反直觉的事实，先记住再看代码：

1. **这不是 Web 框架工程**。`http.server` 手写路由、裸 `sqlite3`、前端零构建零依赖（无 npm/webpack/React）。全文 Python 4498 行（工作台 3346 + 根目录脚本 197 + 验收测试 756 + 独立摄像头工具 199），最大的文件是 `工作台/server.py`（1082 行）。
2. **只有一个业务概念**：`event`（巡检线索）。素材、板卡报文、AI 推理框、异常治理方案、复核结论、岗位交接，全部是挂在 `event` 下面的证据或审计。看懂 `event` 的七条链路，就懂了这个项目。
3. **它控制物理设备**。`/api/lift`（升降）、`/api/drive`（底盘）、`/api/robot`（ROS 桥）会驱动真机。改这三条链路的任何一行都属于高危变更。

技术栈事实：Python 3.13.2（随包 `python\python.exe`，依赖已 vendored 在 `python/Lib/site-packages`，**不要 pip install**）、amqtt 内置 broker、onnxruntime CPU 推理、paho-mqtt、paramiko。

---

## 2. 硬约束（违反会静默坏，不要试）

| # | 约束 | 依据 |
|---|---|---|
| 1 | **没有 schema 迁移机制**。`init()` 只有 `CREATE TABLE IF NOT EXISTS`；给已有表加列后老库不会自动加，运行时 `KeyError`/空值 | `工作台/server.py:125` |
| 2 | `history` **只能追加**。`max(history.id)` 同时是复核表单的乐观锁版本号，UPDATE/DELETE 会永久破坏并发控制 | `工作台/server.py:497` |
| 3 | 只有 `/api/review` 能改 `event.status`，且必须是 `STATES` 之一 | `工作台/server.py:492-494` |
| 4 | `event.asset` 必须与 `event.task` 同任务（建档、交接都校验） | `server.py:479`、`server.py:509` |
| 5 | `telemetry` 主键是 `(device,sample)`，重复报文返回 `duplicate:true` 而不是报错；内容不同则 400 | `server.py:522-526` |
| 6 | **MQTT 校验失败也 ack，异常才不 ack**（靠 broker 重投）。别改成"永远 ack" | `mqtt_ingest.py` |
| 7 | POST 必须同时满足 `Host` 精确匹配 + `X-Workstation: local` + Origin 为空或同源 | `server.py:690`、`:696` |
| 8 | 新增静态文件必须加进 `server.py:790` 的精确白名单，否则 404 | `server.py:785-795` |
| 9 | `工作台/samples/` 是随包只读素材（`S-*`）；上传一律落到 `data/uploads`（`AS-*`） | `server.py:190`、`:611` |
| 10 | `LINGMU_MODEL` 必须是 **Windows 绝对路径**；`/d/xxx` 这类 MSYS 路径会让 `Path.is_file()` 为 False | `server.py:195` |
| 11 | 前端脚本顺序固定（lucide → app → assistant → mpegts → camera → controls），`index.html` 里重排会白屏 | `docs/FRONTEND.md` §1 |
| 12 | 单用户假设：安全模型 = 只监听 `127.0.0.1` + 上述头校验。**不要为了"方便"把它绑到 0.0.0.0** | `server.py:806` |
| 13 | **异常方案的"结构"归规则**。级别、步骤、责任岗位、时限、验收只在 `工作台/planner.py` 的 `RULES` 里定义；本机模型最多改写 `summary`/`causes`，前端也不许再复制一套阈值 | `工作台/planner.py` |

---

## 3. 跑起来 / 怎么算改对了

```bat
:: 启动（双击也行：一键启动.cmd）
python\python.exe -B run_platform.py --open

:: 停止
python\python.exe -B run_platform.py --stop
```

- **升级后自动换进程**：`server.py` 与 `static/app.js` 各有一个 `BUILD` 版本号（必须相同，改后端就一起加一）。`/api/health` 返回 `build`/`pid`；启动器发现端口上是本项目但 `build` 不同的旧进程，会先写 `runtime/stop.request`、等不到再按 PID（netstat）结束它，然后用新代码启动。`--stop` 同理。服务端自己也盯着 `stop.request`，启动器窗口没了也能被停掉。页面发现版本不一致会在顶部提示重启
- 工作台 <http://127.0.0.1:8770/> ，大屏 <http://127.0.0.1:8770/screen>
- 内置 MQTT broker 优先 `1883`；被占用时自动落到 `18883–18892` 并在启动日志里明说（**板卡端口要跟着改**）
- 日志：`runtime\server.log`、`runtime\mqtt_broker.log`
- 数据：`工作台\data\inspection.sqlite3`（首次启动自动建库 + 种子 `TRAIN`）

### 提交前必做三件事

```bat
:: 1) 22 项验收测试（约 17.0s，全绿才算没破坏契约）
cd 工作台
..\python\python.exe -B -m unittest -v test_workstation test_mqtt test_vision

:: 2) 服务能起、健康检查通过
curl http://127.0.0.1:8770/api/health
:: 期望 {"application": "lingmu-workstation", "status": "ok", "data": "...\工作台\data"}

:: 3) 改到哪条链路就手测哪条（详见 §7 配方末行的"自测"）
```

**验证纪律**：涉及建库/写数据的实验请设 `LINGMU_DATA=<临时目录>`，不要污染 `工作台\data`（种子事件被改后测试会假失败）；只读实验可以打真库。

### 环境变量

| 变量 | 作用 | 注意 |
|---|---|---|
| `LINGMU_DATA` | SQLite 与 uploads 根目录 | 启动器健康检查会比对 data 路径，不一致会认为"端口属于别的服务" |
| `LINGMU_MODEL` | ONNX 权重绝对路径 | 必须 Windows 路径；未设置时启动器默认注入 `摄像头测试\best.onnx` |
| `LINGMU_OLLAMA_MODEL` | 指定 Ollama 模型；`off` 关闭 | 不设则探测 `127.0.0.1:11434` 并按 `qwen2.5:1.5b → qwen3:1.7b → qwen3.5:0.8b` 挑一个 |
| `LINGMU_MQTT_HOST/PORT` | 外部 broker | 设 HOST 后**不再**启动内置 broker |
| `LINGMU_MQTT_USERNAME/PASSWORD/TLS/CLIENT_ID` | broker 认证 | — |
| `LINGMU_CAMERA_STILL` | 机器人 HTTP 单帧接口 | 必须与 `http://{device.host}:{device.camera}` 同 netloc |
| `LINGMU_ROBOT_KEY` | ROS 控制桥 Bearer 密钥 | <24 字符时 `/api/robot` 直接报"未配置" |

---

## 4. 文件地图（含指纹，用于判断是否被动过）

| 文件 | 行 | 字节 | sha256 前 12 |
|---|---|---|---|
| `run_platform.py` | 186 | 7816 | `ea086b6b6423` |
| `工作台/server.py` | 1082 | 57091 | `951f85195420` |
| `工作台/archive.py` | 174 | 6910 | `aef1d235e234` |
| `工作台/devices.py` | 248 | 10394 | `eff3a02bcb95` |
| `工作台/wall_board.py` | 251 | 17222 | `f1f383326154` |
| `工作台/agent.py` | 146 | 7600 | `a0ab5c0c7f2c` |
| `工作台/planner.py` | 428 | 26447 | `29166e33b374` |
| `工作台/crew.py` | 372 | 22215 | `0d28e47f017a` |
| `工作台/fleet.py` | 235 | 10602 | `c7bf4e84c73d` |
| `工作台/vision.py` | 129 | 4516 | `9a84f861540a` |
| `工作台/test_workstation.py` | 594 | 33252 | `91044b70a37a` |
| `工作台/static/app.js` | 339 | 91111 | `721bed217f74` |
| `工作台/static/app.css` | 468 | 41961 | `4ea2934bd965` |
| `工作台/mqtt_ingest.py` | 78 | 3611 | `7a6b0ba8b933` |
| `工作台/mqtt_broker.py` | 26 | 751 | `e38e66d58a79` |
| `工作台/remote_keys.py` | 56 | 1993 | `9827757ad3d6` |
| `工作台/test_mqtt.py` | 105 | 4521 | `32fb9f28d920` |
| `工作台/test_vision.py` | 57 | 2223 | `0e7e8bb80c56` |
| `摄像头测试/camera_test.py` | 199 | 8307 | `2709f85736ec` |
| `工作台/static/controls.js` | 180 | 16850 | `28c2f17a2330` |
| `工作台/static/assistant.js` | 45 | 5598 | `b4dd15114576` |
| `工作台/static/camera.js` | 53 | 2085 | `e8be7a366edd` |
| `工作台/static/wall.js` | 50 | 4880 | `9340c7566da8` |
| `工作台/static/index.html` | 9 | 2288 | `cb434b347c4e` |
| `工作台/static/wall.html` | 8 | 1439 | `606b3a0835d4` |

各文件职责一句话：

- **`run_platform.py`** 启动器：选端口 → 拉 broker + server 两个子进程 → 等就绪 → 开浏览器 → 轮询 `runtime/stop.request` 做看门狗。
- **`工作台/server.py`** 全部 HTTP 逻辑：建库/种子、`change()` 路由表、上传、推理、摘要、静态白名单。**80% 的改动落在这里。**
- **`工作台/devices.py`** 设备侧：配置校验、TCP 探测、升降 HTTP、SSH 键控会话、主机指纹 pinning。**物理风险集中地。**
- **`工作台/wall_board.py`** 大屏数据派生（纯只读 SQL + 组装），不影响写入。
- **`工作台/agent.py`** AI 查询：把自然语言问题变成**受限工具选择**（模型只能选参数，不能出 SQL）；`assign()` 把建议变成一次性人工任务。
- **`工作台/planner.py`** 异常规则与治理方案：`RULES` 决定阈值与方案结构（级别 / 5 步 / 责任岗位 / 时限 / 验收标准），本机模型只能改写摘要与原因；`attach()` 把方案挂到 `event` 上。另有一类**环境型绝产**不走单指标规则：`analyze()` 把 6 项环境指标整体判定成分析表，`henhouse()` 出复合方案（存在 `plans.analysis`），加一项环境指标只改 `SNAPSHOT`。**改阈值只改这里。**
- **`工作台/crew.py`** 多智能体会诊：7 条发言（调度→采集→硬件→视觉→安全→工具→结论）由 `planner` 的事实确定性编排，**全程不调用模型**（`engine` 恒为 `rules`）；每次会诊只追加一条 `talks` + 7 条 `turns`。前端按 `crewShown` 逐条播放，播完才出「生成治理措施」，方案由 `GET /api/plan` 以 md/csv 附件下载。**改成员/顺序只改 `PANEL` 与 `compose()`。**
- **`工作台/archive.py`** 异常报告独立库：把异常报告单向镜像到 `工作台/data/anomaly_reports.sqlite3`（自包含、幂等、rollback journal 便于单个文件拷走），供现场用任意 SQLite 工具直接打开。**它不读主库、不建外键**；改字段时要同步 `from_plan()` 与 `export()`。
- **`工作台/fleet.py`** 异常汇总页的只读数据源：内置 12 台模拟设备，读数是按时间缓慢漂移的正弦值（同一秒内重复请求结果一致，刷新不跳数）；`snapshot()` 把当前任务里 `待复核/需补证` 的线索按 `loc` 挂到对应设备上。**不建表、不写库、不参与任何判定**，阈值只用于展示分档（`hen_temp` 的 26 ℃ 与 `planner.RULES` 保持一致）。
- **`工作台/vision.py`** 视觉检测页的模型登记：上传的权重落到 `data/models/model-<sha12>.onnx`，登记写 `data/vision_model.json`（配置不是证据，所以**不写 history**）；`resolve()` 决定当前生效权重（上传优先，其次启动器注入的 `LINGMU_MODEL`），`decode_image()` 把 dataURL/base64 解成字节交给 `server.ort_boxes()`。**演示开关只写 `mock` 段、绝不切换权重**。
- **`工作台/mqtt_ingest.py`** paho 订阅 + manual_ack + 校验/去重。
- **`工作台/mqtt_broker.py`** amqtt 匿名 broker（仅本机）。
- **`工作台/remote_keys.py`** 在**机器人上**执行的键控脚本（通过 SSH `bash -ic` 运行，受限速与 `k` 兜底停车）。
- **`摄像头测试/camera_test.py`** 独立的 tkinter 摄像头调试工具，**与 server.py 的推理实现是两份代码**。
- **`static/app.js`** 主界面：339 行、一行一个函数（超长行风格），无 router，`S` 单快照。
- **`static/camera.js`** 的 `playRobotCamera()` 只服务 field 任务的 `/api/camera-stream`；「实时画面」页用的是 `app.js` 里的 `startLive()` + `/api/live`（不要求 field）。
- **`static/controls.js`** 设备/升降/底盘/机器人控制弹窗；`static/assistant.js` AI 面板；`static/camera.js` FLV 预览；`static/wall.js` 大屏（独立实现，不复用 app.js）。

---

## 5. 一次 POST 的八道关

```
浏览器 fetch
 └─ Host 必须 == 127.0.0.1:<port> | localhost:<port>        → 403 仅允许本机访问
    └─ Origin ∈ {∅, http://<Host>} 且 X-Workstation: local    → 403 无效操作来源
       └─ Content-Length 1..100000，body 是 JSON 对象          → 400
          └─ with db() 打开连接（timeout=12, WAL, FK on）
             └─ 6 个路由显式 BEGIN IMMEDIATE（review/telemetry/intake/anomaly/crew/agent-assign）
                └─ change(c, path[5:], body)   ← 路由表，全部参数在此清洗
                   └─ 业务函数（devices/agent/infer/...）+ add_log 写审计
                      └─ reply(200) / 异常 → 400|404|500（500 文案被泛化）
```

GET 走同一套 Host 校验，但没有 Origin 检查（只读）。`/media/<id>` 支持 Range；`/api/camera-stream` 是长连接，另需 `X-Workstation` 且并发上限 4。`/api/vision-detect` 的 body 上限单独放宽到 20 MB（要送 base64 图片），其余 `/api/*` 仍是 1..100000 字节。

---

## 6. 数据模型

完整 DDL 见 [`docs/schema.sql`](docs/schema.sql)。13 张表：`tasks / assets / events / history / telemetry / plans / talks / turns / scripts / device_profile / device_hostkeys / agent_runs / agent_checks`。

另有 **第 14 张表在独立库里**：`工作台/data/anomaly_reports.sqlite3` 的 `anomaly_reports`（异常报告快照，主键同为事件号）。它是**单向镜像**——主库仍是唯一事实来源，删掉这个文件启动时会自动重建并回填已有方案；它的存在只为“把异常报告拷到现场电脑上直接打开看”。

```
tasks ─┬─ assets ──┐
       └─ events ──┼─ history      （审计 + 乐观锁）
            │      ├─ telemetry   （PK device+sample）
            │      ├─ plans       （PK event，一份方案）
            │      └─ talks ── turns（会诊记录，只追加）
            └─ agent_checks → agent_runs

scripts 是全局的「演示话术」（主键 seq 0..6），不挂 event：它改的是模板，不是证据。
```

关键语义：

- `assets.id`：`S-*` 随包只读、`AS-*` 上传；`digest` 是 sha256，用于"同一张图不许进两个任务"。
- `events.status` ∈ `待复核 / 需补证 / 已处理 / 误报`；`offset` 是视频时间点（秒，0..864000）。
- `history.role` ∈ `硬件检测 / 嵌入式采集 / 视觉研判 / 应用核查`；`payload` 是 JSON 文本（AI 框、复核前后值、报文键）。
- `plans`：一个 `event` 最多一份方案（`event` 即主键）；`level` ∈ `高/中/低`，`steps` 是 JSON 数组 `[{n,action,role,due,accept}]` 固定 5 步，`engine` ∈ `rules`/`model`（模型不可用时照样出完整方案，只有 `summary`/`causes` 用规则兜底文案）。`analysis` 只有环境型绝产才非空，是 6 行分析表的 JSON 数组（`{metric,label,value,unit,normal,status,effect}`），单指标异常写 NULL。
- `talks`/`turns`：一次会诊 = 1 条 `talks` + 固定 7 条 `turns`（`seq` 0..6，只追加不改写）；`turns.kind` ∈ `talk`/`tool`/`verdict`，`tool` 那条的 `payload` 记着 `planner.attach(...)` 的参数。会诊**不改** `event.status`、也**不新建** `plans`（方案仍以 `event` 为主键、只有一份）。
- 写库必须同时写审计，否则前端"作业流水"和 `revision` 都对不上。标准写法：

```python
add_log(c, eid, ROLES[2], actor, "人工线索建档", note, {"asset": aid})
```

---

## 7. 改动配方（照着做，别自由发挥）

### R1 新增一个后端动作

1. `工作台/server.py:412` `change()` 加分支，所有入参用 `get = lambda k,n=200: text(d.get(k),k,n)` 清洗（长度、必填、类型）。
2. 要改状态就 `UPDATE` + 立刻 `add_log(...)`；要并发保护就用 `MODEL_LOCK` 那种**非阻塞**锁（`server.py:364`），失败抛中文 ValueError。
3. 并发敏感（会被连点）的写路径 → 加进 `server.py:711` 的 `BEGIN IMMEDIATE` 白名单。
4. 前端：`action()`（`app.js:104`）加分支 + `btn("myact",...)` 产出按钮。
5. 自测：`curl -H "X-Workstation: local" -H "Content-Type: application/json" -d '{...}'` + 检查 `/api/state` 的 `activity` 多了一条。
6. 在 `工作台/apidoc.py` 补一条 `E(...)`（见 R15），否则接口文档的一致性测试会挂。

### R2 加字段 / 加表（当前最高频的坑）

1. 改 `init()` 里的 `CREATE TABLE`（`server.py:127-132`）。
2. **同时**写幂等迁移，否则老库崩：

```python
cols = {r[1] for r in c.execute("PRAGMA table_info(events)")}
if "confidence" not in cols:
    c.execute("ALTER TABLE events ADD COLUMN confidence REAL")
```

3. 同步 `snapshot()`（`server.py:167`）/ `details()`（`:175`）的序列化，以及 `docs/schema.sql`。
4. 自测：**保留旧库**启动一次 + 删库启动一次，两次都要正常（这是 R2 的唯一验收标准）。

### R3 加静态资源

`static/` 放文件 → 加进 `server.py:765` 白名单 → 需要时在 `index.html` 引入（注意脚本顺序）。

### R4 换视觉模型

覆盖 `摄像头测试/best.onnx`，或设 `LINGMU_MODEL`。类别名从 ONNX `meta["names"]` 读（`ast.literal_eval`，没有则退化为 `["目标"]`）。阈值硬编码：置信度 `0.25`、NMS IoU `0.45`，位置 `ort_boxes()`（`server.py:193-257`）。**`摄像头测试/camera_test.py` 里是另一份独立实现，改阈值要改两处。**

### R5 接真实板卡

topic `lingmu/telemetry/<device>`、QoS1、`retain=false`，报文契约见 [`docs/API.md`](docs/API.md) §3。`packet.captured` 必须带时区，`status` 必须是四个状态值之一。接外部 broker 就设 `LINGMU_MQTT_HOST/PORT`（内置 broker 自动不启动）。

### R6 改状态机

`STATES`（`server.py:32`）→ 前端 `states`（`app.js:11`）+ `stateNames`（`wall.js:3`）→ 大屏"已闭环"判定（`wall_board.py` 的 `build_nodes` 用 `已处理/误报` 硬编码）→ 测试里对 4 个状态的断言。一处漏改就出现"状态显示对但大屏进度不动"。

### R7 改大屏

数据来源两条：`wall_board.build()`（后端完整 JSON，**当前无人调用**）或 `wall.js` 自己用 `/api/state` + `/api/readings` 拼。改之前先确认走哪条，别两边都改。

### R8 改 AI 能力

`agent.py:43 plan()` 只允许模型输出 `{tool,keyword,status,today}`，且 `keyword` 必须是问题子串（`agent.py` 内有校验）。要加工具就同时改 `TOOLS`、`plan()` 的校验、`run()` 的分支、前端 `assistant.js` 的按钮。

### R9 新增一条异常规则

只在 `工作台/planner.py:26` 的 `RULES` 里加一项：键是**小写英文指标名**（必须与板卡 `packet.metric` 对齐），值里写 `code/title/level/op/limit/unit/label/causes[3]` 和 4 个 `steps`，每步 `(action, role, due, accept)`，`role` 只能是四个岗位之一。`CATALOG`（`planner.py:93`）由 `RULES` 派生，前端「模拟告警」会自动多出这一项——**不要在前端再写一份阈值**。自测：`POST /api/anomaly` 分别传一个越过阈值和一个没越过的值，前者 200 出 5 步方案、后者 400。

### R10 改多智能体会诊（成员 / 顺序 / 发言）

1. 成员与顺序在 `工作台/crew.py` 的 `PANEL`（元组列表）与 `compose()`（七段文案的生成顺序）里，**两处必须同步**；`MEMBER` 字典给发言者映射展示用的姓名/岗位/图标。**文本要能覆盖两类证据**：单指标告警走 `anomaly_of()`+`compose()`，环境型绝产（`plans.analysis` 六行表）走 `report_of()`+`compose_report()`——新增复合报告场景时，两处都要给台词，`SEQUENCE` 的 7 个 seq 不能变（`scripts` 表和前端逐字播放都按 seq 索引）。
2. `turns` 只追加：不要为了让旧会诊"更新"去 UPDATE，重跑一次即可（前端 `?event=` 只取最近一次）。
3. 改完必须同步 `工作台/test_workstation.py::test_anomaly_plan_and_crew` 里的 speaker 序列断言，否则测试会红。
4. 自测：`POST /api/crew` 后 `GET /api/event?id=…` 的 `history` 应多一条"多智能体会诊"，`/api/state` 的 `talks[0]` 应指向该线索。
5. 要让演示时改台词，**不要**改 `compose()` 的 f-string，走 `scripts` 表：前端「数据演示」页保存 7 条文案（`GET/POST /api/scripts`），`compose()` 末尾用 `subst()` 替换 `{device}` 这类占位符覆盖对应 seq。台词是配置、不是证据，因此**不写 history**。

### R11 加一项环境指标（绝产分析表）

1. 只改 `工作台/planner.py` 的 `SNAPSHOT`（6 项元组：`(key, 中文名, 单位, 下限, 上限, 对产蛋的影响)`），`analyze()` 会自动多一行，`henhouse()` 的严重判定不受影响。
2. 前端无需改：`planCard` 按 `p.analysis` 长度渲染 5 列表。
3. 改完必须同步 `工作台/test_workstation.py::test_henhouse_collapse` 的 `len(analysis)==6` 断言，以及 `docs/schema.sql` 里 `analysis` 的注释。
4. 自测：`POST /api/henhouse` 一份越限、一份全正常（后者必须 400「环境指标全部在适宜区间，不构成绝产」）。

### R14 绝产鸡两阶段判定（冠 / 喙检测 + 颜色阈值）

1. 三处各管一件事：权重 `工作台/models/comb_beak.onnx`（只找冠和喙）、颜色规则 `工作台/cull.py`（阈值、口径、取色都在这）、检测解码仍是 `server.ort_boxes()`（多了一个 `names` 参数，因为这份权重没写类别元数据）。**别在前端或别处再写一套阈值**，前端只把用户调的值传给接口。
2. 口径 `cull.DEFAULT_RULE = "any"`（冠肉白或喙深任一命中就判绝产）沿用原脚本当前代码；原《使用说明》写的是两项同时命中（`"both"`）。两种都支持，要改默认只改这一个常量，并同步 `test_vision.py::Cull::test_rule_any_versus_both`。
3. LAB 阈值是 OpenCV 8 位刻度下、样片灯光里标定的（冠 a* < 148 且 L* > 120，喙 L* < 135）。换灯光先看页面上的实际读数再调，别凭感觉改默认值。
4. `POST /api/cull-detect` 不写 history、不动事件状态；想把结论挂到事件上是另一件事，要走 `add_log` 并补测试。
5. 换权重看 `工作台/models/README.md`。类别顺序必须是 comb、beak。
6. **置信度门槛 `min_conf` 默认 0.5，别调回 0.25**：远景画面里检测器会把白色鸡身当成发白的冠（置信度 0.26–0.64），按原脚本的 0.25 会连续误报绝产；近距离样片都在 0.96 以上，不受影响。
7. 自测：`python -B -m unittest test_vision`（`Cull` 七项，用 `工作台/models/样片/`）；页面上进「视觉检测 → 绝产判定」，选一张样片，四种状态应分别给出 正常 / 绝产（冠肉白）/ 绝产（喙深）/ 绝产（两项）。

---

### R15 接口文档（`/apidocs`）跟着接口走

1. 接口清单在 `工作台/apidoc.py`，一条 `E(...)` 对应一个接口；`/apidocs` 页面和 `GET /api/openapi.json` 都从它生成，页面本身（`static/apidocs.js`）不写死任何接口。
2. **新增、删除、改名接口时必须同步改 `apidoc.py`**。`test_workstation.ApiDocs.test_catalog_matches_server_routes` 会从 `server.py` 源码里抠出所有接口名和清单比对，漏写、多写都会挂。
3. 标记决定文档页能不能在线调用：`danger`（实体设备）、`stream`、`binary`、`config`（整体覆盖配置）四类不给调。**新增任何会让设备动起来的接口，必须带 `danger=True`**；会整份覆盖现场配置的带 `config=True`。
4. 「试一试」会真的写库（新建线索、追加审计等），页面有提示；不要为了“演示方便”去掉提示或放开上面四类。
5. 自测：`python -B -m unittest test_workstation.ApiDocs`（4 项），再打开 `/apidocs` 点开新接口看一眼字段表。

### R12 快捷键 2 = 环境高温报警（演示用）

1. 入口三处共用一条规则：键盘 `2`（`app.js` 的 keydown 监听）、「异常处置」标题栏「高温报警 (2)」、「模拟告警」。
2. 报警数据**照抄 TinyRagProject** 的演示快照：温度 `36.8 ℃`、湿度 `38.2 %`、阈值 `26.0 ℃`（故显示“超上限 +10.8 ℃”）、设备 `DHT22-WORKSHOP-01`、位置 `一号合香阴干房`，三条处置建议亦为原项目 `DEFAULT_HIGH_TEMP_RECOMMENDATION` 原文；前端常量在 `app.js` 的 `ENV_ALARM` / `ENV_ALARM_RECOMMENDATION`。走 `POST /api/anomaly` 命中 `RULES['hen_temp']`（阈值 26 ℃，级别高）。
3. 想换阈值/步骤：判定改 `工作台/planner.py` 的 `RULES['hen_temp']`，卡片显示改 `app.js` 的 `ENV_ALARM`（两处阈值必须一致，否则卡片写 26、方案写 28）。
4. 守卫不要删：输入框内、`#dialog` 打开时、`e.repeat`、带 ctrl/meta/alt、输入法组合中都不触发；`Escape` 关卡片；8 秒内重复按只重绘不重复建档（`envAlarmStamp`）。
5. 自测：页面任意空白处按 `2` → 右上角出现红色报警卡 → `/api/state` 多一条「舍内温度超上限」事件、带 5 步方案。

### R13 视觉检测页（摄像头取帧 / 传图识别 / 换模型 / 演示开关）

1. **生效权重只有一个入口**：`工作台/vision.py:resolve()` —— `data/vision_model.json` 的 `uploaded` 优先，其次启动器注入的 `LINGMU_MODEL`（默认 `摄像头测试/best.onnx`）。换模型两条路：页面「上传模型文件」（落 `data/models/model-<sha12>.onnx`）或直接覆盖默认权重文件。
2. **推理口径只有一份**：`server.ort_boxes()`（置信度 0.25 / NMS IoU 0.45 硬编码）。`POST /api/vision-detect` 收 base64 图（≤12 MB，body 上限 20 MB）；`POST /api/vision-model` 收原始二进制（≤256 MB）。别在这里再写一套阈值——`摄像头测试/camera_test.py` 是另一份独立实现。
3. 真实上传必须过 `onnxruntime.InferenceSession` 试加载：失败删文件并 400「模型无法加载：…」，成功的才登记。改登记字段时同步 `vision.py` 的 `resolve()/put_model()` 与 `docs/API.md`。
4. 「数据演示」页的 `#visionMock` 开关（localStorage `lingmu.visionmock`）**只影响前端**传 `mock=1`：后端只写 `vision_model.json` 的 `mock` 段（文件名/字节/时间），**不校验、不切换权重**——演示时任何文件都"上传成功"并显示文件名，跑的仍是原模型。关掉即恢复真实校验。
5. 模型上传是配置不是证据，**不写 history**（`history` 必须挂在 `event` 上），不要为留痕加 `add_log`。
6. 自测：`GET /api/vision` 看 `model.source`；`POST /api/vision-model?mock=1` 传几个字节后 `model.sha` 必须不变；不带 `mock` 传垃圾字节必须 400 且 `data/models/` 为空。

## 8. 风险地图

| 级别 | 区域 | 为什么 |
|---|---|---|
| 🔴 最高 | `devices.py` 的 `lift/drive`、`server.py:435` 的 `robot` | 物理动作；无回滚，只能靠现场确认与超时兜底。改超时/重试会放大风险 |
| 🔴 最高 | `init()` 的建表语句、任何未写迁移的加列 | 老库静默崩，且学生的机器上不会重建库 |
| 🟠 高 | `history` 的写入时机 | 直接破坏乐观锁与审计可信度 |
| 🟠 高 | `mqtt_ingest.py` 的 ack 语义 | 改成失败也 ack = 静默丢数据 |
| 🟡 中 | `app.js` / `controls.js` | 字符串协议 + 全局选择器；拼错静默失效，但至少不毁数据 |
| 🟡 中 | `server.py:765` 静态白名单 | 漏加 = 404，表现为"页面空白" |
| 🟢 低 | `wall_board.py`、`agent.py` 的查询构造 | 纯只读，坏了不影响写入 |
| 🟢 低 | 文档、`工程认知手册.md` | — |

另有两个"看起来有其实没有"的东西，别浪费时间调：`工作台/camera_reference.json` 不存在（`/api/cameras` 的 items 恒为空）；`devices.py:136` 提示的 `安装底盘组件.cmd` 不在包内（paramiko 已预装，该分支不可达）。

---

## 9. 已知缺陷 / 待办（可直接认领）

| 优先 | 事项 | 说明 |
|---|---|---|
| P0 | **补 schema 迁移层** | `init()` 加 `PRAGMA table_info` + 幂等 `ALTER`；这是所有改数据模型任务的前置条件 |
| P1 | `camera_reference.json` 缺失 | 摄像头清单是空实现；要么随包提供样例，要么让 `camera_list()` 从 `cameraStreams` 兜底 |
| P2 | `/api/board` 无人消费 | 后端算全量大屏数据，前端却自己拼；合并可去掉一份重复逻辑 |
| P2 | 推理实现两份 | `server.py:ort_boxes` 与 `camera_test.py:Detector` 阈值/后处理各自硬编码 |
| P2 | `refresh()` 返回 false 被忽略 | 竞态下渲染陈旧快照（`app.js:32` 的 `serial`） |
| ~~P3~~ | ~~无 URL 状态~~ | 2026-11-29：当前页写进 `location.hash`（`#events`），刷新后回到原页；筛选条件仍不保存 |
| ~~P3~~ | ~~`dashboard.css` 死代码~~ | 2026-11-29 已清理（前端美化） |

---

## 10. 约定

- 面向用户的文案一律中文，错误要能直接显示（`text()` 的 label 会成为 `{"error": label}`）。
- 新增测试放 `工作台/test_workstation.py`（它已经有完整的"起服务 + 临时库 + curl 式调用"脚手架，照抄用例结构最快）。
- 改完更新对应文档：接口 → `docs/API.md`，表结构 → `docs/schema.sql`，前端协议 → `docs/FRONTEND.md`，架构结论 → `工程认知手册.md`。
- 本项目**不是 git 仓库**：改动前先自己备份（例：`copy 工作台\server.py 工作台\server.py.bak`）。