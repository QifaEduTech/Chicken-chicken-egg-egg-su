"""接口清单：/apidocs 页面与 GET /api/openapi.json 的唯一数据来源。

这里只是“说明书”，不参与任何路由判断——真正的路由仍在 server.py 的 dispatch() / change()。
新增、删除或改名一个接口时必须同步改这里：test_workstation.ApiDocs 会把 server.py 里出现的
接口名与这份清单逐个比对，漏写或多写都会挂测试。

写法：E(方法, 路径, 分组, 一句话, 说明, query=[...], body=[...], returns=..., example=..., 若干标记)
字段元组：(名字, 类型, 是否必填, 说明[, 示例值])
标记：
  writes   会写库（事件、审计、配置等），文档页调用前有提示
  danger   会驱动实体设备（升降 / 底盘 / 机器人），文档页不提供在线调用
  stream   长连接视频流，文档页不提供在线调用
  binary   请求体是原始二进制（上传），文档页不提供在线调用
  config   整体覆盖一份配置（设备连接 / 演示设备表 / 演示话术），文档页不提供在线调用，免得误点冲掉现场配置
  image    请求体里要带一张图，文档页提供选图
  page     浏览器页面，不是数据接口
  download 返回的是附件（CSV / Markdown / JSON 文件）
"""

TITLE = "灵眸智检 · 接口文档"
VERSION = "1.0"

TAGS = [
    ("系统与配置", "健康检查、当前配置、主快照。页面启动时最先调用的一组。"),
    ("任务与事件", "巡检任务、线索建档、人工复核、岗位交接、台账导出。event 是唯一聚合根。"),
    ("证据素材", "图片 / 视频 / 音频素材的上传、抓帧与读取。"),
    ("采集与报文", "板卡采集报文入库。HTTP 入口与 MQTT 订阅走同一段逻辑。"),
    ("异常处置", "设备告警建档、环境型绝产分析、治理方案、异常报告库、异常汇总。"),
    ("多智能体会诊", "七段式会诊与「数据演示」话术。对话由规则确定性生成，不调用模型。"),
    ("视觉与模型", "绝产鸡两阶段判定、通用目标检测、模型权重管理、事件级推理与摘要。"),
    ("巡检智能体", "事件查询、巡检日报、核查清单，以及把建议转成核查任务。"),
    ("设备与实时画面", "设备连接配置、连通性探测、实时视频流，以及升降 / 底盘 / 机器人控制。"),
    ("指挥大屏", "大屏作战板数据。"),
    ("页面", "浏览器直接打开的页面地址。"),
]

GUARDS = [
    ("Host 头", "必须精确等于 127.0.0.1:<端口> 或 localhost:<端口>", "403 仅允许本机访问"),
    ("写操作来源", "所有 POST 必须带请求头 X-Workstation: local，且 Origin 缺省或与 Host 同源", "403 无效操作来源"),
    ("请求体大小", "POST /api/* 的 JSON 不超过 100000 字节；vision-detect / cull-detect 放宽到 20 MB", "400 请求大小无效"),
    ("请求体形状", "必须是 JSON 对象（上传类接口除外，它们直接收二进制）", "400 需要 JSON 对象"),
    ("错误映射", "参数问题 → 400；找不到 → 404；其它 → 500（文案被泛化，真实原因只在日志）", '{"error": "…"}'),
]

ENDPOINTS = []


def E(method, path, tag, summary, desc="", query=(), body=(), returns="", example=None, sample=None, **flags):
    ENDPOINTS.append({"method": method, "path": path, "tag": tag, "summary": summary, "desc": desc,
                      "query": list(query), "body": list(body), "returns": returns,
                      "example": example, "sample": sample, "flags": flags})


TASK = ("task", "string", True, "任务号", "TRAIN")
TASK_OPT = ("task", "string", False, "任务号，默认 TRAIN", "TRAIN")
EVENT = ("event", "string", True, "线索（事件）号", "DEMO-001")
ACTOR = ("actor", "string", True, "操作人，≤80 字", "值班员")

