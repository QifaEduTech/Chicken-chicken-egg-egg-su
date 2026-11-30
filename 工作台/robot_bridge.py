"""Optional ROS 1 robot-side bridge. Does not start when the workstation starts."""
import argparse
import hmac
import json
import os
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Motion:
    def __init__(self, publish, connected, clock=time.monotonic):
        self.publish, self.connected, self.clock = publish, connected, clock
        self.lock = threading.Lock()
        self.enabled_until = self.end = self.token_end = 0
        self.token = ""
        self.direction = (0, 0)

    def interlock(self, enabled):
        with self.lock:
            if self.clock() >= self.enabled_until:
                self.token = ""
                if self.end:
                    self.stop()
            self.enabled_until = self.clock()+0.4 if enabled else 0
            if not enabled:
                self.token = ""
                if self.end:
                    self.stop()

    def stop(self):
        self.end, self.token = 0, ""
        self.publish(0, 0)

    def ready(self):
        return self.clock() < self.enabled_until and self.connected()

    def request(self, action, token=""):
        with self.lock:
            if action == "stop":
                self.stop()
                return {"accepted": True}
            if action == "status":
                return {"ready": self.ready(), "active": self.clock() < self.end}
            if not self.ready():
                raise ValueError("现场使能无效或底盘未订阅")
            if action == "arm" and self.clock() >= self.end:
                self.token, self.token_end = secrets.token_urlsafe(24), self.clock()+6
                return {"token": self.token}
            moves = {"forward": (.05, 0), "back": (-.05, 0), "left": (0, .12), "right": (0, -.12)}
            if action not in moves or not self.token or self.token != token or self.clock() >= self.token_end:
                raise ValueError("点动授权失效，请重新使能")
            self.token, self.end, self.direction = "", self.clock()+0.22, moves[action]
            self.publish(*self.direction)
            return {"accepted": True}

    def tick(self):
        with self.lock:
            if self.end:
                if self.clock() < self.end and self.ready():
                    self.publish(*self.direction)
                else:
                    self.stop()


def serve():
    p = argparse.ArgumentParser()
    p.add_argument("--velocity-topic", required=True)
    p.add_argument("--interlock-topic", required=True)
    args = p.parse_args()
    key = os.environ.get("LINGMU_ROBOT_KEY", "")
    if len(key) < 24:
        p.error("Set LINGMU_ROBOT_KEY (at least 24 characters)")
    import rospy
    from geometry_msgs.msg import Twist
    from std_msgs.msg import Bool
    rospy.init_node("lingmu_inspection_bridge")
    pub = rospy.Publisher(args.velocity_topic, Twist, queue_size=1)

    def publish(x, z):
        msg = Twist()
        msg.linear.x, msg.angular.z = x, z
        pub.publish(msg)

    gate = Motion(publish, lambda: pub.get_num_connections() > 0)
    def enable(msg):
        gate.interlock(msg.data and msg._connection_header.get("latching") != "1")
    rospy.Subscriber(args.interlock_topic, Bool, enable, queue_size=1)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            try:
                if self.path != "/control" or not hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer "+key):
                    self.send_error(403)
                    return
                n = int(self.headers.get("Content-Length", 0))
                if not 0 < n < 1024:
                    raise ValueError("请求无效")
                d = json.loads(self.rfile.read(n))
                result, status = gate.request(d["action"], d.get("token")), 200
            except (KeyError, TypeError, ValueError) as exc:
                result, status = {"error": str(exc)}, 400
            data = json.dumps(result).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
    with ThreadingHTTPServer(("127.0.0.1", 18771), Handler) as http:
        threading.Thread(target=http.serve_forever, daemon=True).start()
        try:
            while not rospy.is_shutdown():
                gate.tick()
                time.sleep(.025)
        finally:
            gate.request("stop")
            http.shutdown()


if __name__ == "__main__":
    serve()
