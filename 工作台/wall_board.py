"""指挥大屏作战板数据：按 PMWP 版式的数据形状，从巡检库现场派生岗位、泳道与工作节点。"""
import json
import time
from datetime import datetime

STATES = ("待复核", "需补证", "已处理", "误报")
COLORS = ("#0070F0", "#008575", "#D14600", "#A23CF0")
ROLES = (
    {"id": "r1", "no": 1, "icon": "cpu", "title": "硬件检测", "short": "1号 硬件/接口",
     "intro": "核对板卡供电、接线与接口定义，确认传感器型号、单位和采集时刻，把硬件侧问题与软件问题分开。",
     "deliverables": ["接口与接线定义表", "板卡报文样例与单位说明", "端口连通与硬件排查记录"]},
    {"id": "r2", "no": 2, "icon": "database", "title": "嵌入式采集", "short": "2号 采集/上报",
     "intro": "打通工控机接入、HTTP-FLV 相机转发与 MQTT/HTTP 报文上报，保证每条采样可查重、可回溯。",
     "deliverables": ["采集通道与去重规则", "原始报文与抓帧素材", "双路相机地址与连接配置"]},
    {"id": "r3", "no": 3, "icon": "share-2", "title": "视觉研判", "short": "3号 视觉/模型",
     "intro": "用随包 ONNX 权重对事件静态主图推理，输出候选框、类别与置信度，只作为待人工复核的线索。",
     "deliverables": ["检测权重与 SHA-256", "候选框与耗时流水", "误报与漏检复核清单"]},
    {"id": "r4", "no": 4, "icon": "cloud", "title": "应用核查", "short": "4号 应用/核查",
     "intro": "把影像、报文、模型线索和岗位交接汇到同一事件号，登记复核结论并导出可追溯报告。",
     "deliverables": ["事件台账与岗位流水", "核查清单与派发记录", "CSV/JSON 巡检报告"]},
)
STAGES = (
    {"id": "s1", "order": 1, "name": "设备接入", "icon": "radio", "fixed": True},
    {"id": "s2", "order": 2, "name": "事件建档", "icon": "clipboard", "fixed": False},
    {"id": "s3", "order": 3, "name": "影像取证", "icon": "camera", "fixed": False},
    {"id": "s4", "order": 4, "name": "模型研判", "icon": "share-2", "fixed": False},
    {"id": "s5", "order": 5, "name": "岗位复核", "icon": "list-checks", "fixed": False},
    {"id": "s6", "order": 6, "name": "报告交付", "icon": "flag", "fixed": True},
)
NODE_LIMIT = 24
_MODEL_CACHE = {}


def rows(c, sql, *args):
    return [dict(r) for r in c.execute(sql, args)]


def one(c, sql, *args):
    r = c.execute(sql, args).fetchone()
    return dict(r) if r else {}


def stamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def model_sha(path):
    import hashlib
    key = str(path)
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return ""
    if _MODEL_CACHE.get("key") != (key, mtime):
        h = hashlib.sha256()
        with path.open("rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        _MODEL_CACHE.clear()
        _MODEL_CACHE["key"] = (key, mtime)
        _MODEL_CACHE["sha"] = h.hexdigest()
    return _MODEL_CACHE["sha"]


def sha_text(infer, ctx):
    sha = (infer.get("sha256") or (model_sha(ctx["model_path"]) if ctx["model_path"] else ""))[:16]
    return f"权重 SHA-256 {sha}… 写入推理流水" if sha else "未配置可信权重，推理入口不可用"


def event_facts(c, task):
    return rows(c, """SELECT e.id,e.title,e.loc,e.status,e.asset,e.actor,e.updated,
        (SELECT a.mime FROM assets a WHERE a.id=e.asset) AS mime,
        (SELECT COUNT(*) FROM telemetry t WHERE t.event=e.id) AS packets,
        (SELECT COUNT(*) FROM history h WHERE h.event=e.id AND h.action='本地模型推理') AS infer,
        (SELECT COUNT(*) FROM history h WHERE h.event=e.id AND h.action LIKE '人工复核%') AS reviewed
        FROM events e WHERE e.task=? ORDER BY e.stamp DESC,e.id LIMIT ?""", task, NODE_LIMIT)


def build_nodes(facts, ctx):
    nodes, chains = [], []
    for e in facts:
        image = (e["mime"] or "").startswith("image/")
        video = (e["mime"] or "").startswith("video/")
        closed = e["status"] in (STATES[2], STATES[3])
        chain = []

        def add(stage, role, title, detail, done, kind="event"):
            node = {"id": f"{stage}-{e['id']}", "roleId": role, "stageId": stage, "title": title,
                    "detail": detail, "status": "done" if done else "todo", "kind": kind, "event": e["id"]}
            nodes.append(node)
            chain.append(node)
            return node

        source = "板卡报文" if e["packets"] and not e["asset"] else ("影像证据" if e["asset"] else "现场描述")
        add("s2", "r2", f"建档 · {e['loc'] or '未登记笼位'}",
            f"{e['id']}｜{e['title']}｜来源 {source}｜报文 {e['packets']} 条", True)
        if e["asset"]:
            add("s3", "r2", f"取证 · {'照片' if image else '视频' if video else '素材'}",
                f"主图 {e['asset']} 已入台账，SHA-256 与入库时间可追溯", True)
        if image:
            add("s4", "r3", "研判 · 候选框" if e["infer"] else "待研判 · 静态主图",
                f"已推理 {e['infer']} 次，结果按待人工复核线索登记" if e["infer"] else "等待视觉岗位执行推理",
                bool(e["infer"]))
        add("s5", "r4", f"复核 · {e['status']}",
            f"复核流水 {e['reviewed']} 条｜岗位 {e['actor'] or '未登记'}", closed)
        if closed:
            add("s6", "r4", "交付 · 结论归档" if e["status"] == STATES[2] else "交付 · 判为误报",
                f"事件 {e['id']} 已计入报告统计，更新时间 {e['updated'][:19] if e['updated'] else '未记录'}", True)
        chains.append([n["id"] for n in chain])
    return nodes, chains


def infra_nodes(c, task, ctx):
    profile, streams, mqtt = ctx["profile"], ctx["streams"], ctx["mqtt"]
    nodes = []
    names = {"ssh": "SSH", "camera": "相机管理", "lift": "升降"}
    probe = ctx.get("probe") or {}
    checked = "、".join(f"{names.get(k, k)}{'可达' if v else '不可达'}" for k, v in probe.items() if k != "stamp")
    ports = f"SSH {profile['ssh']} · 升降 {profile['lift']} · 相机管理 {profile['camera']}"
    nodes.append({"id": "infra-device", "roleId": "r1", "stageId": "s1", "kind": "infra", "event": "",
                  "title": f"工控机 {profile['host']}",
                  "detail": f"{ports}｜{'最近检测 ' + checked if checked else '本机未记录端口检测，实机动作需现场确认'}",
                  "status": "done" if ctx["probed"] else "todo"})
    flv = [streams.get(k, "") for k in ("left", "right")]
    nodes.append({"id": "infra-camera", "roleId": "r2", "stageId": "s1", "kind": "infra", "event": "",
                  "title": "双路相机链路", "detail": f"HTTP-FLV 已配置 {sum(bool(u) for u in flv)} 路｜清单另有 {ctx['camera_total']} 条地址",
                  "status": "done" if any(flv) else "todo"})
    nodes.append({"id": "infra-mqtt", "roleId": "r2", "stageId": "s2", "kind": "infra", "event": "",
                  "title": "MQTT 采集通道",
                  "detail": (f"{'已连接' if mqtt.get('connected') else '未连接'} {mqtt.get('host','')}:{mqtt.get('port','')}｜接收 {mqtt.get('received',0)} · 拒绝 {mqtt.get('rejected',0)}"
                             if mqtt.get("enabled") else "未启用订阅"),
                  "status": "done" if mqtt.get("connected") else "todo"})
    nodes.append({"id": "infra-model", "roleId": "r3", "stageId": "s4", "kind": "infra", "event": "",
                  "title": f"检测权重 {ctx['model_name'] or '未配置'}",
                  "detail": (f"SHA-256 {model_sha(ctx['model_path'])[:12]}… · 引擎 {ctx['engine']}" if ctx["model_path"] else "未指向可信 .onnx，推理入口不可用"),
                  "status": "done" if ctx["model_path"] else "todo"})
    return nodes


def build_assignments(nodes, facts, ctx):
    todo = [n for n in nodes if n["status"] == "todo"]
    groups = {}
    for n in todo:
        groups.setdefault(n["roleId"], []).append(n)
    hand = {"r1": ("WP-HARD", "硬件与接口排查", "端口可达性与现场验收记录", "r2"),
            "r2": ("WP-CAP", "采集与取证补全", "原始报文、素材与抓帧记录", "r3"),
            "r3": ("WP-VIS", "视觉线索研判", "候选框流水与权重摘要", "r4"),
            "r4": ("WP-APP", "岗位复核与交付", "复核结论与导出报告", "")}
    out = []
    for role in ("r1", "r2", "r3", "r4"):
        items = groups.get(role, [])[:3]
        code, title, outputs, deliver_to = hand[role]
        events = [n["event"] for n in items if n["event"]]
        out.append({"id": code, "code": code, "roleId": role, "title": title,
                    "scope": (f"{len(items)} 项待推进：" + "、".join(f"{n['event'] or n['title']}" for n in items)) if items else f"{title}：本任务无待办，保持巡检节奏即可",
                    "acceptance": ctx["acceptance"].get(role, "由岗位人员在现场核对后登记"),
                    "outputs": outputs, "deliverTo": deliver_to})
    if facts:
        out.append({"id": "WP-QA", "code": "WP-QA", "roleId": "r4", "title": "报告导出核对",
                    "scope": f"当前任务 {len(facts)} 条事件（最多展示 {NODE_LIMIT} 条），导出前核对状态与笼位",
                    "acceptance": "CSV/JSON 能读回同一事件号与证据索引", "outputs": "巡检报告", "deliverTo": ""})
    return out


def build_chapters(c, task, t, nodes, facts, ctx):
    counts = {k: sum(1 for e in facts if e["status"] == k) for k in STATES}
    packets = one(c, "SELECT COUNT(*) AS n FROM telemetry t JOIN events e ON e.id=t.event WHERE e.task=?", task)["n"]
    devices = rows(c, "SELECT device, COUNT(*) AS n FROM telemetry GROUP BY device")
    last_infer = rows(c, """SELECT h.payload FROM history h JOIN events e ON e.id=h.event
        WHERE e.task=? AND h.action='本地模型推理' ORDER BY h.id DESC LIMIT 1""", task)
    infer = json.loads(last_infer[0]["payload"]) if last_infer and last_infer[0]["payload"] else {}
    assets = rows(c, "SELECT mime, COUNT(*) AS n FROM assets WHERE task=? GROUP BY mime", task)
    media = "、".join(f"{(a['mime'] or '').split('/')[0]} {a['n']} 份" for a in assets) or "无"
    work = [n for n in nodes if n["kind"] == "event"]
    chains = [
        {"code": "WP-HARD", "label": f"报文 {packets} 条"},
        {"code": "WP-CAP", "label": f"素材 {one(c, 'SELECT COUNT(*) AS n FROM assets WHERE task=?', task)['n']} 份"},
        {"code": "WP-VIS", "label": f"研判 {sum(1 for n in work if n['stageId'] == 's4' and n['status'] == 'done')} 次"},
        {"code": "WP-APP", "label": f"复核 {sum(1 for n in work if n['stageId'] == 's5' and n['status'] == 'done')} 件"},
        {"code": "REPORT", "label": f"交付 {counts[STATES[2]] + counts[STATES[3]]} 件"},
    ]
    chapters = [
        {"no": "00", "owner": "四岗联合", "tag": "系统总览", "title": "同一条数据的责任链",
         "items": [{"label": "当前任务", "content": f"{t['title']}（{t['id']}）｜数据域 {'现场记录' if t['scope'] == 'field' else '历史回放'}"},
                   {"label": "输入", "content": "板卡报文、机器人双路画面抓帧、本机拍照与上传影像"},
                   {"label": "输出", "content": f"事件 {len(facts)} 条 · 待复核 {counts[STATES[0]]} · 需补证 {counts[STATES[1]]}"},
                   {"label": "可见证据", "content": "原始文件 SHA-256、采集与入库时间、岗位流水、模型权重摘要"}]},
        {"no": "01", "owner": "1号 · 硬件检测", "tag": "板卡与接口", "title": "传感器接口与报文口径",
         "items": [{"label": "输入", "content": "传感器型号、接口定义、单位与时区约定"},
                   {"label": "现场动作", "content": "核对供电与接线，确认报文能读出有限数值与采样编号"},
                   {"label": "输出", "content": "、".join(f"{d['device']} {d['n']} 条" for d in devices) or "本任务尚无板卡报文入库"},
                   {"label": "可见证据", "content": "事件详情“板卡采集”保留原始报文文本，可逐条回放"},
                   {"label": "边界", "content": "随包未含串口驱动，实测硬件、单位与时钟需现场提供样本"}]},
        {"no": "02", "owner": "2号 · 嵌入式采集", "tag": "通道与取证", "title": "采集上报与影像取证",
         "items": [{"label": "输入", "content": f"HTTP-FLV 已配置 {sum(bool(ctx['streams'].get(k)) for k in ('left','right'))} 路；MQTT {'已连接' if ctx['mqtt'].get('connected') else '未连接'}"},
                   {"label": "现场动作", "content": "报文按 (device, sample) 去重建档；实时预览可抓帧入库并记录路别"},
                   {"label": "输出", "content": f"素材统计：{media}"},
                   {"label": "可见证据", "content": f"摄像头清单 {ctx['camera_total']} 条地址，实机验证日期 {ctx['camera_verified']}"},
                   {"label": "边界", "content": "浏览器抓帧属工作站证据，设备拍摄时刻与真实镜头方位需现场核对"}]},
        {"no": "03", "owner": "3号 · 视觉研判", "tag": "模型与线索", "title": "ONNX 推理与候选框",
         "items": [{"label": "输入", "content": "事件静态主图（无主图不产生推理结果）"},
                   {"label": "现场动作", "content": f"权重 {ctx['model_name'] or '未配置'}，引擎 {infer.get('engine') or ctx['engine']}"},
                   {"label": "输出", "content": (f"最近一次检出 {len(infer.get('boxes', []))} 个候选框，耗时 {infer.get('elapsed_ms', '—')} ms" if infer else "尚无推理记录，可在事件台账执行“模型研判”")},
                   {"label": "可见证据", "content": sha_text(infer, ctx)},
                   {"label": "边界", "content": "候选框是待复核线索，不是确诊；训练数据与独立评测集未随包交付"}]},
        {"no": "04", "owner": "4号 · 应用核查", "tag": "核查与交付", "title": "岗位复核与报告导出",
         "items": [{"label": "输入", "content": "影像、报文、模型线索与现场描述"},
                   {"label": "现场动作", "content": "登记复核结论，必要时生成核查清单并派发负责人"},
                   {"label": "输出", "content": f"已处理 {counts[STATES[2]]} · 误报 {counts[STATES[3]]} · 需补证 {counts[STATES[1]]}"},
                   {"label": "下游", "content": "CSV/JSON 报告与指挥大屏读数同源，按当前任务隔离"},
                   {"label": "可见证据", "content": "复核校验最新流水 ID，记录前后状态与备注"}]},
    ]
    return chapters, chains


def build(c, task, ctx):
    t = one(c, "SELECT * FROM tasks WHERE id=?", task) or {"id": task, "title": task, "scope": "sample"}
    facts = event_facts(c, task)
    event_nodes, chains = build_nodes(facts, ctx)
    nodes = infra_nodes(c, task, ctx) + event_nodes
    total = len(event_nodes)
    done = sum(1 for n in event_nodes if n["status"] == "done")
    progress = round(100 * done / total) if total else 0
    stage_stat = {s["id"]: {"total": sum(1 for n in nodes if n["stageId"] == s["id"]),
                            "done": sum(1 for n in nodes if n["stageId"] == s["id"] and n["status"] == "done")}
                  for s in STAGES}
    roles = []
    for i, role in enumerate(ROLES):
        own = [n for n in nodes if n["roleId"] == role["id"]]
        roles.append(dict(role, color=COLORS[i], metrics=[
            f"{sum(1 for n in own if n['status'] == 'done')}/{len(own)} 项已落",
            f"{sum(1 for n in own if n['status'] == 'todo')} 项待推进"]))
    chapters, handoff = build_chapters(c, task, t, nodes, facts, ctx)
    edges = [{"from": chains[0][i], "to": chains[0][i + 1]} for i in range(len(chains[0]) - 1)] if chains else []
    return {
        "meta": {"project": ctx["project"], "team": "四岗协同 · 空地巡检", "system": "鸡舍空地协同巡检指挥大屏",
                 "task": t, "date": time.strftime("%Y.%m.%d"), "stamp": stamp()},
        "stats": [{"key": "events", "label": "巡检事件", "value": len(facts), "icon": "hexagon"},
                  {"key": "open", "label": "待核查", "value": sum(1 for e in facts if e["status"] in STATES[:2]), "icon": "circle"},
                  {"key": "evidence", "label": "证据素材", "value": one(c, "SELECT COUNT(*) AS n FROM assets WHERE task=?", task)["n"], "icon": "images"},
                  {"key": "progress", "label": "整体进度", "value": f"{progress}%", "icon": "pie-chart"}],
        "progress": {"total": total, "done": done, "percent": progress},
        "roles": roles,
        "stages": [dict(s, **stage_stat[s["id"]]) for s in STAGES],
        "nodes": nodes,
        "edges": edges,
        "handoff": handoff,
        "assignments": build_assignments(nodes, facts, ctx),
        "chapters": chapters,
        "truncated": len(facts) >= NODE_LIMIT,
    }