# ---------------------------------------------------------------- 系统与配置
E("GET", "/api/health", "系统与配置", "健康检查",
  "启动器靠它判断“这个端口是不是本项目”，application 字段不能改。",
  returns="application / status / data（数据目录）/ build（前后端版本号）/ pid",
  example={"application": "lingmu-workstation", "status": "ok", "data": "…/工作台/data", "build": "2026-12-01.3", "pid": 12345})
E("GET", "/api/config", "系统与配置", "当前运行配置",
  "设备连接、相机流地址、已加载的检测权重、本机大模型、机器人控制桥是否就绪。",
  returns="device / camera / cameraStreams / cameraAuto / cameraHost / still / model（文件名）/ llm（空串=未接模型）/ bridge / build")
E("GET", "/api/state", "系统与配置", "主快照",
  "工作台首页与大多数页面的数据来源，前端每 4 秒轮询一次。assets 不含磁盘路径；activity 是最近 30 条审计。",
  query=[TASK_OPT],
  returns="task / tasks / assets / events / activity / plans / rules / talks / reports / report_total / report_file")
E("GET", "/api/mqtt", "系统与配置", "MQTT 接入状态",
  "未启用时只返回 enabled=false、connected=false。",
  returns="enabled / connected / host / port / topic / received / rejected / last_event / last_received / error")
E("GET", "/api/openapi.json", "系统与配置", "本文档的 OpenAPI 3.0 描述",
  "可导入 Postman、Apifox 等工具。内容由 工作台/apidoc.py 生成。",
  returns="OpenAPI 3.0.3 文档；额外带 x-guards（通用规则）与 x-mqtt（报文契约）")

# ---------------------------------------------------------------- 任务与事件
E("POST", "/api/task", "任务与事件", "新建巡检任务",
  body=[("title", "string", True, "任务名称，≤80 字", "接口文档试建任务"),
        ("scope", "string", True, "field（现场巡检）或 sample（回放档案）", "sample")],
  returns="新任务号（RUN-*）", example={"id": "RUN-1A2B3C4D5E6F"}, writes=True)
E("GET", "/api/event", "任务与事件", "线索详情",
  "history[].payload 已解析为对象；history 最后一条的 id 就是复核要回传的 revision。",
  query=[("id", "string", True, "线索号", "DEMO-001")],
  returns="event / history / telemetry / plan（没有治理方案时为 null）")
E("POST", "/api/event", "任务与事件", "人工线索建档",
  "素材必须属于同一个任务，否则 404。",
  body=[TASK, ("asset", "string", True, "素材号（S-* 或 AS-*）", "S-png-1"),
        ("title", "string", True, "线索标题，≤100 字", "疑似弱鸡"), ("loc", "string", True, "笼位，≤80 字", "3-1-2"),
        ACTOR, ("owner", "string", False, "复核负责人，≤80 字", ""),
        ("offset", "number", False, "素材时间点（秒），0–864000", 0),
        ("note", "string", False, "备注，≤3000 字", "")],
  returns="新线索号（EV-*）", example={"id": "EV-1A2B3C4D5E6F"}, writes=True)
E("POST", "/api/review", "任务与事件", "人工复核（改状态的唯一入口）",
  "revision 是乐观锁：必须等于该线索当前最新一条审计的 id（先调 GET /api/event，取 history 最后一条的 id）。"
  "不相等会返回 400「记录已更新，请重新打开详情后复核」。",
  body=[EVENT, ACTOR, ("status", "string", True, "待复核 / 需补证 / 已处理 / 误报", "已处理"),
        ("revision", "integer", True, "当前最新审计 id", 6), ("note", "string", True, "复核说明，≤3000 字", "已复核")],
  returns="线索号", example={"id": "DEMO-001"}, writes=True)
E("POST", "/api/handoff", "任务与事件", "岗位交接",
  "写一条“岗位交接”审计；带 asset 时该素材必须属于同一任务，线索原先没有素材会顺带补上。",
  body=[EVENT, ACTOR, ("role", "string", True, "硬件检测 / 嵌入式采集 / 视觉研判 / 应用核查", "视觉研判"),
        ("asset", "string", False, "随交接补充的素材号", ""), ("note", "string", True, "交接说明，≤3000 字", "转视觉岗复核")],
  returns="线索号", example={"id": "DEMO-001"}, writes=True)
