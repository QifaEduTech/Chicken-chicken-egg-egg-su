"""Offline HTTP regression tests. Never use the operator's database or devices."""
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import server as app
from robot_bridge import Motion
import devices
from http.server import BaseHTTPRequestHandler, HTTPServer


class Workstation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        old = app.DATA
        self.addCleanup(setattr, app, "DATA", old)
        app.DATA = Path(temp.name)
        app.init()
        http = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        self.base = f"http://127.0.0.1:{http.server_port}"
        threading.Thread(target=http.serve_forever, daemon=True).start()
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)

    def request(self, path, data=None, headers=None):
        if isinstance(data, dict):
            data = json.dumps(data).encode()
        req = Request(self.base + path, data=data, headers={"X-Workstation": "local", **(headers or {})})
        try:
            response = urlopen(req, timeout=10)
        except HTTPError as exc:
            exc.close()
            raise
        with response as r:
            payload = r.read()
            return json.loads(payload) if r.headers.get_content_type() == "application/json" else payload

    def test_isolation_and_upload(self):
        r = self.request
        self.assertEqual(len(r("/api/state?task=TRAIN")["assets"]), 14)
        self.assertEqual(r("/api/state?task=FIELD")["assets"], [])
        sample = (app.ROOT / "samples" / "1.png").read_bytes()
        url = "/api/upload?task=FIELD&source=qa&name=test.png"
        with self.assertRaises(HTTPError):
            r(url, sample)
        self.assertEqual(list((app.DATA / "uploads").iterdir()), [])
        with self.assertRaises(HTTPError):
            r("/api/task", {"scope": "sample", "title": "qa"}, {"Origin": "https://invalid.example"})
        task = r("/api/task", {"scope": "sample", "title": "qa"})["id"]
        a = r(url.replace("FIELD", task), sample)["id"]
        self.assertEqual(r("/media/" + a, headers={"Range": "bytes=0-7"}),sample[:8])
        event = r("/api/event", dict(task=task, asset=a, title="qa", loc="A", actor="qa"))["id"]
        self.assertEqual(r("/api/event?id="+event)["event"]["asset"], a)

    def test_packet_review_export(self):
        r = self.request
        packet = dict(device="qa", sample="001", captured="2026-11-24T11:00:00+08:00",
                      version="test", metric="voltage", value=3.3, unit="V", status="test")
        data = dict(packet=packet, task="FIELD", actor="qa", loc="bench", title="fixture")
        eid = r("/api/intake", data)["id"]
        self.assertTrue(r("/api/intake", data)["duplicate"])
        with self.assertRaises(HTTPError):
            r("/api/intake", {**data, "packet": {**packet, "value": 3}})
        with self.assertRaises(HTTPError):
            r("/api/handoff",dict(event=eid,actor="qa",role=app.ROLES[0],note="test",asset="S-png-1"))
        r("/api/handoff",dict(event=eid,actor="qa",role=app.ROLES[0],note="test"))
        d = r("/api/event?id="+eid)
        review = dict(event=eid, actor="qa", note="checked", status=app.STATES[2], revision=d["history"][-1]["id"])
        r("/api/review", review)
        with self.assertRaises(HTTPError):
            r("/api/review", review)
        exported = r("/api/export?task=FIELD&format=json")["cases"]
        self.assertEqual(len(exported),1)
        self.assertEqual(exported[0]["event"]["status"],app.STATES[2])
        self.assertEqual(len(exported[0]["telemetry"]),1)
        self.assertIn(eid,r("/api/export?task=FIELD&format=csv").decode("utf-8-sig"))
        app.init()
        self.assertEqual(len(r("/api/state?task=FIELD")["events"]),1)

    def test_agent_tools_and_assignment(self):
        r = self.request
        payload = {"task":"TRAIN","mode":"checks"}
        checks = r("/api/agent-run", payload)
        self.assertEqual(checks["total"],5)
        self.assertFalse(checks["model"])
        eid = checks["records"][0]["id"]
        assign = dict(run=checks["id"],event=eid,actor="值班员",task="TRAIN")
        for bad in (dict(assign,task="FIELD"),dict(assign,event="other")):
            with self.assertRaises(HTTPError):
                r("/api/agent-assign",bad)
        r("/api/agent-assign", assign)
        with self.assertRaises(HTTPError):
            r("/api/agent-assign", assign)
        self.assertEqual(r("/api/event?id="+eid)["history"][-1]["payload"]["run"],checks["id"])
        self.assertEqual(r("/api/agent-run",dict(payload,mode="search",keyword=eid))["total"],1)
        self.assertEqual(r("/api/agent-run",dict(payload,mode="report",task="FIELD"))["total"],0)
        self.assertEqual(len(r("/api/agent-history?task=TRAIN")),2)
        with patch.dict(app.os.environ,{"LINGMU_OLLAMA_MODEL":"off","LINGMU_ROBOT_KEY":""}):
            with self.assertRaises(HTTPError):
                r("/api/agent-run",dict(payload,mode="ask",question="查询事件"))
            with self.assertRaises(HTTPError):
                r("/api/robot",{"action":"forward","task":"FIELD"})
        with patch.dict(app.os.environ,{"LINGMU_ROBOT_KEY":"x"*24}):
            with self.assertRaises(HTTPError):
                r("/api/robot",{"action":"arm","task":"TRAIN"})
        self.assertIn("空地协同巡检指挥中心",r("/screen").decode())

    def test_migration_preserves_operator_notes(self):
        with app.db() as c:
            c.execute("UPDATE tasks SET title='教学素材巡检' WHERE id='TRAIN'")
            app.add_log(c,"DEMO-001","应用核查","operator","备注","教学素材巡检")
        app.init()
        d=self.request("/api/event?id=DEMO-001")
        self.assertEqual(d["history"][-1]["note"],"教学素材巡检")
        self.assertEqual(self.request("/api/state?task=TRAIN")["task"]["title"],"巡检回放档案")

    def test_deadman_and_single_use_authorization(self):
        stamp, calls = [100.0], []
        g=Motion(lambda *v:calls.append(v),lambda:True,lambda:stamp[0])
        with self.assertRaises(ValueError):
            g.request("arm")
        g.interlock(True)
        token=g.request("arm")["token"]
        g.request("forward",token)
        with self.assertRaises(ValueError):
            g.request("forward",token)
        stamp[0]+=.23
        g.tick()
        self.assertEqual(calls[-1],(0,0))
        stamp[0]+=1
        self.assertFalse(g.request("status")["ready"])
        g.interlock(True)
        g.request("left",g.request("arm")["token"])
        g.interlock(False)
        self.assertEqual(calls[-1],(0,0))

    def test_device_configuration_scope_and_lift(self):
        r = self.request
        p = r("/api/config")["device"]
        self.assertEqual(p,devices.DEFAULT)
        for changes in ({"host":"8.8.8.8"},{"ssh":True},{"lift":65536},{"user":"a;echo b"}):
            with self.assertRaises(HTTPError):
                r("/api/device-settings",{**p,**changes})
        p = r("/api/device-settings",{**p,"host":"192.168.8.126","camera":8090})
        app.init()
        self.assertEqual(r("/api/config")["camera"],"http://192.168.8.126:8090")
        payload = dict(profile=p,task="FIELD",high=500,confirm=True)
        with patch.object(devices,"probe",side_effect=[True,False,True]) as check:
            self.assertEqual(r("/api/device-test",{"profile":p}),dict(ssh=True,camera=False,lift=True))
            self.assertEqual(check.call_count,3)
        for ch in ({"task":"TRAIN"},{"profile":devices.DEFAULT},{"confirm":False},{"high":2001},{"high":True}):
            with self.assertRaises(HTTPError):
                r("/api/lift",{**payload,**ch})
        with patch.object(devices,"lift",return_value={"status":200}) as send:
            self.assertEqual(r("/api/lift",payload)["status"],200)
            send.assert_called_once_with(p,500)
        with self.assertRaises(HTTPError):
            r("/api/drive",{"profile":p,"task":"TRAIN","action":"login"})
        with self.assertRaises(HTTPError):
            r("/api/drive",{"profile":p,"task":"FIELD","action":"forward","session":"invalid"})

    def test_lift_transport(self):
        calls=[]
        class Device(BaseHTTPRequestHandler):
            code=200
            def do_GET(self):
                calls.append(self.path)
                self.send_response(self.code)
                self.end_headers()
                self.wfile.write(b"device reply")
        srv=HTTPServer(("127.0.0.1",0),Device)
        threading.Thread(target=srv.serve_forever,daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        p=dict(host="127.0.0.1",lift=srv.server_port)
        self.assertEqual(devices.lift(p,500),dict(high=500,status=200,reply="device reply"))
        Device.code=302
        with self.assertRaisesRegex(ValueError,"302"):
            devices.lift(p,0)
        self.assertEqual(calls,[f"/iray-sensors/control_steepmotor/set_steepmotor_high?vel=10&high={n}" for n in (500,0)])

    def test_camera_configuration_stream_and_capture_scope(self):
        cfg = self.request("/api/config")
        self.assertEqual(cfg["cameraStreams"], devices.CAMERAS)
        for url in ("http://8.8.8.8/feed.flv", "http://u@192.168.1.126/feed.flv",
                    "http://192.168.1.126/feed.flv?key=x", "rtsp://192.168.1.126/feed.flv"):
            with self.assertRaises(HTTPError) as cm:
                self.request("/api/device-settings", {**cfg["device"], "stream_left": url})
            self.assertEqual(cm.exception.code, 400)

        class Camera(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/redirect.flv":
                    self.send_response(302)
                    self.send_header("Location", "/left.flv")
                    self.end_headers()
                else:
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"FLV-test-camera")

        upstream = HTTPServer(("127.0.0.1", 0), Camera)
        threading.Thread(target=upstream.serve_forever, daemon=True).start()
        self.addCleanup(upstream.server_close)
        self.addCleanup(upstream.shutdown)
        stream = "/api/camera-stream?side=left&task="
        with patch.object(devices, "camera_target", return_value=("127.0.0.1", upstream.server_port, "/left.flv")) as target:
            self.assertEqual(self.request(stream+"FIELD"), b"FLV-test-camera")
            target.assert_called_once_with(devices.CAMERAS["left"])
            for task, origin, code in (("TRAIN", self.base, 400), ("FIELD", "http://other.example", 403)):
                with self.assertRaises(HTTPError) as cm:
                    self.request(stream+task, headers={"Origin": origin})
                self.assertEqual(cm.exception.code, code)
            target.return_value = ("127.0.0.1", upstream.server_port, "/redirect.flv")
            with self.assertRaises(HTTPError) as cm:
                self.request(stream+"FIELD")
            self.assertEqual(cm.exception.code, 502)

        frame = (app.ROOT / "samples" / "1.jpg").read_bytes()
        upload = "/api/upload?camera=right&name=frame.jpg&task="
        with self.assertRaises(HTTPError) as cm:
            self.request(upload+"TRAIN", frame)
        self.assertEqual(cm.exception.code, 400)
        saved = self.request(upload+"FIELD", frame)
        a, = self.request("/api/state?task=FIELD")["assets"]
        self.assertEqual(a["id"], saved["id"])
        self.assertIn("机器人右相机", a["source"])
        self.assertEqual(a["captured"], "")
        self.assertTrue(a["stamp"])

    def test_camera_ip_follows_profile(self):
        r = self.request
        p = r("/api/config")["device"]
        auto = lambda ip, ch: f"http://{ip}/irobot/{p['cam_id']}_{ip.encode().hex().upper()}_{ch}_1.live.flv"
        # 默认与工控机同址，地址与旧版硬编码一致
        self.assertEqual(p["cam_host"], "")
        self.assertEqual(devices.CAMERAS["left"], auto("192.168.1.126", 1))
        # 单独设相机 IP：两路流地址与原厂管理页一起跟着变，工控机地址不动
        r("/api/device-settings", {**p, "cam_host": "192.168.8.20"})
        cfg = r("/api/config")
        self.assertEqual(cfg["cameraStreams"], {"left": auto("192.168.8.20", 1), "right": auto("192.168.8.20", 2)})
        self.assertEqual(cfg["camera"], "http://192.168.8.20:8080")
        self.assertEqual(cfg["device"]["host"], "192.168.1.126")
        # 一路手动覆盖、一路停用，再都切回自动
        url = "http://192.168.8.30/custom.flv"
        r("/api/device-settings", {**cfg["device"], "stream_left": url, "stream_right": ""})
        self.assertEqual(r("/api/config")["cameraStreams"], {"left": url, "right": ""})
        r("/api/device-settings", {**r("/api/config")["device"], "stream_left": "auto", "stream_right": "auto"})
        self.assertEqual(r("/api/config")["cameraStreams"]["right"], auto("192.168.8.20", 2))
        # 与工控机相同的相机 IP 归一成空（同址）
        r("/api/device-settings", {**p, "cam_host": "192.168.1.126"})
        self.assertEqual(r("/api/config")["device"]["cam_host"], "")
        for ch in ({"cam_host": "8.8.8.8"}, {"cam_host": "abc"}, {"cam_id": "12a"}, {"cam_id": ""}):
            with self.assertRaises(HTTPError) as cm:
                r("/api/device-settings", {**p, **ch})
            self.assertEqual(cm.exception.code, 400)
        # 老库的 profile 没有 cam_host / cam_id：按同址 + 默认设备号补齐
        old = {k: v for k, v in devices.DEFAULT.items() if not k.startswith("cam_")}
        with app.db() as c:
            c.execute("INSERT OR REPLACE INTO device_profile VALUES(1,?)", (json.dumps({**old, "host": "192.168.9.9"}),))
        cfg = r("/api/config")
        self.assertEqual(cfg["cameraStreams"]["left"], auto("192.168.9.9", 1))
        self.assertEqual(cfg["device"]["cam_id"], devices.DEFAULT["cam_id"])

    def test_fleet_crew_and_handoff(self):
        import fleet, planner
        r = self.request
        # 告警线与规则阈值一致，否则汇总页标「告警」而方案写另一个阈值
        for kind, (alarm, _) in fleet.LIMITS.items():
            self.assertEqual(planner.RULES[fleet.METRIC[kind]]["limit"], alarm)
        # PWR-3F-01 基准 47.6 ℃ ±0.8，始终高于配电 45 ℃ 告警线
        out = r("/api/fleet-crew", {"task": "TRAIN", "device": "PWR-3F-01", "actor": "qa"})
        self.assertTrue(out["created"])
        self.assertEqual(out["plan"]["code"], "POWER_TEMP")
        self.assertEqual(len(out["turns"]), 7)
        ev = out["event"]
        again = r("/api/fleet-crew", {"task": "TRAIN", "device": "PWR-3F-01"})
        self.assertEqual((again["event"], again["created"]), (ev, False))
        row = next(d for d in r("/api/fleet?task=TRAIN")["devices"] if d["device"] == "PWR-3F-01")
        self.assertEqual((row["event"], row["talked"]), (ev, True))
        # DHT22-2F-01 基准 23.7 ℃ ±0.8，永远到不了 26 ℃：拒绝会诊；不存在的设备 404
        for device, code in (("DHT22-2F-01", 400), ("NOPE", 404)):
            with self.assertRaises(HTTPError) as cm:
                r("/api/fleet-crew", {"task": "TRAIN", "device": device})
            self.assertEqual(cm.exception.code, code)
        # 交接清单与研判随岗位交接写进 history
        hs = r("/api/event?id=" + ev)["history"]
        note = "【研判】同意会诊结论，按方案继续处置\n【交接清单】已完成 1；待办 2、3、4、5\n已断开水泵回路"
        r("/api/handoff", {"event": ev, "task": "TRAIN", "role": "应用核查", "actor": "qa", "note": note,
                           "revision": hs[-1]["id"]})
        last = r("/api/event?id=" + ev)["history"][-1]
        self.assertEqual((last["action"], last["note"]), ("岗位交接", note))

    def test_demo_fleet_devices(self):
        import fleet
        r = self.request
        cat = r("/api/fleet-devices")
        self.assertFalse(cat["custom"])
        self.assertEqual(len(cat["rows"]), len(fleet.DEVICES))
        rows = [dict(device="CAM-4F-01", kind="红外相机", label="四号舍 · 过道", loc="4-1-1", area="四号舍",
                     temp=58.0, hum=None, drift=False, offline=False),
                dict(device="DHT22-4F-01", kind="环境传感器", label="四号舍 · 东排", loc="4-1-2", area="四号舍",
                     temp=22.0, hum=60, drift=True, offline=False)]
        saved = r("/api/fleet-devices", {"rows": rows})
        self.assertTrue(saved["custom"])
        devs = {d["device"]: d for d in r("/api/fleet?task=TRAIN")["devices"]}
        self.assertEqual(set(devs), {"CAM-4F-01", "DHT22-4F-01"})
        self.assertEqual((devs["CAM-4F-01"]["temp"], devs["CAM-4F-01"]["state"]), (58.0, "告警"))  # 关掉波动 = 固定值
        out = r("/api/fleet-crew", {"task": "TRAIN", "device": "CAM-4F-01"})
        self.assertEqual((out["plan"]["code"], out["created"]), ("CAMERA_TEMP", True))
        for bad in ([], [dict(rows[0], kind="冰箱")], [rows[0], dict(rows[1], device="cam-4f-01")],
                    [dict(rows[0], temp="热")], [dict(rows[0], hum=120)], [dict(rows[0], device="a b")]):
            with self.assertRaises(HTTPError) as cm:
                r("/api/fleet-devices", {"rows": bad})
            self.assertEqual(cm.exception.code, 400)
        back = r("/api/fleet-devices", {"reset": True})
        self.assertEqual((back["custom"], len(back["rows"])), (False, len(fleet.DEVICES)))

    def test_ssh_host_trust_login_and_keys(self):
        try:
            import paramiko
        except ImportError:
            self.skipTest("optional SSH client not installed")
        import socket
        hostkey=paramiko.RSAKey.generate(2048)
        seen=[]
        class Peer(paramiko.ServerInterface):
            def check_auth_password(self,username,password):
                return paramiko.AUTH_SUCCESSFUL if (username,password)==("qa","fixture") else paramiko.AUTH_FAILED
            def check_channel_request(self,kind,chanid):
                return paramiko.OPEN_SUCCEEDED if kind=="session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED
            def check_channel_exec_request(self,chan,command):
                seen.append(b"teleop_twist_keyboard" in command)
                return True
        with socket.socket() as listener:
            listener.bind(("127.0.0.1",0))
            listener.listen()
            listener.settimeout(8)
            def serve():
                for _ in range(3):
                    sock,_addr=listener.accept()
                    with paramiko.Transport(sock) as transport:
                        transport.add_server_key(hostkey)
                        try:
                            transport.start_server(server=Peer())
                        except (paramiko.SSHException, OSError, EOFError):
                            # Fingerprint discovery intentionally closes before login.
                            continue
                        chan=transport.accept(5)
                        if chan is not None:
                            chan.settimeout(5)
                            chan.sendall(b"READY\n")
                            seen.append(chan.recv(8))
                            chan.sendall(b"STOP_KEY_SENT\n")
                            chan.recv(8)
            thread=threading.Thread(target=serve,daemon=True)
            thread.start()
            p=dict(devices.DEFAULT,host="127.0.0.1",ssh=listener.getsockname()[1],user="qa")
            with app.db() as c:
                data=dict(action="login",task="FIELD",password="fixture")
                fp=devices.drive(c,p,data)["fingerprint"]
                with self.assertRaisesRegex(ValueError,"登录被拒绝"):
                    devices.drive(c,p,dict(data,trust=fp,password="wrong"))
                result=devices.drive(c,p,dict(data,trust=fp))
                self.addCleanup(devices.close_session)
                self.assertEqual(c.execute("SELECT fingerprint FROM device_hostkeys").fetchone()[0],fp)
                req=dict(session=result["session"],task="FIELD")
                self.assertTrue(devices.drive(c,p,dict(req,action="forward"))["stopKeySent"])
                devices.drive(c,p,dict(req,action="disconnect"))
            thread.join(6)
            self.assertEqual(seen,[True,b"i\n"])


    def test_anomaly_plan_and_crew(self):
        r = self.request
        with patch.object(app.agent, "model_name", return_value=""):
            hit = r("/api/anomaly", dict(task="TRAIN", device="RMC-QA-01", metric="motor_temp",
                                         value=92.4, unit="℃", loc="1-2-1", actor="qa"))
            self.assertEqual(hit["plan"]["level"], "高")
            self.assertEqual(len(hit["plan"]["steps"]), 5)
            with self.assertRaises(HTTPError):
                r("/api/anomaly", dict(task="TRAIN", device="RMC-QA-01", metric="battery_v", value=48))
            talk = r("/api/crew", dict(task="TRAIN", event=hit["id"], actor="qa"))
            self.assertEqual(talk["talk"]["engine"], "rules")
            self.assertEqual([t["speaker"] for t in talk["turns"]],
                             ["dispatch", "measure", "hardware", "vision", "safety", "tool", "dispatch"])
            self.assertEqual(talk["turns"][-1]["kind"], "verdict")
            self.assertEqual(talk["turns"][-1]["payload"]["steps"], 5)
            self.assertEqual(len(talk["plan"]["steps"]), 5)
            again = r("/api/crew?task=TRAIN&event=" + hit["id"])
            self.assertEqual(again["talk"]["id"], talk["talk"]["id"])
            self.assertEqual(again["turns"][0]["speaker"], "dispatch")
            self.assertEqual(r("/api/state?task=TRAIN")["talks"][0]["event"], hit["id"])
            self.assertIn("多智能体会诊", [h["action"] for h in r("/api/event?id=" + hit["id"])["history"]])
            sheet = urlopen(self.base + "/api/plan?event=" + hit["id"] + "&format=md", timeout=10)
            self.assertTrue(sheet.headers.get("Content-Disposition", "").startswith("attachment"))
            self.assertIn(".md\"", sheet.headers.get("Content-Disposition", ""))
            text = sheet.read().decode("utf-8")
            self.assertIn("# 治理措施", text)
            self.assertIn("## 处理步骤", text)
            self.assertIn("| 5 |", text)
            csv_sheet = urlopen(self.base + "/api/plan?event=" + hit["id"] + "&format=csv", timeout=10)
            self.assertTrue(csv_sheet.headers.get("Content-Disposition", "").startswith("attachment"))
            self.assertIn("处置动作", csv_sheet.read().decode("utf-8-sig"))
            with self.assertRaises(HTTPError):
                urlopen(self.base + "/api/plan?event=DEMO-001", timeout=10)
            with self.assertRaises(HTTPError):
                r("/api/crew", dict(task="TRAIN", event="DEMO-001", actor="qa"))

    def test_demo_scripts(self):
        """数据演示编辑：保存一条话术 → 下次会诊用上（占位符替换）→ 恢复默认。"""
        r = self.request
        with patch.object(app.agent, "model_name", return_value=""):
            hit = r("/api/anomaly", dict(task="TRAIN", device="RMC-QA-02", metric="motor_temp",
                                        value=91.0, unit="C", loc="1-3-2", actor="qa"))
            rows = r("/api/scripts?task=TRAIN")["rows"]
            self.assertEqual([row["seq"] for row in rows], list(range(7)))
            saved = r("/api/scripts", dict(task="TRAIN", items=[dict(
                seq=5, title="方案工具", text="【模板】{device} 共 {steps} 步，首步归 {first_role}。")]))
            self.assertEqual(saved["saved"], 1)
            self.assertEqual(saved["rows"][5]["source"], "saved")
            talk = r("/api/crew", dict(task="TRAIN", event=hit["id"], actor="qa"))
            self.assertEqual(talk["turns"][5]["text"],
                             "【模板】RMC-QA-02 共 5 步，首步归 硬件检测。")
            self.assertEqual(talk["turns"][0]["speaker"], "dispatch")
            self.assertTrue(all(row["text"] for row in r("/api/scripts?task=TRAIN")["rows"]))
            back = r("/api/scripts", dict(task="TRAIN", reset=True))
            self.assertEqual(back["saved"], 0)
            with self.assertRaises(HTTPError):
                r("/api/scripts", dict(task="TRAIN", items=[dict(seq=9, text="x")]))

    def test_report_archive(self):
        """异常报告独立库：写主库的同时落一份自包含 SQLite，不依赖主库也能直接读。"""
        r = self.request
        with patch.object(app.agent, "model_name", return_value=""):
            hit = r("/api/anomaly", dict(task="TRAIN", device="RMC-QA-09", metric="motor_temp",
                                        value=91.2, unit="C", loc="1-2-2", actor="qa"))
        eid = hit["id"]
        listing = r("/api/reports?task=TRAIN")
        self.assertTrue(listing["file"].endswith("anomaly_reports.sqlite3"))
        self.assertIn(eid, [row["id"] for row in listing["rows"]])
        con = sqlite3.connect(listing["file"])
        try:
            level, total, steps, task = con.execute(
                "SELECT level,step_total,steps,task FROM anomaly_reports WHERE id=?", (eid,)).fetchone()
        finally:
            con.close()
        self.assertEqual((level, total, task), ("高", 5, "TRAIN"))
        self.assertEqual(json.loads(steps)[0]["role"], "硬件检测")
        with patch.object(app.agent, "model_name", return_value=""):
            talk_id = r("/api/crew", dict(task="TRAIN", event=eid, actor="qa"))["talk"]["id"]
        mine = [row for row in r("/api/reports?task=TRAIN")["rows"] if row["id"] == eid]
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["talk"], talk_id)
        with urlopen(self.base + "/api/reports.csv?task=TRAIN") as resp:
            self.assertIn("attachment", resp.headers["Content-Disposition"])
            self.assertIn("事件号", resp.read().decode("utf-8-sig"))

    def test_henhouse_collapse(self):
        """环境数据导致绝产：快照 → 分析表 → 治理方案 → 主库与独立库都要落盘。"""
        r = self.request
        values = {"hen_temp": 34.2, "hen_humidity": 88, "hen_nh3": 32,
                  "hen_light": 9, "hen_water": 12, "egg_rate": 6}
        with patch.object(app.agent, "model_name", return_value=""):
            hit = r("/api/henhouse", dict(task="TRAIN", device="HEN-QA-03", loc="3-2-1",
                                           actor="qa", values=values))
        plan = hit["plan"]
        self.assertEqual(plan["level"], "高")
        self.assertEqual(len(plan["analysis"]), 6)
        self.assertEqual(len(plan["steps"]), 5)
        self.assertIn("绝产", plan["verdict"])
        self.assertIn("绝产", plan["title"])
        span = [a for a in plan["analysis"] if a["metric"] == "hen_temp"][0]
        self.assertEqual(span["normal"], "18–25 ℃")
        self.assertTrue(span["status"].startswith("高于上限"))
        detail = r("/api/event?id=" + hit["id"])
        self.assertEqual(len(detail["plan"]["analysis"]), 6)
        self.assertEqual([h["action"] for h in detail["history"]],
                         ["环境快照接入", "生成治理方案"])
        con = sqlite3.connect(str(app.archive.path(app.DATA)))
        try:
            level, analysis = con.execute(
                "SELECT level,analysis FROM anomaly_reports WHERE id=?", (hit["id"],)).fetchone()
        finally:
            con.close()
        self.assertEqual(level, "高")
        self.assertEqual(len(json.loads(analysis)), 6)
        with urlopen(self.base + "/api/plan?event=" + hit["id"] + "&format=md") as resp:
            body = resp.read().decode("utf-8")
        self.assertIn("## 环境数据分析", body)
        self.assertIn("舍内温度", body)
        with patch.object(app.agent, "model_name", return_value=""):
            crew = r("/api/crew", dict(task="TRAIN", event=hit["id"], actor="qa"))
        turns = crew["turns"]
        self.assertEqual([t["speaker"] for t in turns],
                         ["dispatch", "measure", "hardware", "vision", "safety", "tool", "dispatch"])
        self.assertEqual(turns[-1]["kind"], "verdict")
        self.assertIn("绝产", turns[-1]["text"])
        self.assertIn("舍内温度", turns[1]["text"])
        self.assertIn("6 项", turns[0]["text"])
        self.assertEqual(turns[5]["payload"]["args"]["code"], "HENHOUSE_COLLAPSE")
        self.assertEqual(turns[5]["payload"]["args"]["event"], hit["id"])
        with self.assertRaises(HTTPError):
            r("/api/henhouse", dict(task="TRAIN", device="HEN-QA-04",
                                    values={"hen_temp": 22, "hen_nh3": 8, "egg_rate": 91}))

    def test_fleet_digest(self):
        """异常汇总：设备定位与模拟读数齐全，当前任务里的真实告警按笼位挂到设备上。"""
        r = self.request
        data = r("/api/fleet?task=TRAIN")
        self.assertEqual(len(data["devices"]), len(app.fleet.DEVICES))
        self.assertEqual(data["stats"]["total"], len(app.fleet.DEVICES))
        self.assertEqual(data["stats"]["limit"], app.fleet.ALARM_TEMP)
        for d in data["devices"]:
            self.assertTrue(d["device"] and d["loc"] and d["label"] and d["area"])
            self.assertGreaterEqual(d["temp"], 10.0)
            self.assertLessEqual(d["temp"], 60.0)
            self.assertGreaterEqual(d["limit"], 20.0)
        self.assertTrue([d for d in data["devices"] if d["state"] == "离线"])
        self.assertEqual({a["area"] for a in data["areas"]}, {"一号舍", "二号舍", "三号舍"})
        with patch.object(app.agent, "model_name", return_value=""):
            hit = r("/api/anomaly", dict(task="TRAIN", device="RMC-QA-07", metric="motor_temp",
                                         value=90.4, unit="C", loc="2-2-1", actor="qa"))
        again = r("/api/fleet?task=TRAIN")
        row = [d for d in again["devices"] if d["loc"] == "2-2-1"][0]
        self.assertEqual(row["event"], hit["id"])
        self.assertEqual(row["event_level"], hit["plan"]["level"])
        self.assertGreaterEqual(again["stats"]["pending"], 1)
        other = r("/api/fleet?task=FIELD")
        self.assertEqual(other["stats"]["pending"], 0)

    def test_live_stream_guards(self):
        with self.assertRaises(HTTPError) as cm:
            self.request("/api/live?side=middle")
        self.assertEqual(cm.exception.code, 400)
        with self.assertRaises(HTTPError) as cm:
            self.request("/api/live?side=left", headers={"X-Workstation": "x"})
        self.assertEqual(cm.exception.code, 403)
        with self.assertRaises(HTTPError) as cm:
            self.request("/api/live?side=left", headers={"Origin": "http://other.example"})
        self.assertEqual(cm.exception.code, 403)

    def test_vision_lab(self):
        """视觉检测页：模型信息、图片识别、演示上传不改权重、坏模型被拒。"""
        import base64
        import io as _io
        import os

        from PIL import Image

        r = self.request
        info = r("/api/vision")
        self.assertGreater(info["model_limit"], 0)
        self.assertIn("model", info)
        self.assertIsInstance(info["classes"], list)

        buf = _io.BytesIO()
        Image.new("RGB", (96, 72), (118, 140, 92)).save(buf, "PNG")
        image = base64.b64encode(buf.getvalue()).decode("ascii")

        model = app.ROOT.parent / "摄像头测试" / "best.onnx"
        self.assertTrue(model.is_file(), "随包 ONNX 权重缺失")
        with patch.dict(os.environ, {"LINGMU_MODEL": str(model)}):
            before = r("/api/vision")["model"]["sha"]
            got = r("/api/vision-detect", {"image": image, "name": "shot.png", "source": "upload"})
            self.assertEqual(got["engine"], "onnxruntime")
            self.assertIsInstance(got["boxes"], list)
            self.assertGreaterEqual(got["elapsed_ms"], 0)
            self.assertEqual(got["name"], "shot.png")
            with self.assertRaises(HTTPError) as bad:
                r("/api/vision-detect", {"image": "not-base64!!"})
            self.assertEqual(bad.exception.code, 400)

            mock = r("/api/vision-model?name=demo-model.onnx&mock=1", b"not really a model")
            self.assertTrue(mock["mock"])
            self.assertEqual(mock["name"], "demo-model.onnx")
            after = r("/api/vision")
            self.assertEqual(after["model"]["sha"], before)
            self.assertEqual(after["mock"]["name"], "demo-model.onnx")

            with self.assertRaises(HTTPError) as broken:
                r("/api/vision-model?name=broken.onnx", b"not an onnx graph")
            self.assertEqual(broken.exception.code, 400)
            self.assertEqual(list((app.DATA / "models").glob("*.onnx")), [], "加载失败的权重不能留在磁盘上")

