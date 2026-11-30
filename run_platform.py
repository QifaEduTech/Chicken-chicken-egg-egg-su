"""Start/stop the project-owned workstation and local MQTT commissioning broker."""
import argparse
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
from urllib.request import urlopen
import webbrowser

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "runtime"
STOP = RUN / "stop.request"


def available(port):
    with socket.socket() as sock:
        return sock.connect_ex(("127.0.0.1", port)) != 0


def pick_broker_port():
    """First free loopback port for the built-in broker; 1883 stays the documented default."""
    for port in (1883, *range(18883, 18893)):
        if available(port):
            return port
    return None


def expected_build():
    """磁盘上 server.py 的版本号；正在运行的进程版本与它不同 = 旧进程。"""
    try:
        m = re.search(r'^BUILD = "([^"]+)"', (ROOT / "工作台" / "server.py").read_text(encoding="utf-8"), re.M)
    except OSError:
        return ""
    return m.group(1) if m else ""


def listening_pids(port):
    """Windows：用 netstat 找出监听 127.0.0.1:<port> 的进程号。"""
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, errors="ignore",
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    pids = set()
    for line in out.splitlines():
        cols = line.split()
        if len(cols) >= 5 and cols[0] == "TCP" and cols[1].endswith(f":{port}") and cols[3] == "LISTENING":
            if cols[4].isdigit() and cols[4] != "0":
                pids.add(int(cols[4]))
    return pids


def stop_stale(port, pid=None):
    """先礼后兵：写 stop.request（新版本进程会自己退出），等不到再结束监听该端口的进程。"""
    RUN.mkdir(exist_ok=True)
    STOP.touch()
    for _ in range(30):
        if available(port):
            break
        time.sleep(0.2)
    if not available(port):
        targets = {int(pid)} if isinstance(pid, int) else set()
        targets |= listening_pids(port)
        for target in targets:
            subprocess.run(["taskkill", "/PID", str(target), "/F"], capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        for _ in range(50):
            if available(port):
                break
            time.sleep(0.2)
    STOP.unlink(missing_ok=True)
    if not available(port):
        raise RuntimeError(f"旧工作台进程没能结束，端口 {port} 仍被占用。请在任务管理器里结束 python.exe 后再运行「一键启动」。")
    print("旧进程已结束。")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--port", type=int, default=8770)
    args = parser.parse_args()
    RUN.mkdir(exist_ok=True)
    if args.stop:
        STOP.touch()
        print("Stop requested.")
        # 旧版本进程不认 stop.request（或启动器已不在）：等 6 秒，端口还被本项目占着就直接结束它
        for _ in range(30):
            if available(args.port):
                return
            time.sleep(0.2)
        try:
            with urlopen(f"http://127.0.0.1:{args.port}/api/health", timeout=3) as response:
                info = json.load(response)
        except (OSError, ValueError):
            return
        if info.get("application") == "lingmu-workstation":
            stop_stale(args.port, info.get("pid"))
        return
    address = f"http://127.0.0.1:{args.port}/"
    if not available(args.port):
        with urlopen(address + "api/health", timeout=3) as response:
            info = json.load(response)
        expected_data = Path(os.getenv("LINGMU_DATA", str(ROOT / "工作台" / "data"))).resolve()
        if info.get("application") != "lingmu-workstation" or Path(info.get("data", "")) != expected_data:
            raise RuntimeError(f"Port {args.port} belongs to another service. Choose a different --port.")
        want = expected_build()
        if want and info.get("build") == want:
            if args.open:
                webbrowser.open(address)
            print("This workstation is already running.")
            return
        # 端口上是本项目的旧版本进程（升级后没退出、或启动器窗口没了成了孤儿）：结束它再用新代码启动
        print(f"检测到正在运行的是旧版本工作台（{info.get('build') or '更新前'} → {want}），正在结束旧进程…")
        stop_stale(args.port, info.get("pid"))
    external = os.getenv("LINGMU_MQTT_HOST", "")
    broker_port = None
    if not external:
        wanted = os.getenv("LINGMU_MQTT_PORT", "")
        if wanted:
            broker_port = int(wanted)
            if not available(broker_port):
                raise RuntimeError(
                    f"Port {broker_port} is occupied (LINGMU_MQTT_PORT). Free it, choose another port,"
                    " or set LINGMU_MQTT_HOST to reuse your own broker.")
        else:
            broker_port = pick_broker_port()
            if broker_port is None:
                raise RuntimeError(
                    "No free loopback port for the local MQTT broker (tried 1883, 18883-18892)."
                    " Set LINGMU_MQTT_HOST to reuse your own broker.")
            if broker_port != 1883:
                print(f"Note: port 1883 is in use; the built-in MQTT broker will listen on {broker_port}.")
                print(f"      Point boards at 127.0.0.1:{broker_port}, or free 1883 to use the default.")
    STOP.unlink(missing_ok=True)
    env = dict(os.environ, PYTHONUTF8="1", PYTHONUNBUFFERED="1")
    env.setdefault("LINGMU_MQTT_HOST", "127.0.0.1")
    if broker_port is not None:
        env["LINGMU_MQTT_PORT"] = str(broker_port)
    env.setdefault("LINGMU_MODEL", str(ROOT / "摄像头测试" / "best.onnx"))
    children, logs, roles = [], [], []
    try:
        services = (["mqtt_broker"] if not external else []) + ["server"]
        for name in services:
            log = (RUN / (name + ".log")).open("a", encoding="utf-8")
            logs.append(log)
            command = [sys.executable, "-B", str(ROOT / "工作台" / (name + ".py"))]
            if name == "server":
                command.extend(["--port", str(args.port)])
            elif name == "mqtt_broker":
                command.extend(["--port", str(broker_port)])
            roles.append(name)
            children.append(subprocess.Popen(
                command,
                env=env, stdout=log, stderr=log, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)))
        deadline = time.monotonic() + 30
        while available(args.port):
            server = children[roles.index("server")]
            if server.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError("Startup failed. See runtime/server.log and mqtt_broker.log.")
            time.sleep(0.2)
        if args.open:
            webbrowser.open(address)
        print(f"Workstation {address} | Screen {address}screen")
        if broker_port is not None:
            print(f"MQTT broker 127.0.0.1:{broker_port} | topic lingmu/telemetry/<device>")
        dead_broker = False
        while not STOP.exists():
            for name, process in zip(roles, children):
                if process.poll() is None:
                    continue
                if name == "server":
                    raise RuntimeError("Workstation service exited. See runtime/server.log.")
                if not dead_broker:
                    dead_broker = True
                    print("Warning: the local MQTT broker exited; the workstation keeps running.")
                    print("         MQTT ingestion is unavailable until you restart. See runtime/mqtt_broker.log.")
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for process in children:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=10)
        for log in logs:
            log.close()
        STOP.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
