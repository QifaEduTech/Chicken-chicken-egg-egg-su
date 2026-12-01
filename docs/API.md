# API 契约（HTTP + MQTT）

> 单进程手写路由，全部逻辑在 `工作台/server.py` 的 `Handler.dispatch()`（`:684`）与 `change()`（`:412`）。
> 本文件是"改代码前先看契约"的参考；行号对应 2026-11-28 快照，若与源码不符以源码为准。

## 0. 通用规则（所有请求都过）

| 关卡 | 规则 | 违反结果 |
|---|---|---|
| Host 头 | 必须精确等于 `127.0.0.1:<port>` 或 `localhost:<port>` | `403 {"error":"仅允许本机访问"}` |
| 写操作鉴权 | `Origin` 必须缺省或等于 `http://<Host>`，且头 `X-Workstation: local` | `403 {"error":"无效操作来源"}` |
| JSON 体积 | POST `/api/*` 的 `Content-Length` 必须在 1..100000；例外：`/api/vision-detect` 放宽到 20 MB（送 base64 图） | `400 {"error":"请求大小无效"}` |
| JSON 形状 | body 必须是 JSON 对象 | `400 {"error":"需要 JSON 对象"}` |
| 错误映射 | `ValueError/TypeError/KeyError/OverflowError`→400；`LookupError`→404；其它→500（**且文案被泛化，真实原因只在日志**） | `{"error": "..."}` |

响应头固定 `Cache-Control: no-store` + `X-Content-Type-Options: nosniff`。
前端 `api()`（`工作台/static/app.js:28`）会自动补 `X-Workstation: local`；**用 curl 手工测写接口必须自己加这个头**。

```bash
curl -s -X POST http://127.0.0.1:8770/api/review \
  -H "Content-Type: application/json" -H "X-Workstation: local" \
  -d '{"event":"DEMO-001","actor":"我","status":"已处理","revision":6,"note":"已复核"}'
```

## 1. GET 接口

