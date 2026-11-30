"""Multi-agent review of one anomaly.

The panel and the order are fixed, and every claim comes from stored evidence:
a dispatcher convenes four specialists over one event, then a tool call reads
or creates the remediation plan. The dialogue is **simulated**: no model is
called, so the transcript is deterministic and always complete.
"""
import json

import planner

SCHEMA = """
CREATE TABLE IF NOT EXISTS talks(
  id TEXT PRIMARY KEY, task TEXT REFERENCES tasks(id), event TEXT REFERENCES events(id),
  level TEXT, code TEXT, metric TEXT, value REAL, unit TEXT, threshold TEXT,
  engine TEXT, model TEXT, verdict TEXT, stamp TEXT);
CREATE TABLE IF NOT EXISTS turns(
  id INTEGER PRIMARY KEY, talk TEXT REFERENCES talks(id), seq INTEGER,
  speaker TEXT, title TEXT, role TEXT, kind TEXT, text TEXT, payload TEXT, stamp TEXT);
CREATE INDEX IF NOT EXISTS turns_by_talk ON turns(talk, seq);
CREATE INDEX IF NOT EXISTS talks_by_task ON talks(task, stamp);
CREATE TABLE IF NOT EXISTS scripts(
  seq INTEGER PRIMARY KEY, speaker TEXT, title TEXT, role TEXT, kind TEXT,
  text TEXT, stamp TEXT, updated TEXT);
"""

# 会议成员：中间四位对应工作台的四个责任岗位，dispatch 主持，tool 只调用方案工具。
PANEL = [
    ("dispatch", "调度中枢", "统筹", "git-branch"),
    ("measure", "采集分析员", "嵌入式采集", "radio"),
    ("hardware", "硬件研判员", "硬件检测", "cpu"),
    ("vision", "视觉取证员", "视觉研判", "scan-eye"),
    ("safety", "安全复核员", "应用核查", "shield-check"),
    ("tool", "治理方案工具", "工具调用", "wrench"),
]
MEMBER = {m[0]: dict(speaker=m[0], name=m[1], role=m[2], icon=m[3]) for m in PANEL}
# 固定发言序列：seq 0..6，首尾都是调度中枢，最后一条是 verdict。
SEQUENCE = [("dispatch", "talk"), ("measure", "talk"), ("hardware", "talk"),
            ("vision", "talk"), ("safety", "talk"), ("tool", "tool"), ("dispatch", "verdict")]
# demo 话术里可用的占位符，编辑页会一并展示。
TOKENS = ("device", "loc", "level", "value", "unit", "threshold", "metric", "title",
          "event", "status", "steps", "first_action", "first_role", "first_due")
HOLD = {"高": "建议立即停机或返航，处置完成前不再执行载物任务。",
        "中": "建议降速并降低负载，限时处置，期间不安排连续任务。",
        "低": "可继续作业，纳入当日巡检复核。"}
HOLD_HEN = {"高": "建议立即启动应急通风与湿帘，人员进舍前先测氨气；环境恢复前不做转群、免疫等应激操作。",
            "中": "建议先恢复通风与光照，观察 6 小时再决定是否调整饲喂。",
            "低": "建议保持现有通风，按日常巡检节奏观察即可。"}


def _json(value, fallback):
    try:
        return json.loads(value or "")
    except (TypeError, ValueError):
        return fallback


def _ctx(facts, plan):
    event, steps = facts["event"], plan["steps"]
    return dict(device=event["actor"] or "未知设备", loc=event["loc"] or "未登记笼位",
                level=plan["level"], value=f'{float(plan["value"]):g}', unit=plan["unit"],
                threshold=plan["threshold"], metric=plan["metric"], title=plan["title"],
                event=event["id"], status=event["status"], steps=len(steps),
                first_action=steps[0]["action"], first_role=steps[0]["role"], first_due=steps[0]["due"])


def subst(text, ctx):
    """Replace {token} placeholders so an edited line still tracks the live event."""
    out = str(text or "")
    for key in TOKENS:
        out = out.replace("{" + key + "}", str(ctx.get(key, "")))
    return out


def saved(c):
    return {int(r["seq"]): dict(r) for r in c.execute("SELECT * FROM scripts")}


