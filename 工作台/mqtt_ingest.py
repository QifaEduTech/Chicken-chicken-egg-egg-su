"""Optional MQTT subscriber using the workstation's existing intake transaction."""
import json
import logging
import os
import threading
import uuid
from datetime import datetime


class MQTTIngest:
    def __init__(self, host, port, ingest):
        import paho.mqtt.client as mqtt
        self.ingest = ingest
        self.lock = threading.Lock()
        self.state = dict(enabled=True, connected=False, host=host, port=port,
                          topic="lingmu/telemetry/+", received=0, rejected=0,
                          last_event="", last_received="", error="")
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                  client_id=os.getenv("LINGMU_MQTT_CLIENT_ID") or "lingmu-workstation-" + uuid.uuid4().hex[:8],
                                  clean_session=True, manual_ack=True)
        if os.getenv("LINGMU_MQTT_USERNAME"):
            self.client.username_pw_set(os.environ["LINGMU_MQTT_USERNAME"], os.getenv("LINGMU_MQTT_PASSWORD"))
        if os.getenv("LINGMU_MQTT_TLS") == "1":
            self.client.tls_set()
        self.client.on_connect = self.on_connect
        self.client.on_disconnect = self.on_disconnect
        self.client.on_message = self.on_message
        self.client.reconnect_delay_set(1, 15)
        self.client.connect_async(host, port, keepalive=30)
        self.client.loop_start()

    def snapshot(self):
        with self.lock:
            return dict(self.state)

    def on_connect(self, client, userdata, flags, reason, properties):
        with self.lock:
            self.state.update(connected=not reason.is_failure, error=str(reason) if reason.is_failure else "")
        if not reason.is_failure:
            client.subscribe("lingmu/telemetry/+", qos=1)

    def on_disconnect(self, client, userdata, flags, reason, properties):
        with self.lock:
            self.state["connected"] = False

    def on_message(self, client, userdata, message):
        try:
            if message.retain:
                raise ValueError("采集上报须关闭 retain，历史保留消息不自动建档")
            if len(message.payload) > 20000:
                raise ValueError("MQTT 报文超过 20 KB")
            data = json.loads(message.payload)
            if not isinstance(data, dict) or not isinstance(data.get("packet"), dict):
                raise ValueError("需要包含 packet 的 JSON 对象")
            if message.topic != "lingmu/telemetry/" + str(data["packet"].get("device", "")):
                raise ValueError("主题设备编号与报文 device 不一致")
            result = self.ingest(data, message.topic)
        except (ValueError, TypeError, KeyError, LookupError) as exc:
            with self.lock:
                self.state["rejected"] += 1
                self.state["error"] = str(exc)
            logging.warning("MQTT rejected: %s", exc)
            client.ack(message.mid, message.qos)
            return
        except Exception:
            # Leave QoS 1 unacknowledged so the broker can redeliver on reconnect.
            logging.exception("MQTT intake failed; message not acknowledged")
            with self.lock:
                self.state["error"] = "入库失败，报文未确认。请检查日志并重连后重投。"
            return
        with self.lock:
            self.state["received"] += 1
            self.state.update(last_event=result["id"], last_received=datetime.now().astimezone().isoformat(), error="")
        client.ack(message.mid, message.qos)

    def close(self):
        self.client.disconnect()
        self.client.loop_stop()