| 路径 | 参数 | 返回 | 备注 |
|---|---|---|---|
| `/api/state` | `task`（默认 `TRAIN`） | `{task,tasks,assets,events,activity,plans,rules,talks,reports,report_total,report_file}` | 主快照；`assets` 不含 `path`；`activity` 为最近 30 条 history；`plans` 为该任务下最近的治理方案（含 `steps` 数组），`rules` 是异常判定规则目录，`talks` 是最近 8 次多智能体会诊的摘要（不含发言）；`reports` 是独立报告库里该任务最近 8 条快照，`report_total` 是该库总行数，`report_file` 是文件绝对路径 |
| `/api/event` | `id` | `{event,history,telemetry,plan}` | 详情；`history[].payload` 已解析为对象；`plan` 为 `null` 或治理方案 |
| `/api/agent-history` | `task` | 数组（最多 12 条 `agent_runs.result`） | 按 `rowid DESC` |
| `/api/readings` | `task` | `[{packet,loc,event}]`（最多 12 条） | 板卡读数卡片用 |
| `/api/fleet-devices` | — | `{rows,custom,max,kinds:[{kind,alarm,warn,metric}]}` | 当前生效的设备表；`custom=false` 表示用的是 `fleet.DEVICES` 内置表 |
| `/api/fleet` | `task`（可选） | `{generated,limit,devices[],stats,areas[]}` | 异常汇总页；读数是模拟值（按 3 分钟周期正弦漂移，同一秒内两次请求一致）；`pending` 只统计该任务 `待复核/需补证` 的线索，并按 `loc` 挂到对应设备 |
| `/api/config` | — | `{device,camera,cameraStreams,cameraAuto,cameraHost,still,model,llm,bridge}` | `model` 是文件名不是路径；`llm` 为空串=未接模型 |
| `/api/health` | — | `{application:"lingmu-workstation",status:"ok",data}` | **启动器用它判"端口是否属于本项目"**，改 `application` 会破坏启动器 |
| `/api/mqtt` | — | `{enabled,connected,host,port,topic,received,rejected,last_event,last_received,error}` | 未启用时只有 `{enabled:false,connected:false}` |
| `/api/cameras` | — | `{items:[{id,label,url,kind,read,note,playable,side,configured}],...}` | 依赖 `工作台/camera_reference.json`；**该文件当前不存在，items 恒为空** |
| `/api/board` | `task` | 大屏作战板全量 JSON（meta/stats/progress/roles/stages/nodes/edges/handoff/assignments/chapters） | 由 `工作台/wall_board.py:build()` 现场派生；**前端目前没用它** |
| `/api/crew` | `task`；可选 `event`、`id` | 三分支：`?id=<talkId>` → 该次会诊全文；`?event=<线索Id>` → 该线索**最近一次**会诊；只给 `task` → 最近 `talks` 列表（数组） | 会诊全文形状 `{talk,turns,plan}` |
| `/api/export` | `task`、`format=json\|csv` | json：`{generated,task,assets,cases}`；csv：UTF-8-BOM，单元格防公式注入 | 都带 `Content-Disposition: attachment` |
| `/api/reports` | `task`、`level`、`limit`（默认 50） | 独立报告库 `工作台/data/anomaly_reports.sqlite3` 的列表：`{file,total,rows[]}`，每行含 `id/task/device/loc/title/code/metric/value/unit/threshold/level/engine/talk/verdict/status/created`，`steps`/`causes` 已解析为数组 | **读的是独立文件、不读主库**；文件丢失时启动会自动重建并回填已有方案 |
| `/api/reports.csv` | `task` | 异常报告导出，一行一个处置步骤（事件号、任务、设备、笼位、标题、代码、指标、实测、单位、阈值、级别、步骤、动作、岗位、时限、验收、会诊、状态、时间），UTF-8-BOM | `Content-Disposition: attachment; filename="anomaly-reports[-<task>].csv"` |
| `/api/plan` | `event`、`format=md\|csv` | 该线索的治理措施导出：`md` = 标题/元信息/摘要/可能原因/5 步表格；`csv` = 每步一行（事件号、级别、设备、指标、实测值、单位、阈值、步骤、处置动作、责任岗位、时限、验收标准），UTF-8-BOM | 带 `Content-Disposition: attachment; filename="plan-<事件号>.md\|.csv"`；该线索没有方案 → 404「该线索还没有治理措施」 |
| `/api/scripts` | `task` | 「数据演示」编辑器的 7 行：`{task,tokens,saved,rows[{seq,speaker,name,role,icon,kind,title,text,source}]}`；`source` ∈ `saved`（已保存的自定义文案）/`talk`（最近一次会诊的原文，作参考）/`empty`（新库还没有会诊）；`tokens` 是可用的占位符名单 | 只读；不返回其他任务的会话 |
| `/media/<assetId>` | — | 文件流，支持 `Range` | `S-*` 读 `工作台/samples/`，`AS-*` 读 `data/uploads/` |
| `/api/camera-stream` | `side=left\|right`、`task`、可选 `ref` | `video/x-flv` 长连接 | 额外要求 `X-Workstation: local`；**仅 field 任务**；并发上限 4（`503`）；上游非 FLV→`502`；未配置→`404` |
| `/api/vision` | — | `{model{name,path,sha,bytes,source,at},classes[],mock,model_limit,image_limit,build}` | 视觉检测页的模型信息；`source` ∈ `uploaded`（本页上传）/`default`（随包或 `LINGMU_MODEL`）/`none`；`mock` 非空表示上次演示上传的文件名 |
| `/api/live` | `side=left\|right` | `video/x-flv` 长连接 | 与 `camera-stream` 同一个转发器（`proxy_flv`），但**不要求 field 任务**——「实时画面」页用；同样要求 `X-Workstation: local` + 同源 Origin；并发上限 4；上游非 FLV→`502` |

## 2. POST 接口

字段清洗统一走 `text(value, label, maximum, required)`：超长/缺省都变 400，错误文案就是 `label`（例如 `{"error":"任务"}`——**直接暴露给人看**，别写内部术语）。