def catalog(c, task):
    """Editing rows: saved text wins, otherwise preview the latest talk of this task."""
    over = saved(c)
    last = {}
    talk = c.execute("SELECT id FROM talks WHERE task=? ORDER BY stamp DESC LIMIT 1", (task,)).fetchone()
    if talk:
        last = {int(r["seq"]): dict(r) for r in c.execute(
            "SELECT seq, title, text FROM turns WHERE talk=?", (talk["id"],))}
    rows = []
    for seq, (speaker, kind) in enumerate(SEQUENCE):
        member, prev = MEMBER[speaker], last.get(seq) or {}
        item = over.get(seq) or prev
        rows.append(dict(seq=seq, speaker=speaker, name=member["name"], role=member["role"],
                         icon=member["icon"], kind=kind,
                         title=item.get("title") or member["name"],
                         text=item.get("text") or "",
                         source="saved" if seq in over else ("talk" if seq in last else "empty")))
    return dict(task=task, tokens=list(TOKENS), saved=len(over), rows=rows)


def save(c, d, text, now):
    """Upsert the seven demo lines. They are configuration, not evidence: no history row."""
    task = text(d.get("task"), "task", 40, False) or "TRAIN"
    if d.get("reset"):
        c.execute("DELETE FROM scripts")
        return dict(reset=True, **catalog(c, task))
    items = d.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError("items 需要是非空数组")
    stamp = now()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("items 的每一项需要是对象")
        try:
            seq = int(item.get("seq"))
        except (TypeError, ValueError):
            raise ValueError("seq 需要是 0..6 的整数")
        if not 0 <= seq <= 6:
            raise ValueError("seq 需要是 0..6 的整数")
        body = text(item.get("text"), f"第 {seq} 条发言", 1200, True)
        speaker, kind = SEQUENCE[seq]
        title = text(item.get("title"), f"第 {seq} 条标题", 40, False) or MEMBER[speaker]["name"]
        c.execute("INSERT OR REPLACE INTO scripts VALUES(?,?,?,?,?,?,?,?)",
                  (seq, speaker, title, MEMBER[speaker]["role"], kind, body, stamp, stamp))
    return catalog(c, task)


def brief(c, eid):
    """Read everything the panel may see. One event, no writes."""
    row = c.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
    if row is None:
        raise LookupError("线索不存在")
    packets = [dict(r) for r in c.execute(
        "SELECT sample, device, received, raw FROM telemetry WHERE event=? ORDER BY received DESC", (eid,))]
    trail = [dict(r) for r in c.execute(
        "SELECT action, role, actor, note, payload FROM history WHERE event=? ORDER BY id", (eid,))]
    return dict(event=dict(row), plan=planner.load(c, eid), packets=packets, trail=trail)


def anomaly_of(facts):
    """Prefer the stored plan; otherwise test the newest packet against the rules."""
    plan = facts["plan"]
    if plan:
        hit = planner.by_code(plan["code"], plan["value"])
        if hit:
            return hit
    for packet in facts["packets"]:
        raw = _json(packet["raw"], {})
        body = raw.get("packet") if isinstance(raw.get("packet"), dict) else raw
        if not isinstance(body, dict):
            continue
        hit = planner.detect(str(body.get("metric", "")).strip().lower(), body.get("value"))
        if hit:
            return hit
    return None


def report_of(facts):
    """Environment reports carry a six-row analysis table, so there is no single metric to test."""
    plan = facts["plan"]
    rows = (plan or {}).get("analysis") or []
    if not rows:
        return None
    over = [r for r in rows if str(r.get("status") or "正常") != "正常"]
    return dict(kind="report", code=plan["code"], title=plan["title"], level=plan["level"],
                metric=plan["metric"], metric_label=plan["metric_label"], value=plan["value"],
                unit=plan["unit"], threshold=plan["threshold"], rows=rows, hits=len(over),
                causes=list(getattr(planner, "HEN_CAUSES", [])), verdict=plan.get("verdict") or "")


def _apply_over(turns, facts, plan, over):
    """Demo scripts may override individual turns; placeholders stay live."""
    if over:
        ctx = _ctx(facts, plan)
        for seq, turn in enumerate(turns):
            if seq in over:
                turn["text"] = subst(over[seq]["text"], ctx)
    return turns


def _boxes(trail):
    for item in reversed(trail):
        if item["action"] == "本地模型推理":
            return len(_json(item["payload"], {}).get("boxes") or [])
    return None