E("GET", "/api/export", "任务与事件", "导出巡检台账",
  "csv 为 UTF-8-BOM，单元格做了防公式注入处理。",
  query=[TASK_OPT, ("format", "string", False, "json（默认）或 csv", "json")],
  returns="json：generated / task / assets / cases；csv：一行一条线索", download=True)

# ---------------------------------------------------------------- 证据素材
E("POST", "/api/upload", "证据素材", "上传素材",
  "参数放在地址栏，请求体是文件的原始二进制（不是表单）。支持 jpg / png / webp / mp4 / webm / wav / mp3，"
  "≤256 MB，文件头必须与扩展名一致。带 camera 时只接受现场任务、已配置该侧相机、≤12 MB 的 JPEG。",
  query=[TASK, ("name", "string", True, "文件名（含扩展名）", "frame.jpg"),
         ("source", "string", False, "来源说明；不带 camera 时必填", "手机拍摄"),
         ("captured", "string", False, "拍摄时间，带时区的 ISO 字符串", "2026-12-01T10:00:00+08:00"),
         ("camera", "string", False, "left 或 right：把实时预览抓帧存为素材", "")],
  returns="新素材号（AS-*）", example={"id": "AS-1A2B3C4D5E6F"}, writes=True, binary=True)
E("POST", "/api/capture", "证据素材", "向设备抓一张单帧图",
  "调设备的 HTTP 单帧接口，成功后登记为素材。需要设备在线。",
  body=[TASK], returns="新素材号", example={"id": "AS-1A2B3C4D5E6F"}, writes=True)
E("GET", "/media/{id}", "证据素材", "读取素材文件",
  "支持 Range 分段读取（视频拖动）。S-* 读随包样片，AS-* 读上传目录。",
  query=[("id", "path", True, "素材号", "S-png-1")],
  returns="文件流，Content-Type 为素材的类型")
E("GET", "/api/cameras", "证据素材", "相机清单",
  "依赖 工作台/camera_reference.json；该文件不存在时 items 为空。",
  returns="items[{id, label, url, kind, read, note, playable, side, configured}]")

# ---------------------------------------------------------------- 采集与报文
PACKET = {"device": "RMC-003", "sample": "S-20261201-001", "captured": "2026-12-01T10:00:00+08:00",
          "metric": "温度", "value": 38.5, "unit": "℃", "status": "待复核", "version": "1.0"}
E("POST", "/api/intake", "采集与报文", "采集报文建档",
  "为一条采集报文新建线索并入库。与 MQTT 订阅共用同一段逻辑：同一 (device, sample) 且内容相同返回 duplicate=true，"
  "内容不同则 400。",
  body=[TASK, ("actor", "string", True, "上报方，≤80 字", "3号板卡"), ("loc", "string", True, "笼位，≤80 字", "3-1-2"),
        ("title", "string", True, "线索标题，≤100 字", "温度上报"),
        ("packet", "object", True, "采集报文，字段见本页底部「MQTT 报文」", PACKET)],
  returns="线索号；重复报文带 duplicate=true", example={"id": "EV-1A2B3C4D5E6F"}, writes=True)
E("POST", "/api/telemetry", "采集与报文", "给已有线索补一条报文",
  "主键是 (device, sample)。packet.metric 用英文键（如 motor_temp）且越过阈值时，会自动生成治理方案。",
  body=[EVENT, ("actor", "string", True, "上报方", "3号板卡"),
        ("packet", "object", True, "采集报文，≤16000 字节", PACKET)],
  returns="线索号；完全重复时只返回 duplicate=true", example={"id": "DEMO-001"}, writes=True)
E("GET", "/api/readings", "采集与报文", "最近的板卡读数",
  query=[TASK], returns="最多 12 条 [{packet, loc, event}]，按接收时间倒序")