| 路径 | body / query | 关键副作用 | 返回 |
|---|---|---|---|
| `/api/upload` | query：`task,name,source,captured`，可选 `camera=left\|right`；body 为**原始二进制** | 写 `data/uploads/AS-*`，登记 `assets`，算 sha256 | `{id}` |
| `/api/capture` | `{task}` | 向设备 HTTP 单帧接口抓一张图 → 建 asset | `{id}` |
| `/api/vision-detect` | `{image:"data:image/jpeg;base64,…", name?, source?}` | 走 `MODEL_LOCK`；不写库、不写 history | `{boxes[{label,confidence,xyxyn}],engine,elapsed_ms,model{name,sha,source},name,source,stamp}`；无模型 / 图片解不开 → 400 |
| `/api/vision-model` | query：`name`、`mock=1\|0`；body 为**原始二进制**（≤256 MB） | 真实上传：先试加载，通过才落 `data/models/model-<sha12>.onnx`；失败 400 且删文件。`mock=1`：只记 `vision_model.json` 的 `mock` 段，不切换权重。不写 history | `{ok,mock,name,bytes,sha,at,model}` |
| `/api/probe` | `{}` | 探测相机端口，写 `PROBE_STATE` | `{reachable,stamp}` |
| `/api/device-settings` | `{host,ssh,user,camera,lift,cam_host?,cam_id?,stream_left?,stream_right?}` | 覆盖 `device_profile`（单行）。`cam_host` 空串=相机与工控机同址；`stream_<side>`：`"auto"`=按相机 IP 自动生成（删除覆盖）、`""`=停用、其余=完整 FLV 地址；省略=沿用上次 | `{profile}` |
| `/api/device-test` | `{profile}` | 探测 ssh/camera/lift 三个 TCP 端口 | `{ssh,camera,lift}` 布尔 |
| `/api/lift` | `{profile,task,high,confirm:true}` | **物理动作**：调设备升降接口 | `{high,status,reply}` |
| `/api/drive` | `{profile,task,session,action,password?,trust?}` | **物理动作**：SSH 键控底盘；`action`∈`login\|disconnect\|forward\|back\|left\|right\|stop` | `{session}` / `{fingerprint}` / `{stopKeySent}` |
| `/api/robot` | `{task,action,token}` | **物理动作**：转发到本机 ROS 桥 `127.0.0.1:18771` | 桥的 JSON |
| `/api/intake` | `{task,actor,loc,title,packet}` | 建 event + 写 telemetry，重复则 `{duplicate:true}` | `{id}` |
| `/api/task` | `{title,scope}` | 新任务（`RUN-*`） | `{id}` |
| `/api/event` | `{task,asset,title,loc,actor,owner,offset,note}` | 人工建档（`EV-*`） | `{id}` |
| `/api/review` | `{event,actor,status,revision,note}` | 唯一能改 `status` 的入口；**revision 必须是当前 `max(history.id)`** | `{id}` |
| `/api/handoff` | `{event,actor,role,asset?,note}` | 写一条"岗位交接"审计；`asset` 必须属于同一 task | `{id}` |
| `/api/telemetry` | `{event,actor,packet}` | 报文入库（PK `(device,sample)` 去重）；**命中阈值会自动生成治理方案** | `{id}` 或 `{duplicate:true}` |
| `/api/anomaly` | `{task,device,metric,value,unit?,loc?,actor?,code?,message?}` | 设备主动告警：建 `EV-*` + 写治理方案（`plans`）+ 两条审计（设备告警接入 / 生成治理方案） | `{id,plan}`；未越阈值 → 400 |
| `/api/henhouse` | `{task,device,values{hen_temp,hen_humidity,hen_nh3,hen_light,hen_water,egg_rate},loc?,actor?,message?}` | **环境快照型绝产**：一次上报 6 项环境指标，现场判定并生成分析表（存 `plans.analysis`）+ 复合治理方案 + 两条审计（环境快照接入 / 生成治理方案），同时写入独立报告库 | `{id,plan}`；6 项全在适宜区间 → 400 `环境指标全部在适宜区间，不构成绝产` |
| `/api/infer` | `{event,actor}` | ONNX 推理，框存进 `history.payload` | `{asset,model,sha256,boxes,engine,elapsed_ms}` |
| `/api/summary` | `{event,actor}` | 调本机 Ollama 生成中文摘要 | `{answer,...}` |
| `/api/agent-run` | `{task,mode,question?,keyword?,status?,today?}`；`mode`∈`ask\|search\|report\|checks` | AI 查询（`ask` 需模型；其余模式是纯 SQL） | 整包结果，同时存 `agent_runs` |
| `/api/agent-assign` | `{task,run,event,actor}` | 把 AI 建议变成人工核查任务（一次性） | `{id}` |
| `/api/crew` | `{task,event,actor}` | 多智能体会诊：校验事件属于该任务且能命中异常（单指标告警走 `RULES`，环境型绝产走 `plans.analysis` 六行分析表，用 `crew.report_of()` 识别） → 复用已有方案或现场 `planner.attach()`/`attach_hen()` 补一份 → 写 1 条 `talks` + 7 条 `turns` + 1 条审计（多智能体会诊） | `{talk,turns,plan}`；事件无异常或不属于该任务 → 400 |
| `/api/fleet-crew` | `{task,device,at?,actor?}` | 「异常汇总」一键会诊：服务端按 `at`（页面拿到汇总的 `generated` 时刻，仅接受最近 10 分钟，否则用当前时刻）重算该设备读数（读数是时间的确定函数，不信任前端传来的数值），避免页面显示告警、服务端算时已漂回线下；该设备或同笼位已有带方案的在办线索就复用，否则必须处于「告警」才内部调用 `anomaly`（按 `fleet.METRIC` 选规则：`hen_temp / camera_temp / lift_temp / chassis_temp / power_temp`）建档，再调用 `crew`。走 `BEGIN IMMEDIATE` | `/api/crew` 的返回 + `{event,created}`；未越线 400、设备不存在 404 |
| `/api/fleet-devices`（POST） | `{rows:[{device,kind,label,loc,area,temp,hum?,drift,offline}]}` 或 `{reset:true}` | 「数据演示」里编辑异常汇总的设备表：整表覆盖写 `demo_devices`（1–40 行，设备号唯一、`kind` 必须是 `fleet.LIMITS` 的类型、温度 −40–150、湿度 0–100 或空）；`reset` 清空表回到内置 12 台。演示配置不写 history | `{rows,custom,max,kinds[]}` |
| `/api/scripts` | `{task,items:[{seq,text,title?}]}` 或 `{task,reset:true}` | 保存「数据演示」话术：`seq` 必须 0..6，`text` 必填 ≤1200 字，`title` 可选 ≤40 字；`INSERT OR REPLACE` 进 `scripts`（主键 `seq`），**只影响此后的会诊**，已存的 `turns` 不改写；`reset:true` 清空全部自定义文案 | 返回同 GET 的结构；`seq` 越界或 `items` 为空 → 400；**不写 history**（台词是配置，不是证据） |