if __name__ == "__main__":
    unittest.main()


class ApiDocs(unittest.TestCase):
    """接口文档（/apidocs + /api/openapi.json）必须和 server.py 的真实路由对得上。"""
    setUp, request = Workstation.setUp, Workstation.request      # 只借启动与请求，不重跑 Workstation 的用例

    def routes_in_source(self):
        import re
        src = (app.ROOT / "server.py").read_text(encoding="utf-8")
        found = set(re.findall(r'"/api/([a-z0-9.\-]+)"', src))
        found |= set(re.findall(r'route == "([a-z\-]+)"', src))
        for group in re.findall(r'route (?:not )?in \(([^)]*)\)', src):
            found |= set(re.findall(r'"([a-z\-]+)"', group))
        return found

    def test_catalog_matches_server_routes(self):
        import apidoc
        real, documented = self.routes_in_source(), apidoc.names()
        self.assertEqual(real - documented, set(), "server.py 里有接口没写进 apidoc.py")
        self.assertEqual(documented - real, set(), "apidoc.py 里写了 server.py 没有的接口")

    def test_openapi_document(self):
        spec = self.request("/api/openapi.json")
        self.assertEqual(spec["openapi"], "3.0.3")
        self.assertEqual(spec["servers"][0]["url"], self.base)
        tags = {t["name"] for t in spec["tags"]}
        seen = set()
        for path, item in spec["paths"].items():
            for method, op in item.items():
                self.assertIn(method, ("get", "post"))
                self.assertTrue(op["summary"], path)
                self.assertIn(op["tags"][0], tags)
                self.assertIn("200", op["responses"])
                self.assertNotIn(op["operationId"], seen)
                seen.add(op["operationId"])
                if method == "post":
                    self.assertIn("X-Workstation", [p["name"] for p in op["parameters"]], path)
                    body = op["requestBody"]["content"]
                    if "application/json" in body:      # 预填的请求体至少要带齐必填字段
                        need = body["application/json"]["schema"].get("required", [])
                        if not (op.get("x-danger") or op.get("x-config") or op.get("x-image")):
                            self.assertEqual([k for k in need if k not in body["application/json"]["example"]], [], path)
        # 会让实体设备动起来的三个接口必须带标记，文档页靠它禁用在线调用
        for name in ("lift", "drive", "robot"):
            self.assertTrue(spec["paths"]["/api/" + name]["post"].get("x-danger"), name)
        self.assertEqual(spec["x-mqtt"]["subscribe"], "lingmu/telemetry/+")

    def test_page_assets_are_served(self):
        for path, needle in (("/apidocs", b"/apidocs.js"), ("/apidocs.css", b".op-head"), ("/apidocs.js", b"/api/openapi.json")):
            self.assertIn(needle, self.request(path), path)

    def test_documented_get_endpoints_answer(self):
        # 清单里不带必填参数的 JSON 型 GET 接口都应该能直接调通，免得文档页「试一试」一点就 404
        spec = self.request("/api/openapi.json")
        for path, item in spec["paths"].items():
            op = item.get("get")
            if not op or any(op.get(k) for k in ("x-stream", "x-page", "x-download")) or "{" in path:
                continue
            query = "&".join(f'{p["name"]}={p["example"]}' for p in op.get("parameters", [])
                             if p["in"] == "query" and p["required"] and "example" in p)
            if path in ("/api/event", "/api/plan"):     # 需要真实存在的线索号，由别的用例覆盖
                continue
            self.request(path + ("?" + query if query else ""))
