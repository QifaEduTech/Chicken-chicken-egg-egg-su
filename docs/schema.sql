-- 灵眸智检 · 学生一键部署版 —— 数据库真实结构
-- 由工作台/data/inspection.sqlite3 的 sqlite_master 直接导出（2026-11-28，init() 首次建库后）。
-- 权威来源：工作台/server.py 的 init()（tasks/assets/events/history/telemetry）
--           + 工作台/agent.py 的 SCHEMA（agent_runs/agent_checks）
--           + 工作台/devices.py 的 SCHEMA（device_profile/device_hostkeys）
--           + 工作台/planner.py 的 SCHEMA（plans）
--           + 工作台/crew.py 的 SCHEMA（talks/turns/scripts）
-- 共 13 张表 + 5 个索引（主库）。
-- 另有第 14 张表在**独立库** `工作台/data/anomaly_reports.sqlite3` 的 `anomaly_reports`，见文件末尾。
-- 注意：项目**没有迁移机制**（只有 CREATE TABLE IF NOT EXISTS）。改表结构必须自己写幂等 ALTER。

CREATE TABLE tasks (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    scope TEXT NOT NULL,          -- 'sample'（回放档案）| 'field'（现场巡检）
    stamp TEXT NOT NULL           -- ISO8601 带时区
);

CREATE TABLE assets (
    id TEXT PRIMARY KEY,          -- 'S-*' = 随包样例（samples/ 只读），'AS-*' = 上传（data/uploads）
    task TEXT REFERENCES tasks(id),
    name TEXT,
    mime TEXT,
    path TEXT,                    -- 相对 data/uploads 的文件名，或 samples/ 下的文件名
    source TEXT,                  -- 人读的来源描述
    captured TEXT,                -- 设备拍摄时间（ISO，可能为空）
    stamp TEXT,
    digest TEXT                   -- 文件 sha256，用于跨任务重复检测
);

CREATE TABLE events (            -- 全系统唯一聚合根
    id TEXT PRIMARY KEY,          -- 'EV-XXXXXXXXXXXX'
    task TEXT REFERENCES tasks(id),
    asset TEXT REFERENCES assets(id),   -- 可为空：先建档后取证
    title TEXT,
    loc TEXT,                     -- 笼位，如 '1-2-3'
    actor TEXT,                   -- 建档人
    owner TEXT,                   -- 复核负责人
    status TEXT,                  -- '待复核'|'需补证'|'已处理'|'误报'（应用层校验，无 CHECK）
    offset REAL,                  -- 视频时间点（秒），0..864000
    stamp TEXT,
    updated TEXT
);

CREATE TABLE history (           -- 只追加审计日志；max(id) 同时是乐观锁版本号
    id INTEGER PRIMARY KEY,       -- 自增；跨库合并会重号，勿依赖
    event TEXT REFERENCES events(id),
    stamp TEXT,
    role TEXT,                    -- '硬件检测'|'嵌入式采集'|'视觉研判'|'应用核查'
    actor TEXT,
    action TEXT,                  -- 如 '人工复核 · 已处理'、'采集报文入库'、'本地模型推理'
    note TEXT,
    payload TEXT                 -- JSON 文本；推理框、复核前后值、报文键都放这里
);

CREATE TABLE telemetry (        -- 原始板卡报文，天然幂等
    sample TEXT,
    device TEXT,
    event TEXT REFERENCES events(id),
    received TEXT,
    raw TEXT,                    -- 原始 JSON 文本（去重时与 incoming 比对）
    PRIMARY KEY (device, sample)
);

CREATE TABLE device_profile (   -- 单行表，整包 JSON
    id INTEGER PRIMARY KEY CHECK(id=1),
    profile TEXT NOT NULL        -- {host,ssh,user,camera,lift,cam_host,cam_id,stream_left?,stream_right?}；老库缺 cam_* 时 profile() 补默认
);