# ---------------------------------------------------------------- 异常处置
E("POST", "/api/anomaly", "异常处置", "设备告警建档",
  "设备已判定异常时调用。metric 必须用规则表里的英文键：motor_temp > 85、motor_current > 8、battery_v < 46、"
  "vibration > 3.5、camera_fps < 15、lift_limit >= 1、dust > 5、humidity > 85。没越过阈值返回 400，不建档。"
  "也可以直接给 code 绕过阈值比较。",
  body=[TASK, ("device", "string", True, "设备号，≤100 字", "RMC-003"),
        ("metric", "string", False, "指标英文键", "motor_temp"), ("value", "number", True, "实测值", 92.5),
        ("unit", "string", False, "单位，缺省用规则里的", "℃"), ("loc", "string", False, "笼位", "3-1-2"),
        ("actor", "string", False, "上报人，缺省「设备上报」", ""), ("code", "string", False, "异常代码", ""),
        ("message", "string", False, "说明，≤300 字", "")],
  returns="新线索号与治理方案（plan.steps 为 5 步）", writes=True)
E("POST", "/api/henhouse", "异常处置", "环境快照型绝产分析",
  "一次上报 6 项环境指标，逐项比对适宜区间，生成分析表和复合治理方案。6 项全在适宜区间返回 400，不建档。",
  body=[TASK, ("device", "string", True, "设备号", "ENV-001"),
        ("values", "object", True, "6 项环境指标",
         {"hen_temp": 31.5, "hen_humidity": 78, "hen_nh3": 32, "hen_light": 6, "hen_water": 0.12, "egg_rate": 4}),
        ("loc", "string", False, "笼位", "A 区"), ("actor", "string", False, "上报人，缺省「环境监测」", ""),
        ("message", "string", False, "说明，≤300 字", "")],
  returns="新线索号与治理方案（plan.analysis 为 6 行分析表）", writes=True)
E("GET", "/api/plan", "异常处置", "下载某条线索的治理措施",
  "该线索没有方案时返回 404。",
  query=[EVENT, ("format", "string", False, "md（默认）或 csv", "md")],
  returns="md：标题 / 摘要 / 可能原因 / 5 步表格；csv：每步一行", download=True)
E("GET", "/api/reports", "异常处置", "异常报告库列表",
  "读的是独立文件 data/anomaly_reports.sqlite3，不读主库。",
  query=[("task", "string", False, "任务号，留空=全部", "TRAIN"), ("level", "string", False, "级别：高 / 中 / 低", ""),
         ("limit", "integer", False, "条数，默认 50", 50)],
  returns="file / total / rows[]（steps、causes 已解析为数组）")
E("GET", "/api/reports.csv", "异常处置", "导出异常报告",
  query=[("task", "string", False, "任务号，留空=全部", "TRAIN")],
  returns="UTF-8-BOM 的 CSV，一行一个处置步骤", download=True)
E("GET", "/api/fleet", "异常处置", "异常汇总",
  "设备读数是模拟值（按 3 分钟周期漂移，同一秒内两次请求一致）。",
  query=[("task", "string", False, "任务号；给了才统计待办线索", "TRAIN")],
  returns="generated / limit / devices[] / stats / areas[]")
E("POST", "/api/fleet-crew", "异常处置", "异常汇总一键会诊",
  "服务端按 at 时刻重算该设备读数（不信任前端传的数值）；越过告警线才建档并会诊，已有在办方案则复用。",
  body=[TASK, ("device", "string", True, "设备号", "RMC-003"),
        ("at", "string", False, "页面拿到汇总的时刻（/api/fleet 的 generated），只接受最近 10 分钟", ""),
        ("actor", "string", False, "操作人，缺省「值班员」", "")],
  returns="同 POST /api/crew，另带 event（线索号）与 created（是否新建）", writes=True)
E("GET", "/api/fleet-devices", "异常处置", "异常汇总的设备表",
  returns="rows / custom（false=用内置 12 台）/ max / kinds[{kind, alarm, warn, metric}]")
E("POST", "/api/fleet-devices", "异常处置", "保存 / 重置设备表",
  "整表覆盖，1–40 行，设备号唯一。传 {\"reset\": true} 则清空回到内置 12 台。演示配置，不写审计。",
  body=[("rows", "array", False, "设备行：device / kind / label / loc / area / temp / hum / drift / offline", []),
        ("reset", "boolean", False, "true=恢复内置设备表", True)],
  sample={"reset": True},
  returns="同 GET /api/fleet-devices", writes=True, config=True)