### 几个"必须知道"的语义

- **`revision` 乐观锁**：读 `/api/event` 拿到 `history`，取 `history.at(-1).id` 回传；服务端比对 `SELECT max(id) FROM history WHERE event=?`（`server.py:497`）。不等 → `400 记录已更新，请重新打开详情后复核`。**并发写 history 都会让 revision 前进**，所以 AI 摘要/推理也会"弄脏"别人的表单。
- **`event.asset` 同任务约束**：`/api/event` 与 `/api/handoff` 都会校验 asset 属于该 task，否则 404。
- **`offset`**：0..864000 秒，且必须有限（`math.isfinite`）。
- **上传的三个特例**：`camera=` 分支只接受 field 任务 + 已配置该侧相机 + `.jpg` + ≤12MB；通用分支 ≤256MB 且必须魔数与扩展名一致；field 任务上传与 `S-*` 素材 digest 相同的文件会被拒（"该文件与回放档案完全相同"）。
- **`/api/drive` 首次连接**：先返回 `{fingerprint}`（不建会话），前端让用户核对后再带 `trust=<fingerprint>` 重发，才会返回 `{session}`。已保存指纹不符时直接 400 拒绝。
- **MQTT 入库**：`/api/intake` 与 MQTT 订阅共用同一个 `change(c,"intake",...)`，所以两条入口的行为、审计、去重完全一致（`server.py:51`）。
- **异常处置链路**：设备有两条路 —— ① `POST /api/anomaly`（设备已判定异常，带 `metric/value`，或直接给 `code` 绕过阈值）；② MQTT 报文的 `packet.metric/value` 越过阈值。规则在 `工作台/planner.py:RULES`，共 8 条：`motor_temp > 85 ℃`、`motor_current > 8 A`、`battery_v < 46 V`、`vibration > 3.5 mm/s`、`camera_fps < 15 fps`、`lift_limit >= 1`、`dust > 5 mg/m³`、`humidity > 85 %`。命中后 `planner.attach()` 写 `plans`（`steps[{n,action,role,due,accept}]`）与两条审计（设备告警接入 / 生成治理方案）。**`metric` 必须用上表的英文键**，中文指标名不会触发。**方案结构由规则决定，本机模型只允许改写 `summary`/`causes`**；`engine` 字段区分 `rules` 与 `model`。
- **环境快照型绝产**（`POST /api/henhouse`）：不走 `RULES`，而是把一次上报的 6 项指标整体判定——`planner.analyze()` 逐项比对 `planner.SNAPSHOT` 的适宜区间，产出 6 行分析表（指标/实测/适宜区间/判定/对产蛋的影响，存 `plans.analysis`）；级别判定为"舍温 > 28 ℃ 或 日产蛋率 < 10 % 或 氨气 > 30 ppm → 高"，否则按越限项数给中/低；方案固定 `HEN_STEPS` 5 步（降温降氨 → 清粪吸附 → 恢复光照 → 稳压饮水 → 连续 7 日复测）。全指标正常时直接 400，不建档。
- **多智能体会诊链路**：`POST /api/crew` 的 7 条发言顺序固定为 `dispatch → measure → hardware → vision → safety → tool → dispatch`（首尾都是调度中枢，最后一条 `kind="verdict"` 给结论，`tool` 那条记录 `planner.attach(...)` 的调用参数）。**对话是模拟的**：`crew.py` 不调用任何模型（`talk.engine` 恒为 `rules`），所有文字都由 `planner` 的事实确定性拼出；前端按 `crewShown` 逐条播放（turns 一次性返回，节奏是纯前端效果），播完才出「生成治理措施」，下载走 `GET /api/plan`。**每次会诊是一条新的 `talks` 记录、发言只追加到 `turns`**，与 `agent_runs` 同构；同一线索重复会诊会留下多条记录，前端用 `?event=` 只取最近一次。会诊**不修改** `event.status`（仍由 `/api/review` 独占），也不新建方案——方案永远只有一份，`plans` 以 `event` 为主键。