def compose(facts, anomaly, plan, over=None):
    """Build the deterministic transcript. Every sentence cites stored data."""
    if anomaly.get("kind") == "report":
        return compose_report(facts, anomaly, plan, over)
    event = facts["event"]
    device = event["actor"] or "未知设备"
    loc = event["loc"] or "未登记笼位"
    packets, trail = facts["packets"], facts["trail"]
    steps = plan["steps"]
    turns = [dict(speaker="dispatch", kind="talk",
                  text=(f'各位，{device} 在 {loc} 报了一条「{plan["title"]}」：{plan["metric_label"]} '
                        f'{float(plan["value"]):g} {plan["unit"]}，规则阈值 {plan["threshold"]}，'
                        f'按规则库属于 {plan["level"]} 级异常。采集先报读数，硬件核原因和停机边界，'
                        f'视觉看影像证据，安全最后复核级别与岗位，方案由工具统一出表。'),
                  payload=dict(metric=plan["metric"], value=plan["value"], unit=plan["unit"],
                               threshold=plan["threshold"], level=plan["level"], packets=len(packets)))]
    if packets:
        text = (f'硬件、安全，我先把读数交代清楚：共 {len(packets)} 条采集报文，'
                f'最新采样 {packets[0]["sample"]}（入库 {packets[0]["received"]}）。')
        text += ("多次采样能看趋势，建议按 5 分钟粒度继续观察。"
                 if len(packets) > 1 else "只有 1 条采样，没有连续读数，趋势还判不了。")
        if not any(t["action"] == "采集创建核查任务" for t in trail):
            text += "另外这条线索没走采集建档链路，原始读数和设备时间要现场再核一次。"
    else:
        text = ("我先说结论：这条线索没有采集报文，只有人工描述或影像证据，缺原始读数。"
                "建议补一次板卡上报再定级；硬件你先按现有读数给个边界。")
    turns.append(dict(speaker="measure", kind="talk", text=text,
                      payload=dict(packets=len(packets), samples=[p["sample"] for p in packets[:5]])))
    causes = "；".join(anomaly["causes"][:2])
    turns.append(dict(speaker="hardware", kind="talk",
                      text=(f'收到。我对着规则库核了一遍：{plan["metric_label"]} 要越过 {plan["threshold"]} 才计入 '
                            f'{plan["level"]} 级异常，这次实测 {float(plan["value"]):g} {plan["unit"]}，确实越线。'
                            f'可能原因：{causes}。{HOLD[plan["level"]]}'),
                      payload=dict(threshold=plan["threshold"], level=plan["level"], causes=anomaly["causes"][:2])))
    boxes = _boxes(trail)
    if event["asset"]:
        text = f'我补一条影像侧的情况：线索关联了素材 {event["asset"]}'
        text += (f'，本地模型检出 {boxes} 个候选框，这是待复核线索，不是确诊结论。' if boxes is not None
                 else '，但还没跑过本地模型推理，建议先做一次 ONNX 检测，把候选框当参考。')
    else:
        text = ("影像这边我暂时没有可用证据，只能依据读数判定。建议机器人到场补拍，或让现场人员拍一张，"
                "再回来做一次候选框。")
    turns.append(dict(speaker="vision", kind="talk", text=text,
                      payload=dict(asset=event["asset"], boxes=boxes)))
    turns.append(dict(speaker="safety", kind="talk",
                      text=(f'我提醒一句：级别复核为{plan["level"]}级，与规则库一致，不降级。{HOLD[plan["level"]]}'
                            f'方案共 {len(steps)} 步，第 1 步落在{steps[0]["role"]}头上，时限{steps[0]["due"]}；'
                            f'最后一步归档回本线索，闭环前线索保持「{event["status"]}」，不要提前关。'),
                      payload=dict(level=plan["level"], steps=len(steps), first=steps[0]["role"])))
    turns.append(dict(speaker="tool", kind="tool",
                      text=(f'{"方案已存在，读取并校验步骤完整性" if facts["plan"] else "按上面四条判断生成治理方案"}：'
                            f'planner.attach(event="{event["id"]}", code="{plan["code"]}") → '
                            f'{len(steps)} 步 · 引擎 {plan["engine"]}'),
                      payload=dict(tool="planner.attach", args=dict(event=event["id"], code=plan["code"]),
                                   steps=len(steps), engine=plan["engine"], model=plan["model"],
                                   reused=bool(facts["plan"]))))
    turns.append(dict(speaker="dispatch", kind="verdict",
                      text=(f'好，四位意见一致：{plan["level"]} 级异常，现象、级别、岗位都没有分歧。'
                            f'方案已挂在 {event["id"]} 下，现在执行第 1 步「{steps[0]["action"]}」，'
                            f'由{steps[0]["role"]}负责，{steps[0]["due"]}；其余步骤按责任岗位依次推进。'),
                      payload=dict(plan=plan["code"], steps=len(steps))))
    return _apply_over(turns, facts, plan, over)