# ---------------------------------------------------------------- 多智能体会诊
E("GET", "/api/crew", "多智能体会诊", "会诊记录",
  "三种用法：带 id 取某次会诊全文；带 event 取该线索最近一次会诊；只给 task 取最近的会诊列表。",
  query=[TASK_OPT, ("event", "string", False, "线索号", ""), ("id", "string", False, "会诊号", "")],
  returns="全文：talk / turns / plan；列表：数组")
E("POST", "/api/crew", "多智能体会诊", "发起一次会诊",
  "线索必须属于该任务且带有异常（单指标告警或环境型绝产）。写 1 条会诊、7 条发言、1 条审计；不改线索状态。",
  body=[TASK, EVENT, ACTOR], returns="talk / turns（7 条）/ plan", writes=True)
E("GET", "/api/scripts", "多智能体会诊", "演示话术",
  query=[TASK_OPT], returns="task / tokens / saved / rows[{seq, speaker, name, role, icon, kind, title, text, source}]")
E("POST", "/api/scripts", "多智能体会诊", "保存 / 重置演示话术",
  "只影响此后的会诊，已存的发言不改写。seq 必须是 0–6，text ≤1200 字。配置项，不写审计。",
  body=[TASK, ("items", "array", False, "要保存的话术：[{seq, text, title?}]", [{"seq": 0, "text": "各岗位注意，开始会诊。"}]),
        ("reset", "boolean", False, "true=清空全部自定义话术", False)],
  sample={"task": "TRAIN", "items": [{"seq": 0, "text": "各岗位注意，开始会诊。"}]},
  returns="同 GET /api/scripts", writes=True, config=True)

# ---------------------------------------------------------------- 视觉与模型
E("GET", "/api/vision", "视觉与模型", "视觉模型信息",
  returns="model / classes / mock / cull（绝产判定是否可用、默认阈值与上下限）/ model_limit / image_limit / build")
E("POST", "/api/cull-detect", "视觉与模型", "绝产鸡两阶段判定",
  "先检测鸡冠 / 鸡喙，再按框内 LAB 颜色下结论。只出候选结论，不写库。同一时刻只允许一个推理任务。",
  body=[("image", "string", True, "图片的 base64 或 data URL，≤12 MB", "data:image/jpeg;base64,…"),
        ("thresholds", "object", False, "comb_a 128–190（默认 148）、beak_L 40–240（默认 135）、min_conf 0.25–0.95（默认 0.5）",
         {"comb_a": 148, "beak_L": 135, "min_conf": 0.5}),
        ("rule", "string", False, "any（任一命中即判绝产，默认）或 both（两项都命中）", "any"),
        ("name", "string", False, "文件名，≤120 字", ""), ("source", "string", False, "来源，≤20 字", "upload")],
  returns="verdict / cull / detected / ignored / reasons / comb / beak / chicken / thresholds / rule / size / elapsed_ms",
  example={"verdict": "绝产鸡", "cull": True, "detected": True, "ignored": 0, "reasons": ["冠肉白"],
           "comb": {"confidence": 0.97, "xyxyn": [0.41, 0.18, 0.58, 0.33], "lab": [171.0, 139.0, 141.0], "pale": True},
           "beak": {"confidence": 0.96, "xyxyn": [0.36, 0.34, 0.45, 0.42], "lab": [158.0, 131.0, 150.0], "dark": False},
           "rule": "any", "elapsed_ms": 30},
  image=True)
E("POST", "/api/vision-detect", "视觉与模型", "通用目标检测",
  "用当前加载的 ONNX 权重检测一张图。不写库。未配置权重返回 400。页面上的通用检测入口目前已关闭，接口仍保留。",
  body=[("image", "string", True, "图片的 base64 或 data URL，≤12 MB", "data:image/jpeg;base64,…"),
        ("name", "string", False, "文件名", ""), ("source", "string", False, "来源", "upload")],
  returns="boxes[{label, confidence, xyxyn}] / engine / elapsed_ms / model / stamp", image=True)
