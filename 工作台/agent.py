"""Task-scoped inspection tools. The model can select a read query, never SQL or devices."""
import datetime
import json
import os
import threading
import time
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler


class LocalOnly(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


http = build_opener(ProxyHandler({}), LocalOnly())
model_lock = threading.Lock()
cache = (0, "")
TOOLS = {"search": "事件查询", "report": "巡检日报", "checks": "核查清单"}
STATES = ["待复核", "需补证", "已处理", "误报"]
SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_runs(id TEXT PRIMARY KEY,task TEXT REFERENCES tasks(id),stamp TEXT,result TEXT);
CREATE INDEX IF NOT EXISTS runs_by_task ON agent_runs(task,stamp);
CREATE TABLE IF NOT EXISTS agent_checks(event TEXT PRIMARY KEY REFERENCES events(id),run TEXT REFERENCES agent_runs(id),actor TEXT,stamp TEXT);
"""


def model_name():
    global cache
    configured = os.getenv("LINGMU_OLLAMA_MODEL", "").strip()
    if configured:
        return "" if configured.lower() == "off" else configured
    if time.monotonic() > cache[0]:
        try:
            with http.open("http://127.0.0.1:11434/api/tags", timeout=0.6) as resp:
                names = {m["name"] for m in json.load(resp)["models"]}
            name = next((x for x in ("qwen2.5:1.5b", "qwen3:1.7b", "qwen3.5:0.8b") if x in names), "")
        except (OSError, ValueError, KeyError, TypeError):
            name = ""
        cache = time.monotonic() + 15, name
    return cache[1]


def plan(question, model):
    instruction = (
        '你是中文巡检只读查询路由。仅输出 JSON：{"tool":"search|report|checks|unsupported",'
        '"keyword":"","status":"","today":false}。日报和汇总用report，待办清单用checks，查找记录用search。'
        'keyword是用户明确给出的事件号、笼位或线索词，没有则为空。status限待复核、需补证、已处理、误报或空。'
        'today仅在明确今天或当日时为true。运动、诊断、写入、无关或无法表达的请求用unsupported。'
    )
    body = {"model": model, "stream": False, "format": "json", "options": {"temperature": 0, "num_predict": 140},
            "messages": [{"role": "system", "content": instruction}, {"role": "user", "content": question}]}
    req = Request("http://127.0.0.1:11434/api/chat", data=json.dumps(body).encode(),
                  headers={"Content-Type": "application/json"})
    if not model_lock.acquire(False):
        raise ValueError("模型正在处理另一条查询，请稍后重试")
    try:
        with http.open(req, timeout=65) as resp:
            result = json.loads(json.loads(resp.read(65536))["message"]["content"])
        if not isinstance(result, dict) or result.get("tool") not in TOOLS:
            raise ValueError("当前问题不属于可执行的巡检查询")
        kw, st, today = result.get("keyword", ""), result.get("status", ""), result.get("today", False)
        if not isinstance(kw, str) or len(kw) > 100 or (kw and kw.lower() not in question.lower()) or st not in [""] + STATES or type(today) != bool:
            raise ValueError("无法可靠提取查询条件，请使用筛选查询")
        if st and st not in question and result["tool"] == "checks":
            st = ""
        return result["tool"], kw, st, today
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("本机模型未返回有效查询。可改用下方数据库工具，未生成模型结果。") from exc
    finally:
        model_lock.release()


def recent(c, task):
    return [json.loads(row[0]) for row in c.execute(
        "SELECT result FROM agent_runs WHERE task=? ORDER BY rowid DESC LIMIT 12", (task,))]


def run(c, d, ident, now, text):
    task = text(d.get("task"), "任务")
    t = c.execute("SELECT title,scope FROM tasks WHERE id=?", (task,)).fetchone()
    if not t:
        raise LookupError("任务不存在")
    mode = d.get("mode")
    question, model = "", ""
    if mode == "ask":
        question = text(d.get("question"), "问题", 500)
        model = model_name()
        if not model:
            raise ValueError("未接入语言模型，请使用数据库工具")
        tool, kw, status, today = plan(question, model)
    elif mode in TOOLS:
        tool, kw = mode, text(d.get("keyword", ""), "关键词", 100, False)
        status, today = d.get("status", ""), d.get("today", False)
        if status not in [""] + STATES or type(today) != bool:
            raise ValueError("筛选条件无效")
    else:
        raise ValueError("未知工具")
    clauses, args = ["e.task=?"], [task]
    if kw:
        clauses.append("instr(lower(e.id||' '||e.title||' '||e.loc||' '||e.owner||' '||e.actor),lower(?))>0")
        args.append(kw)
    if status:
        clauses.append("e.status=?")
        args.append(status)
    if today:
        clauses.append("date(e.stamp,'localtime')=?")
        args.append(datetime.date.today().isoformat())
    if tool == "checks":
        clauses.append("e.status IN ('待复核','需补证')")
    where = " WHERE " + " AND ".join(clauses)
    stats = {row[0]: row[1] for row in c.execute("SELECT e.status,count(*) FROM events e"+where+" GROUP BY e.status", args)}
    records = [dict(r) for r in c.execute(
        "SELECT e.id,e.title,e.loc,e.status,e.asset,e.owner,e.stamp,"
        "(SELECT count(*) FROM telemetry t WHERE t.event=e.id) AS samples FROM events e"
        + where + " ORDER BY e.stamp DESC,e.id LIMIT 50", args)]
    total = sum(stats.values())
    body = "、".join(f"{s} {stats[s]} 条" for s in STATES if s in stats)
    answer = (f"{t[0]}：共 {total} 条匹配记录，{body}。" if total else "该任务在当前条件下没有匹配记录。")
    if tool == "checks" and total:
        answer += " 请逐条核对原始素材与采集报文，确认后可交给负责人。"
    run_id = ident("AG")
    result = dict(id=run_id, task=task, stamp=now(), tool=tool, title=TOOLS[tool], question=question,
                  model=model, filters=dict(keyword=kw, status=status, today=today), total=total, stats=stats,
                  answer=answer, records=records, scope=t[1])
    c.execute("INSERT INTO agent_runs VALUES(?,?,?,?)", (run_id, task, result["stamp"], json.dumps(result, ensure_ascii=False)))
    return result


def assign(c, d, now, text, log):
    actor = text(d.get("actor"), "负责人", 80)
    row = c.execute("SELECT result FROM agent_runs WHERE task=? AND id=?", (d.get("task"), d.get("run"))).fetchone()
    if not row:
        raise LookupError("来源查询不存在")
    result, event = json.loads(row[0]), d.get("event")
    if result["tool"] != "checks" or event not in [e["id"] for e in result["records"]]:
        raise ValueError("事件不在本次待核查清单内")
    cur = c.execute("SELECT status FROM events WHERE id=? AND task=?", (event, result["task"])).fetchone()
    if not cur or cur[0] not in STATES[:2]:
        raise ValueError("该事件已不需要派发")
    if c.execute("SELECT 1 FROM agent_checks WHERE event=?", (event,)).fetchone():
        raise ValueError("该事件已有核查任务，不重复派发")
    stamp = now()
    c.execute("INSERT INTO agent_checks VALUES(?,?,?,?)", (event, result["id"], actor, stamp))
    c.execute("UPDATE events SET owner=?,updated=? WHERE id=?", (actor, stamp, event))
    log(c,event,"应用核查",actor,"人工确认核查任务","来源："+result["id"],{"run":result["id"]})
    return {"id": event}
