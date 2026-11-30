"""异常报告独立库。

主库 `inspection.sqlite3` 仍是唯一事实来源；这里额外维护一个**自包含**的 SQLite
文件，专门存放异常报告，便于现场用任意 SQLite 工具直接打开、拷贝或演示。

设计取舍：
- 不 import server、也不读主库：调用方把字段传进来，单向镜像，不产生循环依赖。
- 幂等写入（主键 = 事件号）：同一条线索重复上报只更新内容，不会产生重复行，
  且 `created` 保留首次归档时间。
- 用 rollback journal 而不是 WAL：WAL 会留下 `-wal`/`-shm` 旁文件，单独拷走
  `.sqlite3` 可能丢掉最近提交；这里优先"一个文件可带走、能直接双击打开"。
- 不建外键：这不是主库的分片，而是给现场看的快照表；主库删了记录也不影响已归档
  的报告（演示时对方可能只拿到这一个文件）。
"""

import json
import sqlite3
from pathlib import Path

NAME = "anomaly_reports.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS anomaly_reports(
  id TEXT PRIMARY KEY,
  task TEXT, device TEXT, loc TEXT,
  title TEXT, code TEXT,
  metric TEXT, metric_label TEXT, value REAL, unit TEXT, threshold TEXT,
  level TEXT, summary TEXT, causes TEXT, steps TEXT, step_total INTEGER,
  engine TEXT, talk TEXT, verdict TEXT, analysis TEXT,
  status TEXT, actor TEXT, opened TEXT, created TEXT, updated TEXT
);
CREATE INDEX IF NOT EXISTS reports_by_time ON anomaly_reports(created);
CREATE INDEX IF NOT EXISTS reports_by_task ON anomaly_reports(task, created);
"""

FIELDS = ("id", "task", "device", "loc", "title", "code", "metric", "metric_label",
          "value", "unit", "threshold", "level", "summary", "causes", "steps",
          "step_total", "engine", "talk", "verdict", "status", "actor", "opened", "analysis")


def path(data_dir):
    return Path(data_dir) / NAME


def _connect(data_dir):
    con = sqlite3.connect(path(data_dir), timeout=10)
    con.row_factory = sqlite3.Row
    return con


def init(data_dir):
    """建表（幂等）。启动时调用一次，代价只有一次 OPEN + CREATE IF NOT EXISTS。"""
    con = _connect(data_dir)
    try:
        con.execute("PRAGMA journal_mode=DELETE")
        con.executescript(SCHEMA)
        cols = {r[1] for r in con.execute("PRAGMA table_info(anomaly_reports)")}
        if cols and "analysis" not in cols:
            con.execute("ALTER TABLE anomaly_reports ADD COLUMN analysis TEXT")
        con.commit()
    finally:
        con.close()
    return path(data_dir)


def from_plan(plan, task="", device="", loc="", actor="", status="", talk="", verdict=""):
    """把 planner/crew 返回的方案整理成报告行。缺字段一律降级为空，绝不抛异常。"""
    plan = plan or {}
    steps = plan.get("steps") or []
    return {
        "id": plan.get("event") or "",
        "task": task or plan.get("task") or "",
        "device": device or plan.get("device") or "",
        "loc": loc or plan.get("loc") or "",
        "title": plan.get("title") or "",
        "code": plan.get("code") or "",
        "metric": plan.get("metric") or "",
        "metric_label": plan.get("metric_label") or "",
        "value": plan.get("value"),
        "unit": plan.get("unit") or "",
        "threshold": plan.get("threshold") or "",
        "level": plan.get("level") or "",
        "summary": plan.get("summary") or "",
        "causes": list(plan.get("causes") or []),
        "steps": list(steps),
        "step_total": len(steps),
        "engine": plan.get("engine") or "",
        "talk": talk,
        "verdict": verdict,
        "status": status,
        "actor": actor,
        "opened": plan.get("stamp") or "",
        "analysis": list(plan.get("analysis") or []),
    }


def write(data_dir, row, now):
    """幂等写入：有则更新、无则插入。主键为空直接跳过（没有事件号就没有报告可挂）。"""
    if not row.get("id"):
        return None
    stamp = now()
    values = [row.get(k) for k in FIELDS]
    values[FIELDS.index("causes")] = json.dumps(row.get("causes") or [], ensure_ascii=False)
    values[FIELDS.index("steps")] = json.dumps(row.get("steps") or [], ensure_ascii=False)
    values[FIELDS.index("analysis")] = (json.dumps(row.get("analysis"), ensure_ascii=False)
                                       if row.get("analysis") else None)
    cols = FIELDS + ("created", "updated")
    updates = ",".join("%s=excluded.%s" % (k, k) for k in FIELDS if k != "id") + ",updated=excluded.updated"
    sql = "INSERT INTO anomaly_reports(%s) VALUES(%s) ON CONFLICT(id) DO UPDATE SET %s" % (
        ",".join(cols), ",".join("?" * len(cols)), updates)
    con = _connect(data_dir)
    try:
        with con:
            con.execute(sql, (*values, stamp, stamp))
    finally:
        con.close()
    return row.get("id")


def rows(data_dir, task="", level="", limit=50):
    sql = "SELECT * FROM anomaly_reports WHERE 1=1"
    args = []
    if task:
        sql += " AND task=?"
        args.append(task)
    if level:
        sql += " AND level=?"
        args.append(level)
    sql += " ORDER BY created DESC, id DESC LIMIT ?"
    args.append(int(limit))
    con = _connect(data_dir)
    try:
        out = []
        for r in con.execute(sql, args):
            item = dict(r)
            for key in ("causes", "steps", "analysis"):
                try:
                    item[key] = json.loads(item.get(key) or "[]")
                except (TypeError, ValueError):
                    item[key] = []
            out.append(item)
        return out
    finally:
        con.close()


def count(data_dir):
    con = _connect(data_dir)
    try:
        return con.execute("SELECT COUNT(*) FROM anomaly_reports").fetchone()[0]
    except sqlite3.DatabaseError:
        return 0
    finally:
        con.close()


def export(data_dir, task="", limit=2000):
    """给 GET /api/reports.csv 用的扁平行：一行一个处置步骤。"""
    head = ["事件号", "任务", "设备", "笼位", "异常标题", "类别代码", "指标", "实测值", "单位",
            "判定阈值", "级别", "步骤", "处置动作", "责任岗位", "时限", "验收标准", "会诊", "状态", "上报时间"]
    body = []
    for r in rows(data_dir, task, limit=limit):
        steps = r.get("steps") or []
        base = [r["id"], r["task"], r["device"], r["loc"], r["title"], r["code"],
                r["metric_label"] or r["metric"], r["value"], r["unit"], r["threshold"],
                r["level"]]
        tail = [r["talk"], r["status"], r["created"]]
        if not steps:
            body.append(base + ["", "", "", "", ""] + tail)
            continue
        for index, step in enumerate(steps, 1):
            body.append(base + [index, step.get("action", ""), step.get("role", ""),
                                step.get("due", ""), step.get("accept", "")] + tail)
    return head, body