E("POST", "/api/vision-model", "视觉与模型", "上传检测权重",
  "请求体是 .onnx 文件的原始二进制（≤256 MB）。先试加载，通过才落盘并切换；mock=1 只登记文件名，不切换权重。",
  query=[("name", "string", True, "文件名", "model.onnx"), ("mock", "string", False, "1=演示上传，不真的切换", "")],
  returns="ok / mock / name / bytes / sha / at / model", writes=True, binary=True)
E("POST", "/api/infer", "视觉与模型", "对线索的素材做模型研判",
  "检测框存进该线索的审计记录。会让 revision 前进。",
  body=[EVENT, ACTOR], returns="asset / model / sha256 / boxes / engine / elapsed_ms", writes=True)
E("POST", "/api/summary", "视觉与模型", "生成线索摘要",
  "调本机 Ollama 生成中文摘要并写一条审计。未接本机模型时返回 400。",
  body=[EVENT, ACTOR], returns="summary", writes=True)

# ---------------------------------------------------------------- 巡检智能体
E("POST", "/api/agent-run", "巡检智能体", "向智能体提问 / 跑工具",
  "mode=ask 需要本机模型；search / report / checks 是纯查询，不依赖模型。每次调用都会存一条运行记录。",
  body=[TASK, ("mode", "string", True, "ask / search / report / checks", "report"),
        ("question", "string", False, "mode=ask 时必填，≤500 字", ""),
        ("keyword", "string", False, "关键词，≤100 字", ""), ("status", "string", False, "按状态筛选", ""),
        ("today", "boolean", False, "只看今天", False)],
  sample={"task": "TRAIN", "mode": "report"},
  returns="整包结果（含运行号、命中的线索、建议）", writes=True)
E("GET", "/api/agent-history", "巡检智能体", "最近的智能体运行",
  query=[TASK], returns="数组，最多 12 条")
E("POST", "/api/agent-assign", "巡检智能体", "把智能体建议转成核查任务",
  "一条建议只能转一次。",
  body=[TASK, ("run", "string", True, "运行号（agent-run 返回的 id）", ""), EVENT,
        ("actor", "string", True, "负责人，≤80 字", "值班员")],
  returns="线索号", writes=True)

# ---------------------------------------------------------------- 设备与实时画面
PROFILE = ("profile", "object", True, "当前连接配置，必须与 GET /api/config 的 device 完全一致", {})
E("POST", "/api/device-settings", "设备与实时画面", "保存设备连接配置",
  "整份覆盖。stream_left / stream_right：auto=按相机地址自动生成，空串=停用，其余=完整 FLV 地址，省略=沿用上次。",
  body=[("host", "string", True, "工控机地址，局域网 IPv4", "192.168.1.126"), ("ssh", "integer", True, "SSH 端口", 22),
        ("user", "string", True, "SSH 用户名", "iray"), ("camera", "integer", True, "相机端口", 8080),
        ("lift", "integer", True, "升降接口端口", 15000),
        ("cam_host", "string", False, "相机地址，空串=与工控机同址", ""),
        ("cam_id", "string", False, "相机设备号，1–32 位数字", "7206891162728099840"),
        ("stream_left", "string", False, "左相机流", "auto"), ("stream_right", "string", False, "右相机流", "auto")],
  returns="保存后的连接配置（对象本身，没有外层包裹）", writes=True, config=True)
E("POST", "/api/device-test", "设备与实时画面", "探测设备三个端口",
  "只做 TCP 连通性探测，不发任何控制指令。",
  body=[PROFILE], returns="ssh / camera / lift 三个布尔值", example={"ssh": False, "camera": False, "lift": False})
E("POST", "/api/probe", "设备与实时画面", "探测相机端口",
  body=[], sample={}, returns="reachable / stamp", example={"reachable": False, "stamp": "2026-12-01T10:00:00+08:00"})
E("GET", "/api/live", "设备与实时画面", "实时画面（FLV 流）",
  "「实时画面」页使用。需要请求头 X-Workstation: local；同时最多 4 路。上游不是 FLV 返回 502。",
  query=[("side", "string", True, "left 或 right", "left")], returns="video/x-flv 长连接", stream=True)