## 3. MQTT 报文契约（板卡侧）

```
broker: 127.0.0.1:<1883 优先，被占用时 18883..18892>
topic:  lingmu/telemetry/<device>        # 通配订阅 lingmu/telemetry/+
qos:    1        retain: false（retain 报文会被拒并记 rejected）
```

```json
{
  "task": "FIELD",
  "actor": "3号板卡",
  "loc": "3-1-2",
  "title": "温度上报",
  "packet": {
    "device": "RMC-003",
    "sample": "S-20261128-001",
    "captured": "2026-11-28T22:20:00+08:00",
    "metric": "温度",
    "value": 38.5,
    "unit": "℃",
    "status": "待复核",
    "version": "1.0"
  }
}
```

服务端校验（任一不过 → 记 `rejected`、**仍然 ack**，不重投）：`topic` 的 device 必须等于 `packet.device`；`packet` ≤20000 字节；`device/sample/metric/unit/status/version` 都是非空 ≤100 字符；`captured` 必须带时区；`value` 必须是有限数字；`status` ∈ 四个状态值。
**异常（非校验类）故意不 ack**，等 broker 重投——这是全项目最正确的工程细节，改 `mqtt_ingest.py` 时不要把它改成"无论如何都 ack"。

## 4. 静态资源白名单（新增文件必看）

`server.py:765` 是**精确匹配元组**：`/`、`/screen`、`/app.js`、`/app.css`、`/theme.css`、`/dashboard.css`、`/assistant.js`、`/controls.js`、`/camera.js`、`/mpegts.js`、`/lucide.min.js`、`/wall.js`、`/wall.css`。
另有：`/posters/[1-9].jpg` → `工作台/samples/<n>.jpg`（`:759`）；`/inspection.jpg,/wall-jishe.png,/wall-bg.png,/wall-title.png,/command-bg.png` → `static/`（`:761`）；`/cousine-(400|700).woff2`（`:763`）。
**新增任何静态文件必须同时改这里，否则 404**（页面"空白"最常见的原因）。