CREATE TABLE device_hostkeys (  -- SSH 主机指纹 pinning
    endpoint TEXT PRIMARY KEY,   -- 'host:port'
    fingerprint TEXT NOT NULL
);

CREATE TABLE agent_runs (       -- 每次 AI 查询的完整快照（含 records）
    id TEXT PRIMARY KEY,         -- 'AG-XXXXXXXXXXXX'
    task TEXT REFERENCES tasks(id),
    stamp TEXT,
    result TEXT                  -- JSON 文本，直接回给前端的整个对象
);

CREATE TABLE agent_checks (     -- AI 建议 → 人工确认后的一次性派发凭证
    event TEXT PRIMARY KEY REFERENCES events(id),
    run TEXT REFERENCES agent_runs(id),
    actor TEXT,
    stamp TEXT
);

CREATE INDEX events_by_task ON events(task, stamp);
CREATE INDEX history_by_event ON history(event, id);
CREATE INDEX runs_by_task ON agent_runs(task, stamp);

CREATE TABLE plans (                              -- 异常治理方案：一条异常线索对应一行
    event TEXT PRIMARY KEY REFERENCES events(id), -- 挂靠的巡检线索（与 history 同一聚合根）
    code TEXT NOT NULL,                           -- 规则代码，如 MOTOR_TEMP
    title TEXT NOT NULL,                          -- 异常名称，如"驱动电机温度偏高"
    level TEXT NOT NULL,                          -- 高 / 中 / 低
    device TEXT,                                  -- 上报设备编号
    metric TEXT,                                  -- 指标键，如 motor_temp
    metric_label TEXT,                            -- 中文指标名，如"电机温度"
    value REAL,                                   -- 实测值
    unit TEXT,
    threshold TEXT,                               -- 判定阈值文本，如 "> 85 ℃"
    summary TEXT,                                 -- 现象概述（规则生成，模型可改写）
    causes TEXT,                                  -- JSON 数组：可能原因
    steps TEXT,                                   -- JSON 数组：[{n,action,role,due,accept}]
    analysis TEXT,                                -- JSON 数组：环境型绝产的分析表 [{metric,label,value,unit,normal,status,effect}]；单指标异常为 NULL
    engine TEXT,                                  -- rules（本地规则）| model（本机模型润色过）
    model TEXT,                                   -- 实际使用的模型名
    stamp TEXT,
    updated TEXT
);
CREATE INDEX plans_by_stamp ON plans(stamp);

-- ── 多智能体会诊（crew.py）：一次会诊 = 一条 talks + 7 条 turns，只追加不改写 ──
CREATE TABLE talks (
    id TEXT PRIMARY KEY,          -- TL-*（ident("TL")）
    task TEXT REFERENCES tasks(id),
    event TEXT REFERENCES events(id),  -- 会诊对象：必须是带异常的事件
    level TEXT,                   -- 高|中|低（来自 planner.RULES）
    code TEXT,                    -- 规则码，如 MOTOR_TEMP
    metric TEXT,                  -- 指标键，如 motor_temp
    value REAL,
    unit TEXT,
    threshold TEXT,
    engine TEXT,                  -- rules | model
    model TEXT,
    verdict TEXT,                 -- 最后一条发言的结论
    stamp TEXT
);

CREATE TABLE turns (
    id INTEGER PRIMARY KEY,       -- 只追加：seq 递增，永不 UPDATE/DELETE
    talk TEXT REFERENCES talks(id),
    seq INTEGER,                  -- 0..6
    speaker TEXT,                 -- dispatch|measure|hardware|vision|safety|tool
    title TEXT,
    role TEXT,                    -- 展示用岗位（硬件检测/嵌入式采集/视觉研判/应用核查/工具调用）
    kind TEXT,                    -- talk（发言）| tool（工具调用）| verdict（结论）
    text TEXT,
    payload TEXT,                 -- JSON 文本（tool 那条记 planner.attach 的参数与步数）
    stamp TEXT
);

CREATE INDEX turns_by_talk ON turns(talk, seq);
CREATE INDEX talks_by_task ON talks(task, stamp);