def compose_report(facts, anomaly, plan, over=None):
    """Transcript for a composite environment report: the table itself is the evidence."""
    event, steps = facts["event"], plan["steps"]
    device = event["actor"] or "未知设备"
    loc = event["loc"] or "未登记笼位"
    rows = anomaly["rows"]
    over_rows = [r for r in rows if str(r.get("status") or "正常") != "正常"]
    reading = "；".join(f'{r["label"]} {float(r["value"]):g} {r["unit"]}（{r["status"]}）' for r in rows)
    worst = over_rows[0] if over_rows else rows[0]
    turns = [dict(speaker="dispatch", kind="talk",
                  text=(f'各位，{device} 在 {loc} 交上来一份「{plan["title"]}」环境报告：{len(rows)} 项环境指标里 '
                        f'{len(over_rows)} 项越限，日产蛋率 {float(plan["value"]):g} {plan["unit"]}，'
                        f'按报告判定属于{plan["level"]}级异常。采集先逐项报读数，硬件核机理和处置边界，'
                        f'视觉看影像证据，安全复核级别与岗位，方案由工具读取并校验。'),
                  payload=dict(code=plan["code"], rows=len(rows), hits=len(over_rows),
                               level=plan["level"], value=plan["value"], unit=plan["unit"]))]
    turns.append(dict(speaker="measure", kind="talk",
                      text=(f'好，我把报告里的读数逐条念一遍：{reading}。'
                            f'六项取自同一份快照，时间一致，不存在某一项没上报的问题；'
                            f'这不是单点抖动，更像同一时段里通风、清粪、光照一起失控。'),
                      payload=dict(rows=rows)))
    causes = "；".join(anomaly["causes"][:2]) or "环境多因子叠加"
    turns.append(dict(speaker="hardware", kind="talk",
                      text=(f'收到。我按机理核了一遍：{len(over_rows)} 项越限里最要紧的是{worst["label"]}'
                            f'（{worst["status"]}）。{causes}。{HOLD_HEN[plan["level"]]}'
                            f'处置顺序要先物理降温降氨，再谈光照饮水，否则补光加水都白费。'),
                      payload=dict(hits=len(over_rows), worst=worst["label"], causes=anomaly["causes"][:2])))
    boxes = _boxes(facts["trail"])
    if event["asset"]:
        text = f'影像我补一句：这份报告关联了素材 {event["asset"]}'
        text += (f'，本地模型检出 {boxes} 个候选框，只是待复核线索。' if boxes is not None
                 else '，但还没跑过 ONNX 检测，可以先补一次把候选框留档。')
    else:
        text = ("影像这边这份报告没有附图，我不会拿读数去推画面。建议补拍一张鸡舍全景和一张饮水线，"
                "归档后再做一次候选框，让报告有图可查。")
    turns.append(dict(speaker="vision", kind="talk", text=text,
                      payload=dict(asset=event["asset"], boxes=boxes)))
    turns.append(dict(speaker="safety", kind="talk",
                      text=(f'我复核级别：{plan["level"]}级，与报告一致，不降级。{HOLD_HEN[plan["level"]]}'
                            f'方案共 {len(steps)} 步，第 1 步「{steps[0]["action"]}」落在{steps[0]["role"]}头上，'
                            f'时限 {steps[0]["due"]}；闭环前线索保持「{event["status"]}」，不要提前关。'),
                      payload=dict(level=plan["level"], steps=len(steps), first=steps[0]["role"])))
    turns.append(dict(speaker="tool", kind="tool",
                      text=(f'报告已在库里，我读取并校验分析表与步骤完整性：'
                            f'planner.attach_hen(event="{event["id"]}", code="{plan["code"]}") → '
                            f'{len(rows)} 行分析表 · {len(steps)} 步 · 引擎 {plan["engine"]}'),
                      payload=dict(tool="planner.attach_hen", args=dict(event=event["id"], code=plan["code"]),
                                   rows=len(rows), steps=len(steps), engine=plan["engine"],
                                   model=plan["model"], reused=True)))
    turns.append(dict(speaker="dispatch", kind="verdict",
                      text=(f'好，四位意见一致：这是一起环境型绝产，{len(over_rows)} 项环境指标同时越限，'
                            f'级别为{plan["level"]}，不降级。分析表 {len(rows)} 行、方案 {len(steps)} 步都归档在 '
                            f'{event["id"]} 下，现在执行第 1 步「{steps[0]["action"]}」，由{steps[0]["role"]}负责，'
                            f'{steps[0]["due"]}；其余步骤按责任岗位依次推进，第 5 步复测满 7 日再关线索。'),
                      payload=dict(plan=plan["code"], rows=len(rows), steps=len(steps))))
    return _apply_over(turns, facts, plan, over)


