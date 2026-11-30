"""异常信息汇总：设备清单 + 当前读数（模拟）+ 在办的异常线索。

读数不是每次请求随机生成，而是按时间做缓慢漂移：同一秒内两次请求结果一致，
页面上看着"在动"，但刷新不会跳数。真实告警（待复核 / 需补证）按笼位挂到对应
设备上，所以模拟设备和真实线索出现在同一条记录里。
"""

import math
import time

ALARM_TEMP = 26.0   # 环控上限，与 planner.RULES["hen_temp"] 的阈值保持一致
WARN_TEMP = 24.0
HUM_LOW, HUM_HIGH = 40.0, 65.0
# 设备外壳温度另有自己的上限：相机、底盘、配电按"过温"判，不套环控阈值
LIMITS = {
    "环境传感器": (ALARM_TEMP, WARN_TEMP),
    "可见光相机": (55.0, 45.0),
    "红外相机": (55.0, 45.0),
    "升降云台": (50.0, 40.0),
    "巡检底盘": (50.0, 40.0),
    "配电单元": (45.0, 40.0),
}

DEVICES = (
    # 设备号, 类型, 位置名, 笼位, 区域, 基准温度, 基准湿度
    ("DHT22-1F-01", "环境传感器", "一号舍 · 东排", "1-1-1", "一号舍", 25.4, 61.0),
    ("DHT22-1F-02", "环境传感器", "一号舍 · 中排", "1-2-1", "一号舍", 27.6, 58.0),
    ("CAM-1F-01", "可见光相机", "一号舍 · 过道", "1-2-3", "一号舍", 24.9, None),
    ("RMC-01", "巡检底盘", "一号舍 · 西排", "1-3-4", "一号舍", 26.8, None),
    ("DHT22-2F-01", "环境传感器", "二号舍 · 东排", "2-1-2", "二号舍", 23.7, 64.0),
    ("DHT22-2F-02", "环境传感器", "二号舍 · 中排", "2-2-1", "二号舍", 22.9, 66.0),
    ("CAM-2F-01", "红外相机", "二号舍 · 过道", "2-2-2", "二号舍", 23.2, None),
    ("LIFT-2F-01", "升降云台", "二号舍 · 料线", "2-3-1", "二号舍", 24.4, None),
    ("DHT22-3F-01", "环境传感器", "三号舍 · 东排", "3-1-1", "三号舍", 26.1, 57.0),
    ("DHT22-3F-02", "环境传感器", "三号舍 · 中排", "3-2-1", "三号舍", 25.0, 59.0),
    ("PWR-3F-01", "配电单元", "三号舍 · 配电间", "3-2-3", "三号舍", 47.6, None),
    ("CAM-3F-01", "红外相机", "三号舍 · 过道", "3-3-2", "三号舍", 24.1, None),
)
OFFLINE = ("DHT22-3F-02",)
# 「数据演示」里可以改这张设备表：存了就用存的，没存（或恢复默认）就用上面的 DEVICES。
# 它是演示配置不是证据，所以和会诊话术（scripts）一样不写 history。
SCHEMA = """
CREATE TABLE IF NOT EXISTS demo_devices(
  seq INTEGER PRIMARY KEY, device TEXT NOT NULL UNIQUE, kind TEXT NOT NULL, label TEXT NOT NULL,
  loc TEXT NOT NULL, area TEXT NOT NULL, temp REAL NOT NULL, hum REAL, drift INTEGER NOT NULL DEFAULT 1,
  offline INTEGER NOT NULL DEFAULT 0, stamp TEXT NOT NULL);
"""
MAX_DEVICES = 40
PENDING = ("待复核", "需补证")
# 设备类型 → planner.RULES 的指标键。「异常汇总」里点会诊时按这张表生成告警；
# LIMITS 的告警线必须等于对应规则的 limit（test_fleet_crew_and_handoff 会核对）。
METRIC = {
    "环境传感器": "hen_temp",
    "可见光相机": "camera_temp",
    "红外相机": "camera_temp",
    "升降云台": "lift_temp",
    "巡检底盘": "chassis_temp",
    "配电单元": "power_temp",
}


