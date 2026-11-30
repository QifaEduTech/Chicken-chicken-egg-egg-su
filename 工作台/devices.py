"""Local RMC100 connection profile and manufacturer device transports."""
import base64
import hashlib
import http.client
import ipaddress
import json
from pathlib import Path
import re
import secrets
import shlex
import socket
import threading
import time
from urllib.parse import urlsplit


# cam_host 为空 = 相机与工控机同一 IP；cam_id 是原厂流地址里的设备号。两者都存在 device_profile 的 JSON 里，
# 老库里没有这两个键时由 profile() 补默认值，无需 ALTER。
DEFAULT = dict(host="192.168.1.126", ssh=22, user="iray", camera=8080, lift=15000,
               cam_host="", cam_id="7206891162728099840")
CAMERA_ORDER = ("left", "right")


def stream_url(ip, cam_id, side):
    """原厂 HTTP-FLV 地址：路径里第二段是相机 IP 的 ASCII 十六进制（192.168.1.126 → 3139322E…）。"""
    return f"http://{ip}/irobot/{cam_id}_{ip.encode('ascii').hex().upper()}_{CAMERA_ORDER.index(side) + 1}_1.live.flv"


CAMERAS = {side: stream_url(DEFAULT["host"], DEFAULT["cam_id"], side) for side in CAMERA_ORDER}
NETWORKS = [ipaddress.ip_network(x) for x in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
SCHEMA = """
CREATE TABLE IF NOT EXISTS device_profile(id INTEGER PRIMARY KEY CHECK(id=1),profile TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS device_hostkeys(endpoint TEXT PRIMARY KEY, fingerprint TEXT NOT NULL);
"""
LOCK = threading.Lock()
LIFT_LOCK = threading.Lock()
session = None


def profile(c):
    row = c.execute("SELECT profile FROM device_profile WHERE id=1").fetchone()
    if not row:
        return DEFAULT.copy()
    p = json.loads(row[0])
    for k in ("cam_host", "cam_id"):
        p.setdefault(k, DEFAULT[k])
    return p


def camera_host(p):
    return p.get("cam_host") or p["host"]


def camera_auto(p):
    """按相机 IP 自动生成的两路地址（未手动覆盖时使用）。"""
    return {side: stream_url(camera_host(p), p.get("cam_id") or DEFAULT["cam_id"], side) for side in CAMERA_ORDER}


def camera_sources(p):
    """stream_<side> 不存在 = 自动；"" = 停用；其余 = 手动填写的完整地址。"""
    auto = camera_auto(p)
    return {side: p.get("stream_" + side, auto[side]) for side in CAMERA_ORDER}


def camera_target(url):
    if not isinstance(url, str) or not url or len(url) > 1024 or not re.fullmatch(r"[!-~]+", url):
        raise ValueError("相机流地址格式无效")
    try:
        part = urlsplit(url)
        host = ipaddress.IPv4Address(part.hostname or "")
        port = 80 if part.port is None else part.port
    except ValueError as exc:
        raise ValueError("相机流地址格式无效") from exc
    if (part.scheme != "http" or part.netloc not in (str(host), f"{host}:{port}")
            or not any(host in net for net in NETWORKS) or not port
            or not part.path.endswith(".flv") or "?" in url or "#" in url):
        raise ValueError("请输入局域网 IPv4 上不含账号或查询参数的 HTTP-FLV 地址")
    return str(host), port, part.path


def lan_ipv4(value, label):
    try:
        addr = ipaddress.IPv4Address(value)
        if not any(addr in net for net in NETWORKS):
            raise ValueError()
    except ValueError:
        raise ValueError(f"{label}必须是局域网 IPv4 地址")
    return str(addr)


def save(c, d):
    p = {k: d.get(k, DEFAULT[k] if k in ("cam_host", "cam_id") else None) for k in DEFAULT}
    p["host"] = lan_ipv4(p["host"], "工控机地址")
    if not isinstance(p["cam_host"], str):
        raise ValueError("相机地址必须是局域网 IPv4 地址")
    p["cam_host"] = p["cam_host"].strip()
    if p["cam_host"]:
        p["cam_host"] = lan_ipv4(p["cam_host"], "相机地址")
        if p["cam_host"] == p["host"]:
            p["cam_host"] = ""
    if not isinstance(p["cam_id"], str) or not re.fullmatch(r"[0-9]{1,32}", p["cam_id"].strip()):
        raise ValueError("相机设备号应为 1 至 32 位数字")
    p["cam_id"] = p["cam_id"].strip()
    if not isinstance(p["user"], str) or not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_-]{0,31}", p["user"]):
        raise ValueError("SSH 用户名无效")
    for k in ("ssh", "camera", "lift"):
        if type(p[k]) is not int or not 1 <= p[k] <= 65535:
            raise ValueError("端口应为 1 至 65535 的整数")
    previous = profile(c)
    for side in CAMERA_ORDER:
        key = "stream_" + side
        if key in d:
            url = d[key]
            if url == "auto":
                continue  # 回到自动：不存覆盖值
            if url != "":
                camera_target(url)
            p[key] = url
        elif key in previous:
            p[key] = previous[key]
    with LOCK:
        if session and (session["deadline"] < time.monotonic() or session["chan"].closed):
            close_session()
        if session:
            raise ValueError("请先断开底盘控制会话，再修改连接")
        c.execute("INSERT OR REPLACE INTO device_profile VALUES(1,?)", (json.dumps(p),))
    return p