def run(c, d, ident, now, text, add_log):
    """Convene the panel for one event and persist the whole transcript."""
    task, eid = text(d.get("task"), "任务", 40), text(d.get("event"), "线索", 40)
    actor = text(d.get("actor", ""), "操作人", 80, False) or "值班员"
    if c.execute("SELECT 1 FROM tasks WHERE id=?", (task,)).fetchone() is None:
        raise LookupError("任务不存在")
    facts = brief(c, eid)
    if facts["event"]["task"] != task:
        raise LookupError("线索不属于当前任务")
    anomaly = report_of(facts) or anomaly_of(facts)
    if anomaly is None:
        raise ValueError("该线索还没有异常报告或越阈指标，请先在「异常处置」生成告警或环境报告")
    device = facts["event"]["actor"] or "未知设备"
    plan = facts["plan"] or planner.attach(c, eid, anomaly, device, actor, add_log, now)
    turns, engine, model = compose(facts, anomaly, plan, saved(c)), "rules", ""
    stamp, tid = now(), ident("TL")
    plan = dict(plan, event=eid, stamp=plan.get("stamp") or stamp)
    verdict = next(t["text"] for t in turns if t["kind"] == "verdict")
    talk = dict(id=tid, task=task, event=eid, level=plan["level"], code=plan["code"],
                metric=plan["metric"], value=plan["value"], unit=plan["unit"],
                threshold=plan["threshold"], engine=engine, model=model, verdict=verdict,
                stamp=stamp, event_title=facts["event"]["title"])
    c.execute("INSERT INTO talks VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
              tuple(talk[k] for k in ("id", "task", "event", "level", "code", "metric", "value",
                                      "unit", "threshold", "engine", "model", "verdict", "stamp")))
    for i, turn in enumerate(turns):
        turn.update(seq=i, stamp=stamp, **MEMBER[turn["speaker"]])
        c.execute("INSERT INTO turns(talk,seq,speaker,title,role,kind,text,payload,stamp) VALUES(?,?,?,?,?,?,?,?,?)",
                  (tid, i, turn["speaker"], turn["name"], turn["role"], turn["kind"], turn["text"],
                   json.dumps(turn["payload"], ensure_ascii=False), stamp))
    label = f'本机模型 {model}' if engine == "model" else "本地规则库"
    add_log(c, eid, "应用核查", actor, "多智能体会诊",
            f'{len(turns)} 条发言 · {plan["level"]}级异常 · {label}',
            {"talk": tid, "engine": engine, "speakers": [t["speaker"] for t in turns]})
    return {"talk": talk, "turns": turns, "plan": plan}


def _turn(row):
    data = dict(row)
    data["payload"] = _json(data.get("payload"), {})
    data.update(MEMBER.get(data.get("speaker"), {}))
    return data


def load(c, tid):
    row = c.execute("SELECT t.*, e.title AS event_title FROM talks t JOIN events e ON e.id=t.event"
                    " WHERE t.id=?", (tid,)).fetchone()
    if row is None:
        raise LookupError("会诊记录不存在")
    return {"talk": dict(row),
            "turns": [_turn(r) for r in c.execute("SELECT * FROM turns WHERE talk=? ORDER BY seq", (tid,))],
            "plan": planner.load(c, row["event"])}


def latest(c, task, eid):
    row = c.execute("SELECT id FROM talks WHERE task=? AND event=? ORDER BY stamp DESC LIMIT 1",
                    (task, eid)).fetchone()
    return load(c, row["id"]) if row else {"talk": None, "turns": [], "plan": planner.load(c, eid)}


def recent(c, task, limit=8):
    return [dict(r) for r in c.execute(
        "SELECT t.id, t.event, t.level, t.engine, t.verdict, t.stamp, e.title AS event_title"
        " FROM talks t JOIN events e ON e.id=t.event WHERE t.task=? ORDER BY t.stamp DESC LIMIT ?",
        (task, limit))]