def builtin():
    return [dict(device=d, kind=k, label=l, loc=loc, area=a, temp=t, hum=h, drift=True, offline=d in OFFLINE)
            for d, k, l, loc, a, t, h in DEVICES]


def table(c):
    """当前生效的设备表（演示里保存过就用保存的）。"""
    try:
        rows = [dict(r) for r in c.execute("SELECT * FROM demo_devices ORDER BY seq")]
    except Exception:  # 老库首次启动前还没建表
        rows = []
    if not rows:
        return builtin(), False
    for r in rows:
        r["drift"], r["offline"] = bool(r["drift"]), bool(r["offline"])
        r.pop("seq", None), r.pop("stamp", None)
    return rows, True


def catalog(c):
    rows, custom = table(c)
    return {"rows": rows, "custom": custom, "max": MAX_DEVICES,
            "kinds": [{"kind": k, "alarm": a, "warn": w, "metric": METRIC[k]} for k, (a, w) in LIMITS.items()]}


def _num(v, label, lo, hi, allow_none=False):
    if v is None or v == "":
        if allow_none:
            return None
        raise ValueError(f"{label}不能为空")
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) or not lo <= float(v) <= hi:
        raise ValueError(f"{label}应为 {lo:g} 至 {hi:g} 之间的数字")
    return round(float(v), 1)


def save(c, d, text, now):
    """整表覆盖保存；reset=True 删掉自定义表，回到内置 12 台。"""
    if d.get("reset"):
        c.execute("DELETE FROM demo_devices")
        return catalog(c)
    items = d.get("rows")
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_DEVICES:
        raise ValueError(f"设备表需要 1 至 {MAX_DEVICES} 行")
    seen, clean = set(), []
    for i, it in enumerate(items, 1):
        if not isinstance(it, dict):
            raise ValueError(f"第 {i} 行格式无效")
        device = text(it.get("device"), f"第 {i} 行设备号", 40).strip()
        if not all(ch.isalnum() or ch in "-_." for ch in device):
            raise ValueError(f"第 {i} 行设备号只能用字母、数字和 - _ .")
        if device.upper() in seen:
            raise ValueError(f"设备号 {device} 重复")
        seen.add(device.upper())
        kind = it.get("kind")
        if kind not in LIMITS:
            raise ValueError(f"第 {i} 行设备类型无效")
        clean.append(dict(
            device=device, kind=kind,
            label=text(it.get("label"), f"第 {i} 行位置", 40).strip(),
            loc=text(it.get("loc"), f"第 {i} 行笼位", 20).strip(),
            area=text(it.get("area"), f"第 {i} 行区域", 20).strip(),
            temp=_num(it.get("temp"), f"第 {i} 行温度", -40, 150),
            hum=_num(it.get("hum"), f"第 {i} 行湿度", 0, 100, allow_none=True),
            drift=bool(it.get("drift")), offline=bool(it.get("offline"))))
    c.execute("DELETE FROM demo_devices")
    stamp = now()
    for i, r in enumerate(clean):
        c.execute("INSERT INTO demo_devices(seq,device,kind,label,loc,area,temp,hum,drift,offline,stamp) "
                  "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (i, r["device"], r["kind"], r["label"], r["loc"], r["area"],
                                                   r["temp"], r["hum"], int(r["drift"]), int(r["offline"]), stamp))
    return catalog(c)


def iso(stamp):
    local = time.localtime(stamp)
    zone = time.strftime("%z", local)
    return time.strftime("%Y-%m-%dT%H:%M:%S", local) + zone[:3] + ":" + zone[3:5]


def _drift(index, stamp, span):
    """以 3 分钟为周期的缓慢正弦漂移，幅度 ±span。"""
    return math.sin(stamp / 180.0 + index * 0.7) * span


