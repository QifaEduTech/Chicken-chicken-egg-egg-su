"""Static-image inference regression using the packaged best.onnx weights."""
import json
import os
from pathlib import Path
import tempfile
import unittest

import server


ROOT = Path(__file__).resolve().parent.parent
MODEL = ROOT / "摄像头测试" / "best.onnx"


class Vision(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        server.DATA = Path(self.temp.name)
        server.init()
        os.environ["LINGMU_MODEL"] = str(MODEL)
        os.environ["LINGMU_OLLAMA_MODEL"] = "off"

    def test_packaged_onnx_produces_traceable_boxes(self):
        try:
            import numpy  # noqa: F401
            import onnxruntime  # noqa: F401
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("optional inference runtime not installed")
        with server.db() as c:
            payload = server.infer(c, "DEMO-001", "qa")
        self.assertEqual(payload["engine"], "onnxruntime")
        self.assertEqual(payload["asset"], "S-png-1")
        self.assertEqual(len(payload["sha256"]), 64)
        self.assertIsInstance(payload["boxes"], list)
        for box in payload["boxes"]:
            self.assertIn(box["label"], ("黄嘴鸡", "鸡冠萎缩"))
            self.assertGreaterEqual(box["confidence"], 0.25)
            self.assertEqual(len(box["xyxyn"]), 4)
            self.assertTrue(all(0 <= v <= 1 for v in box["xyxyn"]))
            self.assertLess(box["xyxyn"][0], box["xyxyn"][2])
            self.assertLess(box["xyxyn"][1], box["xyxyn"][3])
        with server.db() as c:
            last = c.execute("SELECT action,payload FROM history WHERE event='DEMO-001' ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(last["action"], "本地模型推理")
        self.assertEqual(json.loads(last["payload"])["engine"], "onnxruntime")

    def test_missing_weights_is_reported(self):
        os.environ["LINGMU_MODEL"] = str(Path(self.temp.name) / "absent.onnx")
        with server.db() as c:
            with self.assertRaisesRegex(ValueError, "未配置本地 ONNX"):
                server.infer(c, "DEMO-001", "qa")


class Cull(unittest.TestCase):
    """绝产鸡两阶段判定：随包权重 models/comb_beak.onnx + 随包样片 models/样片/。"""

    SAMPLES = Path(__file__).resolve().parent / "models" / "样片"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        server.DATA = Path(self.temp.name)
        server.init()
        os.environ["LINGMU_OLLAMA_MODEL"] = "off"
        os.environ.pop("LINGMU_CULL_MODEL", None)

    def need_runtime(self):
        try:
            import cv2  # noqa: F401
            import numpy  # noqa: F401
            import onnxruntime  # noqa: F401
        except ImportError:
            self.skipTest("optional inference runtime not installed")

    def detect(self, name, **extra):
        import base64
        image = base64.b64encode((self.SAMPLES / name).read_bytes()).decode()
        with server.db() as c:
            return server.change(c, "cull-detect", {"image": image, "name": name, **extra})

    def test_packaged_samples_match_original_script(self):
        self.need_runtime()
        normal = self.detect("709_原图.jpg")
        self.assertEqual((normal["verdict"], normal["cull"], normal["reasons"]), ("正常鸡", False, []))
        both = self.detect("709_冠肉白+喙深.jpg")
        self.assertEqual((both["verdict"], both["cull"]), ("绝产鸡", True))
        self.assertEqual(both["reasons"], ["冠肉白", "喙深"])
        self.assertTrue(both["comb"]["pale"] and both["beak"]["dark"])
        for part in (both["comb"], both["beak"]):
            self.assertGreaterEqual(part["confidence"], 0.25)
            self.assertTrue(all(0 <= v <= 1 for v in part["xyxyn"]))
            self.assertEqual(len(part["lab"]), 3)
        self.assertEqual(both["engine"], "onnxruntime")
        self.assertEqual(both["model"]["name"], "comb_beak.onnx")

    def test_rule_any_versus_both(self):
        self.need_runtime()
        self.assertEqual(self.detect("734_仅喙深.jpg")["verdict"], "绝产鸡")              # 默认口径：任一命中
        strict = self.detect("734_仅喙深.jpg", rule="both")
        self.assertEqual((strict["verdict"], strict["reasons"]), ("正常鸡", ["喙深"]))  # 严格口径：两项都要命中
        self.assertEqual(self.detect("734_冠肉白+喙深.jpg", rule="both")["verdict"], "绝产鸡")

    def test_thresholds_move_the_verdict_and_are_clamped(self):
        self.need_runtime()
        # 原图喙 L* 约 162：把判深线抬到 200，就会被判“喙深”
        raised = self.detect("709_原图.jpg", thresholds={"beak_L": 200})
        self.assertEqual((raised["verdict"], raised["reasons"]), ("绝产鸡", ["喙深"]))
        clamped = self.detect("709_原图.jpg", thresholds={"beak_L": 9999, "comb_a": -5})
        self.assertEqual((clamped["thresholds"]["beak_L"], clamped["thresholds"]["comb_a"]), (240.0, 128.0))
        with self.assertRaisesRegex(ValueError, "判定口径"):
            self.detect("709_原图.jpg", rule="maybe")
        with self.assertRaisesRegex(ValueError, "阈值必须是数字"):
            self.detect("709_原图.jpg", thresholds={"comb_a": "abc"})

    def test_judgement_is_not_evidence(self):
        self.need_runtime()
        with server.db() as c:
            before = c.execute("SELECT COUNT(*) FROM history").fetchone()[0]
        self.detect("709_冠肉白.jpg")
        with server.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM history").fetchone()[0], before)

    def test_colour_stage_without_model(self):
        try:
            import numpy as np
            import cv2  # noqa: F401
        except ImportError:
            self.skipTest("optional inference runtime not installed")
        import cull
        img = np.zeros((200, 200, 3), np.uint8)
        img[20:80, 20:80] = (190, 190, 215)      # BGR：偏白的冠
        img[120:180, 20:80] = (40, 60, 70)       # 深色的喙
        boxes = [{"label": "comb", "confidence": 0.9, "xyxyn": [0.1, 0.1, 0.4, 0.4]},
                 {"label": "beak", "confidence": 0.8, "xyxyn": [0.1, 0.6, 0.4, 0.9]},
                 {"label": "comb", "confidence": 0.3, "xyxyn": [0.6, 0.6, 0.9, 0.9]}]
        out = cull.judge(img, boxes)
        self.assertEqual((out["verdict"], out["reasons"]), ("绝产鸡", ["冠肉白", "喙深"]))
        self.assertEqual(out["comb"]["confidence"], 0.9)                 # 取置信度最高的那个冠
        empty = cull.judge(img, [])
        self.assertEqual((empty["verdict"], empty["cull"], empty["chicken"]), ("未检出鸡冠/喙", None, None))

    def test_low_confidence_parts_do_not_vote(self):
        """远景画面里的低置信度误检（把白色鸡身当成发白的冠）不能触发绝产。"""
        try:
            import numpy as np
            import cv2  # noqa: F401
        except ImportError:
            self.skipTest("optional inference runtime not installed")
        import cull
        img = np.full((200, 200, 3), (200, 200, 220), np.uint8)             # 整张偏白
        weak = [{"label": "comb", "confidence": 0.42, "xyxyn": [0.1, 0.1, 0.4, 0.4]},
                {"label": "comb", "confidence": 0.30, "xyxyn": [0.5, 0.5, 0.8, 0.8]}]
        out = cull.judge(img, weak, cull.thresholds())
        self.assertEqual((out["verdict"], out["cull"], out["ignored"]), ("未检出鸡冠/喙", None, 2))
        loose = cull.judge(img, weak, cull.thresholds({"min_conf": 0.4}))   # 门槛放到 0.4，0.42 那个就参与了
        self.assertEqual((loose["verdict"], loose["reasons"], loose["ignored"]), ("绝产鸡", ["冠肉白"], 1))
        self.assertEqual(cull.thresholds({"min_conf": 0.01})["min_conf"], 0.25)
        self.assertEqual(cull.thresholds({"min_conf": 5})["min_conf"], 0.95)

    def test_vision_endpoint_reports_cull_model(self):
        import cull
        info = cull.describe(server.ROOT)
        self.assertEqual(info["name"], "comb_beak.onnx")
        self.assertEqual(info["classes"], ["鸡冠", "鸡喙"])
        self.assertEqual(info["defaults"], {"comb_a": 148.0, "comb_L": 120.0, "beak_L": 135.0, "min_conf": 0.5})


if __name__ == "__main__":
    unittest.main()