def probe(p, kind):
    host = camera_host(p) if kind == "camera" else p["host"]
    try:
        with socket.create_connection((host, p[kind]), timeout=1.2):
            return True
    except OSError:
        return False


def lift(p, high):
    if type(high) is not int or not 0 <= high <= 2000:
        raise ValueError("目标高度必须是 0 至 2000 的整数")
    if not LIFT_LOCK.acquire(False):
        raise ValueError("上一条升降请求尚未返回")
    conn = http.client.HTTPConnection(p["host"], p["lift"], timeout=3)
    try:
        try:
            conn.connect()
        except OSError as exc:
            raise ValueError("无法连接升降端口，未发送目标；请检查热点和端口") from exc
        conn.request("GET", "/iray-sensors/control_steepmotor/set_steepmotor_high?vel=10&high=" + str(high))
        r = conn.getresponse()
        body = r.read(1024).decode("utf-8", "replace").strip()
        if not 200 <= r.status < 300:
            raise ValueError("升降接口返回 HTTP %s；请现场核对设备状态" % r.status)
        return dict(high=high, status=r.status, reply=body)
    except (OSError, http.client.HTTPException) as exc:
        raise ValueError("升降回执不完整，目标可能已接收；请现场查看，不要重复发送") from exc
    finally:
        conn.close()
        LIFT_LOCK.release()


class FirstContact(Exception):
    pass


def close_session():
    global session
    if session:
        session["client"].close()
        session = None


def login(c, p, d):
    global session
    try:
        import paramiko
    except ImportError:
        raise ValueError("SSH 组件缺失，请在工作台目录运行「安装底盘组件.cmd」，再启动工作台")
    endpoint = "%s:%s" % (p["host"], p["ssh"])
    saved = c.execute("SELECT fingerprint FROM device_hostkeys WHERE endpoint=?", (endpoint,)).fetchone()
    class CheckKey(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, client, hostname, key):
            fp = "SHA256:" + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")
            if saved and saved[0] != fp:
                raise ValueError("已保存的 SSH 主机指纹发生变化，连接已拒绝，请核验设备身份")
            if not saved and d.get("trust") != fp:
                raise FirstContact(fp)
    if session:
        raise ValueError("已有底盘会话；请断开或等待空闲会话到期")
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(CheckKey())
    try:
        client.connect(p["host"], port=p["ssh"], username=p["user"], password=d.get("password") or None,
                       timeout=4, banner_timeout=4, auth_timeout=5, allow_agent=False, look_for_keys=False)
        source = Path(__file__).with_name("remote_keys.py").read_text(encoding="utf-8")
        command = "exec python3 -u -c " + shlex.quote(source)
        chan = client.get_transport().open_session(timeout=5)
        chan.settimeout(12)
        chan.exec_command("bash -ic " + shlex.quote(command))
        stream = chan.makefile("rb")
        if stream.readline(128).strip() != b"READY":
            raise ValueError("键控程序未就绪：请检查 ROS 环境、底盘订阅和原厂 teleop 的速度输出")
        if not saved:
            c.execute("INSERT INTO device_hostkeys VALUES(?,?)", (endpoint, d["trust"]))
        token = secrets.token_urlsafe(24)
        session = dict(client=client, chan=chan, stream=stream, token=token, task=d["task"], deadline=time.monotonic()+60)
        return {"session":token}
    except FirstContact as exc:
        return {"fingerprint":str(exc)}
    except paramiko.AuthenticationException as exc:
        raise ValueError("SSH 登录被拒绝，请核对用户名和密码") from exc
    except (paramiko.SSHException, OSError, EOFError) as exc:
        raise ValueError("未建立 SSH 键控会话，请检查热点、SSH 服务、登录信息和原厂程序") from exc
    finally:
        if not session:
            client.close()


def drive(c, p, d):
    action = d.get("action")
    if not LOCK.acquire(blocking=False):
        raise ValueError("已有设备操作进行中，本次操作未排队或发送")
    try:
        if session and (session["deadline"] < time.monotonic() or session["chan"].closed):
            close_session()
        if action == "login":
            return login(c, p, d)
        if not session or d.get("session") != session["token"] or d.get("task") != session["task"]:
            raise ValueError("键控会话已断开或到期，请重新连接")
        if action == "disconnect":
            close_session()
            return {"closed":True}
        key = {"forward":"i","back":",","left":"j","right":"l","stop":"k"}.get(action)
        if not key:
            raise ValueError("无效点动方向")
        try:
            session["chan"].settimeout(2)
            session["chan"].sendall((key+"\n").encode())
            if session["stream"].readline(64).strip() != b"STOP_KEY_SENT":
                raise OSError()
        except (OSError, EOFError) as exc:
            close_session()
            raise ValueError("键控回执中断，请在现场确认停车；不自动重发") from exc
        session["deadline"] = time.monotonic()+60
        return {"stopKeySent":True}
    finally:
        LOCK.release()