def reading(index, kind, temp0, hum0, stamp, drift=True):
    alarm, warn = LIMITS.get(kind, (ALARM_TEMP, WARN_TEMP))
    k = 1 if drift else 0  # 关掉波动 = 读数固定为填写值，演示时不会漂过告警线
    temp = round(temp0 + k * _drift(index, stamp, 0.8), 1)
    hum = None if hum0 is None else round(hum0 + k * _drift(index + 3, stamp, 2.0), 1)
    if temp >= alarm:
        level, state = "高", "告警"
    elif temp >= warn:
        level, state = "中", "关注"
    else:
        level, state = "", "正常"
    if hum is not None and not HUM_LOW <= hum <= HUM_HIGH:
        level = level or "低"
        state = "关注" if state == "正常" else state
    return temp, hum, level, state, alarm


def snapshot(c, task="", stamp=None):
    """给前端的一屏汇总：设备行 + 统计 + 按舍分组（只看当前任务里的在办线索）。"""
    stamp = time.time() if stamp is None else stamp
    pending = {}
    sql = ("SELECT e.id, e.loc, e.title, e.status, p.level FROM events e "
           "LEFT JOIN plans p ON p.event = e.id WHERE e.status IN (?, ?)")
    args = list(PENDING)
    if task:
        sql += " AND e.task = ?"
        args.append(task)
    for row in c.execute(sql + " ORDER BY e.stamp DESC", args):
        pending.setdefault(row["loc"], dict(row))
    try:
        talked = {r[0] for r in c.execute("SELECT DISTINCT event FROM talks")}
    except Exception:  # 极老的库还没有会诊表
        talked = set()
    devices = []
    for index, spec in enumerate(table(c)[0]):
        device, kind, label, loc, area = (spec[k] for k in ("device", "kind", "label", "loc", "area"))
        temp, hum, level, state, limit = reading(index, kind, spec["temp"], spec["hum"], stamp, spec["drift"])
        hit = pending.get(loc) or {}
        if spec["offline"]:
            state, level = "离线", level or "低"
        devices.append({
            "device": device,
            "kind": kind,
            "label": label,
            "loc": loc,
            "area": area,
            "temp": temp,
            "hum": hum,
            "limit": limit,
            "level": level,
            "state": state,
            "event": hit.get("id", ""),
            "event_title": hit.get("title", ""),
            "event_status": hit.get("status", ""),
            "event_level": hit.get("level") or "",
            "metric": METRIC.get(kind, ""),
            "talked": bool(hit.get("id")) and hit.get("id") in talked,
        })
    live = [d for d in devices if d["state"] != "离线"]
    temps = [d["temp"] for d in live]
    hottest = max(devices, key=lambda d: d["temp"]) if devices else None
    stats = {
        "total": len(devices),
        "alarm": sum(1 for d in devices if d["state"] == "告警"),
        "watch": sum(1 for d in devices if d["state"] == "关注"),
        "offline": sum(1 for d in devices if d["state"] == "离线"),
        "pending": len(pending),
        "avg_temp": round(sum(temps) / len(temps), 1) if temps else 0.0,
        "max_temp": round(max(temps), 1) if temps else 0.0,
        "max_device": hottest["device"] if hottest else "",
        "limit": ALARM_TEMP,
    }
    areas = []
    for area in sorted({d["area"] for d in devices}):
        group = [d for d in devices if d["area"] == area]
        nums = [d["temp"] for d in group if d["state"] != "离线"]
        areas.append({
            "area": area,
            "total": len(group),
            "alarm": sum(1 for d in group if d["state"] == "告警"),
            "offline": sum(1 for d in group if d["state"] == "离线"),
            "avg_temp": round(sum(nums) / len(nums), 1) if nums else 0.0,
        })
    return {
        "generated": iso(stamp),
        "limit": ALARM_TEMP,
        "devices": devices,
        "stats": stats,
        "areas": areas,
    }