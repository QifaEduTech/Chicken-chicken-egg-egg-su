from pathlib import Path
import os
import runpy
_dll_directory = os.add_dll_directory(str(Path(__file__).resolve().parent / "python" / "DLLs"))
runpy.run_path(str(Path(__file__).resolve().parent / "摄像头测试" / "camera_test.py"), run_name="__main__")