E("GET", "/api/camera-stream", "设备与实时画面", "现场任务的相机流",
  "与 /api/live 用同一个转发器，但只允许现场巡检任务。",
  query=[("side", "string", True, "left 或 right", "left"), TASK, ("ref", "string", False, "相机清单里的条目号", "")],
  returns="video/x-flv 长连接", stream=True)
E("POST", "/api/lift", "设备与实时画面", "升降机构到指定高度",
  "物理动作。只允许现场巡检任务，且必须带 confirm=true（表示已在现场确认升降空间）。",
  body=[PROFILE, TASK, ("high", "number", True, "目标高度", 0), ("confirm", "boolean", True, "必须为 true", True)],
  returns="high / status / reply", danger=True)
E("POST", "/api/drive", "设备与实时画面", "底盘键控",
  "物理动作，经 SSH 键控底盘。首次连接先返回主机指纹，核对后带 trust 重发才建立会话。",
  body=[PROFILE, TASK, ("session", "string", False, "会话令牌", ""),
        ("action", "string", True, "login / disconnect / forward / back / left / right / stop", "stop"),
        ("password", "string", False, "SSH 密码（仅 login）", ""), ("trust", "string", False, "已核对的主机指纹", "")],
  returns="session / fingerprint / stopKeySent 三者之一", danger=True)
E("POST", "/api/robot", "设备与实时画面", "机器人控制桥",
  "物理动作，转发到本机 ROS 桥 127.0.0.1:18771。未配置 LINGMU_ROBOT_KEY 时返回 400。",
  body=[TASK, ("action", "string", True, "status / arm / stop / forward / back / left / right", "status"),
        ("token", "string", False, "点动授权", "")],
  returns="控制桥返回的 JSON", danger=True)

# ---------------------------------------------------------------- 指挥大屏 / 页面
E("GET", "/api/board", "指挥大屏", "作战板全量数据",
  "由 wall_board.build() 现场派生。", query=[TASK_OPT],
  returns="meta / stats / progress / roles / stages / nodes / edges / handoff / assignments / chapters")
E("GET", "/", "页面", "巡检工作台", query=[("task", "string", False, "任务号", "TRAIN")], returns="HTML 页面", page=True)
E("GET", "/screen", "页面", "指挥大屏", query=[("task", "string", False, "任务号", "TRAIN")], returns="HTML 页面", page=True)
E("GET", "/apidocs", "页面", "接口文档（本页）", returns="HTML 页面", page=True)

MQTT = {
    "broker": "127.0.0.1:1883（被占用时依次尝试 18883–18892）",
    "topic": "lingmu/telemetry/<device>",
    "subscribe": "lingmu/telemetry/+",
    "qos": 1,
    "retain": False,
    "payload": {"task": "FIELD", "actor": "3号板卡", "loc": "3-1-2", "title": "温度上报", "packet": PACKET},
    "rules": [
        "主题里的 device 必须等于 packet.device",
        "packet 不超过 20000 字节",
        "device / sample / metric / unit / status / version 都是非空、≤100 字的字符串",
        "captured 必须带时区；value 必须是有限数字",
        "status 只能是：待复核 / 需补证 / 已处理 / 误报",
        "retain 报文会被拒收",
        "校验不通过：计入 rejected，仍然确认（不重投）；程序异常：不确认，等 broker 重投",
    ],
    "note": "入库逻辑与 POST /api/intake 完全相同。",
}

JSON_TYPES = {"string", "number", "integer", "boolean", "object", "array"}


def _prop(field):
    name, kind, required, desc = field[:4]
    out = {"type": kind if kind in JSON_TYPES else "string", "description": desc}
    if len(field) > 4 and field[4] not in ("", None):
        out["example"] = field[4]
    return out


def _sample(e):
    """「试一试」里预填的请求体：优先用手写的 sample，否则取必填字段和带示例的可选字段。"""
    if e["sample"] is not None:
        return e["sample"]
    out = {}
    for f in e["body"]:
        has = len(f) > 4 and f[4] not in ("", None, [], {})
        if f[2] or has:
            out[f[0]] = f[4] if len(f) > 4 else ""
    return out


