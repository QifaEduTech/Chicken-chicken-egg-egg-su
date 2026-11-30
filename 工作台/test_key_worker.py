"""Linux PTY test with a local stand-in, no ROS or robot connections."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(os.name == "posix", "Linux PTY worker")
class RemoteWorker(unittest.TestCase):
    def test_pulse_and_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            stub = Path(tmp, "rosrun")
            stub.write_text("""#!/usr/bin/env python3
import os,sys,tty
tty.setraw(0)
print('currently: speed 0.5 turn 1.0',flush=True)
with open(os.environ['KEY_LOG'],'wb',buffering=0) as f:
    while True:
        k=os.read(0,1)
        f.write(k)
        if k==b'z': print('currently: speed 0.05 turn 0.12',flush=True)
""")
            stub.chmod(0o700)
            log = Path(tmp,"keys")
            cmd = [sys.executable,"-u",str(Path(__file__).with_name("remote_keys.py"))]
            r = subprocess.run(cmd,input=b"i\n",stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=12,
                               env=dict(os.environ,PATH=tmp+":"+os.environ["PATH"],KEY_LOG=str(log)))
            self.assertEqual(r.stdout.splitlines(),[b"READY",b"STOP_KEY_SENT"],r.stderr)
            self.assertTrue(log.read_bytes().startswith(b"zik"))
