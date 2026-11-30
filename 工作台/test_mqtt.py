"""Real loopback broker integration with an isolated workstation database."""
import json
from contextlib import closing
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.request import Request, urlopen

from paho.mqtt.publish import single

ROOT = Path(__file__).resolve().parent


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for(check):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        try:
            result = check()
            if result:
                return result
        except OSError:
            pass
        time.sleep(0.1)
    raise AssertionError("Timed out waiting for local service")


class MQTTIntegration(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.port = free_port()
        self.http = free_port()
        env = dict(os.environ, LINGMU_DATA=self.temp.name, LINGMU_MQTT_HOST="127.0.0.1",
                   LINGMU_MQTT_PORT=str(self.port), LINGMU_OLLAMA_MODEL="off",
                   LINGMU_MQTT_CLIENT_ID="lingmu-test-" + str(self.port), PYTHONUTF8="1")
        for name, port in (("mqtt_broker", self.port), ("server", self.http)):
            log = open(Path(self.temp.name) / (name + ".log"), "w", encoding="utf-8")
            self.addCleanup(log.close)
            proc = subprocess.Popen([sys.executable, "-B", str(ROOT / (name + ".py")), "--port", str(port)],
                                    env=env, stdout=log, stderr=log)
            self.addCleanup(self.stop, proc)
        wait_for(lambda: self.request("/api/mqtt")["connected"])
        # The connected callback precedes the SUBACK by one network iteration.
        time.sleep(0.3)

    @staticmethod
    def stop(proc):
        proc.terminate()
        proc.wait(timeout=10)

    def request(self, path, data=None):
        req = Request(f"http://127.0.0.1:{self.http}" + path,
                      data=json.dumps(data).encode() if data is not None else None,
                      headers={"X-Workstation": "local"})
        with urlopen(req, timeout=5) as response:
            return json.load(response)

    def publish(self, data, device="qa-sensor"):
        single("lingmu/telemetry/" + device, json.dumps(data), qos=1,
               hostname="127.0.0.1", port=self.port, retain=False)

    def test_publish_deduplicate_reject_report_and_persist(self):
        packet = dict(device="qa-sensor", sample="001", captured="2026-11-26T10:00:00+08:00",
                      metric="temperature", value=25.3, unit="C", status="test", version="qa")
        data = dict(task="FIELD", actor="MQTT test", loc="bench", title="Test reading", packet=packet)
        self.publish(data)
        wait_for(lambda: self.request("/api/mqtt")["received"] == 1)
        self.publish(data)
        wait_for(lambda: self.request("/api/mqtt")["received"] == 2)
        state = self.request("/api/state?task=FIELD")
        self.assertEqual(len(state["events"]), 1)
        eid = state["events"][0]["id"]
        record = self.request("/api/event?id=" + eid)
        self.assertEqual(len(record["telemetry"]), 1)
        self.assertEqual(json.loads(record["telemetry"][0]["raw"]), packet)
        for bad, device in ((dict(data, packet=dict(packet, value=99)), "qa-sensor"),
                            (dict(data, packet=dict(packet, sample="002", captured=42)), "qa-sensor"),
                            (data, "other-device")):
            self.publish(bad, device)
        wait_for(lambda: self.request("/api/mqtt")["rejected"] == 3)
        self.assertEqual(len(self.request("/api/state?task=FIELD")["events"]), 1)
        report = self.request("/api/agent-run", dict(task="FIELD", mode="report"))
        self.assertEqual(report["total"], 1)
        self.assertEqual(report["records"][0]["id"], eid)
        self.assertEqual(self.request("/api/readings?task=FIELD")[0]["event"], eid)
        self.assertEqual(len(self.request("/api/export?task=FIELD&format=json")["cases"]), 1)
        import sqlite3
        with closing(sqlite3.connect(Path(self.temp.name) / "inspection.sqlite3")) as con:
            self.assertEqual(con.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(con.execute("SELECT count(*) FROM telemetry").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