def spec(port=8770):
    """生成 OpenAPI 3.0.3 文档（字典）。"""
    paths = {}
    for e in ENDPOINTS:
        fl = e["flags"]
        op = {"tags": [e["tag"]], "summary": e["summary"], "description": e["desc"],
              "operationId": e["method"].lower() + e["path"].replace("/", "_").replace("{", "").replace("}", "").replace(".", "_").replace("-", "_")}
        params = []
        for f in e["query"]:
            where = "path" if f[1] == "path" else "query"
            p = {"name": f[0], "in": where, "required": bool(f[2]) or where == "path", "description": f[3],
                 "schema": {"type": f[1] if f[1] in JSON_TYPES else "string"}}
            if len(f) > 4 and f[4] not in ("", None):
                p["example"] = f[4]
            params.append(p)
        if e["method"] == "POST":
            params.append({"name": "X-Workstation", "in": "header", "required": True, "description": "固定为 local",
                           "schema": {"type": "string", "enum": ["local"]}})
        if params:
            op["parameters"] = params
        if e["method"] == "POST":
            if fl.get("binary"):
                op["requestBody"] = {"required": True, "content": {"application/octet-stream": {
                    "schema": {"type": "string", "format": "binary"}}}}
            else:
                schema = {"type": "object", "properties": {f[0]: _prop(f) for f in e["body"]}}
                need = [f[0] for f in e["body"] if f[2]]
                if need:
                    schema["required"] = need
                op["requestBody"] = {"required": True, "content": {"application/json": {
                    "schema": schema, "example": _sample(e)}}}
        if fl.get("stream"):
            kind = "video/x-flv"
        elif fl.get("page"):
            kind = "text/html"
        elif fl.get("download") or e["path"].startswith("/media/"):
            kind = "application/octet-stream"
        else:
            kind = "application/json"
        ok = {"description": e["returns"] or "成功"}
        body = {"schema": {"type": "string", "format": "binary"}} if kind != "application/json" else {"schema": {"type": "object"}}
        if e["example"] is not None:
            body["example"] = e["example"]
        ok["content"] = {kind: body}
        op["responses"] = {"200": ok}
        if not fl.get("page"):
            op["responses"]["400"] = {"$ref": "#/components/responses/BadRequest"}
            op["responses"]["403"] = {"$ref": "#/components/responses/Forbidden"}
            op["responses"]["404"] = {"$ref": "#/components/responses/NotFound"}
        for k in ("writes", "danger", "stream", "binary", "config", "download", "page", "image"):
            if fl.get(k):
                op["x-" + k] = True
        paths.setdefault(e["path"], {})[e["method"].lower()] = op
    err = {"type": "object", "properties": {"error": {"type": "string", "description": "给人看的中文原因"}}}
    resp = lambda d, ex: {"description": d, "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}, "example": {"error": ex}}}}
    return {
        "openapi": "3.0.3",
        "info": {"title": TITLE, "version": VERSION,
                 "description": "单机工作站的全部 HTTP 接口。只监听 127.0.0.1；所有写操作都要带请求头 X-Workstation: local。"},
        "servers": [{"url": f"http://127.0.0.1:{port}", "description": "本机工作台"}],
        "tags": [{"name": n, "description": d} for n, d in TAGS],
        "paths": paths,
        "components": {"schemas": {"Error": err}, "responses": {
            "BadRequest": resp("参数缺失、格式不对或业务规则不允许", "任务为空或格式不正确"),
            "Forbidden": resp("不是本机访问，或写操作缺少 X-Workstation: local", "无效操作来源"),
            "NotFound": resp("接口、线索、素材或方案不存在", "未知接口")}},
        "x-guards": [{"gate": g, "rule": r, "fail": f} for g, r, f in GUARDS],
        "x-mqtt": MQTT,
    }


def names():
    """清单里所有 /api/ 接口名（不带前缀），给一致性测试用。"""
    return {e["path"][5:] for e in ENDPOINTS if e["path"].startswith("/api/")}