## 5. 绝产鸡两阶段判定（2026-12-01 接入）

| 接口 | 说明 |
|---|---|
| `GET /api/vision` | 返回里多了 `cull`：`{available, name, bytes, classes:["鸡冠","鸡喙"], defaults:{comb_a,comb_L,beak_L}, limits:{comb_a:[128,190], beak_L:[40,240]}, rules:["any","both"], rule}`。`available=false` 表示缺权重或缺 onnxruntime / opencv。 |
| `POST /api/cull-detect` | 请求 `{image: base64 或 data URL（≤12 MB）, name?, source?, thresholds?: {comb_a?, beak_L?}, rule?: "any"\|"both"}`，body 上限 20 MB。阈值会被收进 `limits`；`rule` 非法或阈值不是数字 → 400。 |

`POST /api/cull-detect` 返回：

```
{
  "verdict": "绝产鸡" | "正常鸡" | "未检出鸡冠/喙",
  "cull": true | false | null,          # 没检出冠和喙时为 null
  "detected": bool, "reasons": ["冠肉白", "喙深"],
  "comb": {"confidence", "xyxyn":[x1,y1,x2,y2], "lab":[L,a,b], "pale": bool} | null,
  "beak": {"confidence", "xyxyn", "lab", "dark": bool} | null,
  "chicken": [x1,y1,x2,y2] | null,      # 由冠、喙外扩出来的整鸡框，只为画面标注
  "thresholds": {...}, "rule": "any", "size": [w,h],
  "engine": "onnxruntime", "elapsed_ms": 30, "model": {"name","bytes"}, "stamp": "..."
}
```

- 与 `vision-detect` 一样**不写 history**，也不改任何事件状态；同样受 `MODEL_LOCK` 保护，推理中再请求会 400「已有推理任务」。
- LAB 是 OpenCV 的 8 位刻度（L 0–255，a/b 以 128 为中性）。

- **置信度门槛**（2026-12-01 补）：`thresholds.min_conf` 默认 0.5，范围 0.25–0.95。低于它的冠 / 喙检测不参与判定，返回里的 `ignored` 是被挡掉的个数；全被挡掉时 `verdict` 为「未检出鸡冠/喙」、`cull` 为 null。`GET /api/vision` 的 `cull.defaults / limits` 里也有这一项。

## 6. 接口文档页（2026-12-01 加）

| 地址 | 说明 |
|---|---|
| `GET /apidocs` | 类 Swagger 的接口文档页（`static/apidocs.html` + `apidocs.css` + `apidocs.js`），工作台侧栏「展示 → 接口文档」进入。 |
| `GET /api/openapi.json` | OpenAPI 3.0.3 描述，由 `工作台/apidoc.py` 的 `spec(port)` 生成；可导入 Postman / Apifox。除标准字段外带 `x-guards`（§0 的通用规则）和 `x-mqtt`（§3 的报文契约）。 |

- **清单在 `工作台/apidoc.py`**，是文档页和 `openapi.json` 的唯一数据来源，不参与路由。本文件（API.md）仍是给改代码的人看的细节版，两边说法冲突时以源码为准。
- 每个接口上的扩展标记：`x-writes`（会写库）、`x-danger`（驱动实体设备）、`x-stream`（视频流）、`x-binary`（二进制上传）、`x-config`（整体覆盖配置）、`x-download`（返回附件）、`x-image`（请求体带图）、`x-page`（页面）。
- 文档页的「试一试」**不提供**这四类的在线调用：`x-danger`（`/api/lift`、`/api/drive`、`/api/robot`）、`x-stream`、`x-binary`、`x-config`（`/api/device-settings`、`POST /api/fleet-devices`、`POST /api/scripts`）。其余写接口可以调，页面上有「会写入数据」的提示。
- 静态白名单（§4）多了三项：`/apidocs`、`/apidocs.css`、`/apidocs.js`。
