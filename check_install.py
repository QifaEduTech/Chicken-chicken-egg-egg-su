from pathlib import Path
import subprocess
import sys
root = Path(__file__).resolve().parent
raise SystemExit(subprocess.call([sys.executable, "-B", "-m", "unittest", "-q",
    "test_workstation", "test_mqtt", "test_vision"], cwd=root / "工作台"))