CREATE TABLE scripts (
    seq INTEGER PRIMARY KEY,      -- 0..6，固定七条发言的位置
    speaker TEXT,                 -- dispatch|measure|hardware|vision|safety|tool
    title TEXT,                   -- 气泡标题（默认取发言者姓名）
    role TEXT,                    -- 展示用岗位
    kind TEXT,                    -- talk|tool|verdict
    text TEXT,                    -- 自定义台词；支持 {device}/{level}/{value}/{first_role} 等占位符
    stamp TEXT,
    updated TEXT
);
-- 只存"改过的"台词（空表 = 全用 compose() 的默认文案）；不属于任何 event，也不写 history。

-- 连接级设置（server.py 的 db()）：timeout=12s、row_factory=Row、PRAGMA foreign_keys=ON、库级 journal_mode=WAL。
-- 事务：绝大多数写走 `with con:` 隐式事务；只有 6 个并发敏感的 POST 显式 BEGIN IMMEDIATE
--   （/api/review、/api/telemetry、/api/intake、/api/anomaly、/api/crew、/api/agent-assign，见 server.py:740）。

-- ─────────────────────────────────────────────────────────────────────────────
-- 独立报告库：工作台/data/anomaly_reports.sqlite3 （由工作台/archive.py 维护）
-- ─────────────────────────────────────────────────────────────────────────────
-- 为什么单独一个文件：要把“异常报告”拷到现场电脑或 U 盘上，用任意 SQLite 工具
-- 直接打开演示，不用连带整个主库；主库仍是唯一事实来源，这里是单向镜像。
-- 与主库的差异：
--   * journal_mode=DELETE（非 WAL）——避免 -wal/-shm 旁文件，保证单个 .sqlite3 可拷走
--   * 不建外键——故意保留“主库删了记录也不影响已归档报告”的独立性
--   * 主键同样是事件号，写入是幂等的（ON CONFLICT DO UPDATE，created 保留首次时间）
CREATE TABLE IF NOT EXISTS anomaly_reports(
  id TEXT PRIMARY KEY,          -- = events.id
  task TEXT, device TEXT, loc TEXT,
  title TEXT, code TEXT,
  metric TEXT, metric_label TEXT, value REAL, unit TEXT, threshold TEXT,
  level TEXT,                   -- 高/中/低
  summary TEXT,                 -- 摘要
  causes TEXT,                  -- JSON 数组（可能原因）
  steps TEXT,                   -- JSON 数组 [{n,action,role,due,accept}]，固定 5 步
  analysis TEXT,                -- 环境型绝产的分析表 JSON（6 行）；单指标异常为 NULL
  step_total INTEGER,
  engine TEXT,                  -- rules|model
  talk TEXT,                    -- 最近一次会诊的 talks.id，可为空
  verdict TEXT,                 -- 会诊结论原文
  status TEXT,                  -- 归档时的事件状态（不随主库后续复核变化）
  actor TEXT,                   -- 上报人/设备
  opened TEXT,                  -- 事件建档时间
  created TEXT, updated TEXT
);
CREATE INDEX IF NOT EXISTS reports_by_time ON anomaly_reports(created);
CREATE INDEX IF NOT EXISTS reports_by_task ON anomaly_reports(task, created);
-- 演示配置：「数据演示」里编辑的异常汇总设备表；空表 = 用 fleet.DEVICES 内置 12 台。不挂 event、不写 history
CREATE TABLE IF NOT EXISTS demo_devices(
  seq INTEGER PRIMARY KEY, device TEXT NOT NULL UNIQUE, kind TEXT NOT NULL, label TEXT NOT NULL,
  loc TEXT NOT NULL, area TEXT NOT NULL, temp REAL NOT NULL, hum REAL, drift INTEGER NOT NULL DEFAULT 1,  -- drift=0 读数固定为 temp
  offline INTEGER NOT NULL DEFAULT 0, stamp TEXT NOT NULL);
