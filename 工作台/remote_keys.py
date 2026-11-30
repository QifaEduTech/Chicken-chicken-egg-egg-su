"""Executed over SSH on the robot with its existing ROS environment. Python 3.6+."""
import os
import pty
import re
import select
import signal
import subprocess
import sys
import time


def main():
    master, slave = pty.openpty()
    proc = subprocess.Popen(["rosrun", "teleop_twist_keyboard", "teleop_twist_keyboard.py",
                             "_speed:=0.05", "_turn:=0.12", "_key_timeout:=0.25", "_repeat_rate:=0"],
                            stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
                            env=dict(os.environ, PYTHONUNBUFFERED="1"))
    os.close(slave)
    try:
        buf = b""
        end = time.monotonic() + 9
        while time.monotonic() < end and proc.poll() is None:
            if not select.select([master], [], [], .15)[0]:
                continue
            buf = (buf + os.read(master, 4096))[-8192:]
            speed = re.search(rb"currently:\s*speed\s+([\d.]+)\s+turn\s+([\d.]+)\s*[\r\n]", buf)
            if speed:
                if 0 < float(speed[1]) <= .051 and 0 < float(speed[2]) <= .121:
                    break
                # Older firmware ignores private speed parameters. Confirm each reduction.
                os.write(master, b"z")
                buf = b""
        else:
            return
        print("READY", flush=True)
        while proc.poll() is None and select.select([sys.stdin], [], [], 60)[0]:
            key = sys.stdin.buffer.readline(4)
            if key not in (b"i\n", b",\n", b"j\n", b"l\n", b"k\n"):
                return
            if key != b"k\n":
                os.write(master, key[:1])
                time.sleep(.20)
            os.write(master, b"k")
            print("STOP_KEY_SENT", flush=True)
    finally:
        try:
            os.write(master, b"k")
            time.sleep(.04)
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGINT)
        finally:
            os.close(master)


if __name__ == "__main__":
    main()
