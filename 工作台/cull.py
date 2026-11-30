"""绝产鸡两阶段判定：先检测鸡冠 / 鸡喙，再按框内颜色下结论。

移植自《模型》包的 tools/demo_two_stage.py（原脚本依赖 ultralytics + torch，这里只用
onnxruntime / numpy / opencv，与工作台其余推理同一套运行时）。

- 第一阶段（检测）由 server.ort_boxes() 完成，权重是 models/comb_beak.onnx（2 类：comb、beak）。
- 第二阶段（本文件）：取冠、喙各自置信度最高的框，向内缩 12% 后求 LAB 中位数：
    冠  a* < comb_a 且 L* > comb_L  →  冠肉白
    喙  L* < beak_L                →  喙深
  LAB 用 OpenCV 的 8 位刻度（L 0–255，a/b 以 128 为中性），阈值与原脚本一致。
- 结论口径 RULE：
    "any"  冠肉白 或 喙深 任一命中即判绝产（原脚本当前代码的口径，默认）
    "both" 两项同时命中才判绝产（原《使用说明.md》写的口径）

- 置信度门槛 min_conf（默认 0.5）：低于它的冠 / 喙检测不参与判定。原脚本用的是检测器自带的 0.25，
  但远景画面里会把白色鸡身当成“发白的鸡冠”（实测置信度 0.26–0.64）而误报绝产；近距离样片都在 0.96 以上。

判定结果只作候选线索，不写 history；阈值是在样片灯光下标定的，换灯光要先看读数再调。
"""
import os
from pathlib import Path

NAMES = ("comb", "beak")                      # 与权重的类别顺序一致，别改顺序
LABELS = {"comb": "鸡冠", "beak": "鸡喙"}
DEFAULTS = {"comb_a": 148.0, "comb_L": 120.0, "beak_L": 135.0, "min_conf": 0.5}
LIMITS = {"comb_a": (128.0, 190.0), "beak_L": (40.0, 240.0),      # 这两项与原脚本键盘调节的上下限一致
          "min_conf": (0.25, 0.95)}                                # 下限就是检测阶段的 0.25，再低没有意义
RULES = ("any", "both")
DEFAULT_RULE = "any"
INSET = 0.12
MODEL_FILE = "comb_beak.onnx"


def model_path(root):
    """权重位置：LINGMU_CULL_MODEL 优先，否则用随包的 工作台/models/comb_beak.onnx。"""
    env = os.environ.get("LINGMU_CULL_MODEL", "")
    if env and Path(env).is_file() and Path(env).suffix.lower() == ".onnx":
        return Path(env).resolve()
    p = Path(root) / "models" / MODEL_FILE
    return p if p.is_file() else None


def thresholds(raw=None):
    """把请求里的阈值收进合法范围；没给或给错就用默认值。"""
    out = dict(DEFAULTS)
    for key, (lo, hi) in LIMITS.items():
        v = (raw or {}).get(key)
        if v in (None, ""):
            continue
        try:
            v = float(v)
        except (TypeError, ValueError) as exc:
            raise ValueError("阈值必须是数字") from exc
        if v != v:
            raise ValueError("阈值必须是数字")
        out[key] = min(hi, max(lo, v))
    return out


def rule_of(raw=None):
    r = (raw or DEFAULT_RULE)
    if r not in RULES:
        raise ValueError("判定口径只能是 any 或 both")
    return r


def decode(blob):
    """图像字节 → BGR 数组。与原脚本一样用 cv2.imdecode，检测和取色用同一份像素。"""
    import cv2
    import numpy as np
    img = cv2.imdecode(np.frombuffer(blob, np.uint8), cv2.IMREAD_COLOR)
    if img is None or img.size == 0:
        raise ValueError("图像无法解码，请换一张图片")
    return img


def to_pil(img):
    import cv2
    from PIL import Image
    return Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))


def med_lab(img, box, inset=INSET):
    """框（像素坐标）向内缩 inset 后的 LAB 中位数。"""
    import cv2
    import numpy as np
    x1, y1, x2, y2 = [int(v) for v in box]
    w, h = x2 - x1, y2 - y1
    x1 += int(w * inset); x2 -= int(w * inset); y1 += int(h * inset); y2 -= int(h * inset)
    x1 = max(0, x1); y1 = max(0, y1); x2 = max(x1 + 2, x2); y2 = max(y1 + 2, y2)
    roi = img[y1:y2, x1:x2]
    if roi.size == 0:
        return None
    return [float(v) for v in np.median(cv2.cvtColor(roi, cv2.COLOR_BGR2LAB).reshape(-1, 3), axis=0)]


def _best(boxes, name, floor=0.0):
    hits = [b for b in boxes if b.get("label") == name and b["confidence"] >= floor]
    return max(hits, key=lambda b: b["confidence"]) if hits else None


def _pixels(xyxyn, w, h):
    return [xyxyn[0] * w, xyxyn[1] * h, xyxyn[2] * w, xyxyn[3] * h]


def _chicken(parts, w, h):
    """由冠、喙的框向外扩出一个“这只鸡”的框，只为画面标注用（比例与原脚本相同）。"""
    if not parts:
        return None
    x1 = min(p[0] for p in parts); y1 = min(p[1] for p in parts)
    x2 = max(p[2] for p in parts); y2 = max(p[3] for p in parts)
    bw, bh = max(1.0, x2 - x1), max(1.0, y2 - y1)
    left, right = max(0.0, x1 - 0.8 * bw), min(w - 1.0, x2 + 0.8 * bw)
    top, bottom = max(0.0, y1 - 0.4 * bh), min(h - 1.0, y2 + 2.2 * bh)
    return [round(left / w, 6), round(top / h, 6), round(right / w, 6), round(bottom / h, 6)]


def judge(img, boxes, th=None, rule=None):
    """img 是 BGR 数组，boxes 是 server.ort_boxes() 的输出（label 为 comb / beak）。"""
    th = th or dict(DEFAULTS)
    rule = rule or DEFAULT_RULE
    h, w = img.shape[:2]
    floor = float(th.get("min_conf", DEFAULTS["min_conf"]))
    comb, beak = _best(boxes, "comb", floor), _best(boxes, "beak", floor)
    ignored = sum(1 for b in boxes if b.get("label") in NAMES and b["confidence"] < floor)
    parts, out = [], {"comb": None, "beak": None}
    comb_pale = beak_dark = False
    if comb:
        px = _pixels(comb["xyxyn"], w, h); parts.append(px)
        lab = med_lab(img, px)
        comb_pale = bool(lab and lab[1] < th["comb_a"] and lab[0] > th["comb_L"])
        out["comb"] = {"confidence": comb["confidence"], "xyxyn": comb["xyxyn"],
                       "lab": lab and [round(v, 1) for v in lab], "pale": comb_pale}
    if beak:
        px = _pixels(beak["xyxyn"], w, h); parts.append(px)
        lab = med_lab(img, px)
        beak_dark = bool(lab and lab[0] < th["beak_L"])
        out["beak"] = {"confidence": beak["confidence"], "xyxyn": beak["xyxyn"],
                       "lab": lab and [round(v, 1) for v in lab], "dark": beak_dark}
    detected = bool(comb or beak)
    cull = (comb_pale and beak_dark) if rule == "both" else (comb_pale or beak_dark)
    reasons = [t for t, hit in (("冠肉白", comb_pale), ("喙深", beak_dark)) if hit]
    out.update({
        "detected": detected,
        "ignored": ignored,                      # 置信度不到门槛、没参与判定的冠 / 喙个数
        "cull": bool(cull) if detected else None,
        "verdict": ("绝产鸡" if cull else "正常鸡") if detected else "未检出鸡冠/喙",
        "reasons": reasons,
        "chicken": _chicken(parts, float(w), float(h)),
        "thresholds": th,
        "rule": rule,
        "size": [w, h],
    })
    return out


def describe(root):
    """给 GET /api/vision 用：这套判定现在能不能用、用的哪份权重、默认阈值是多少。"""
    p = model_path(root)
    info = {"available": bool(p), "name": p.name if p else "", "bytes": p.stat().st_size if p else 0,
            "classes": [LABELS[n] for n in NAMES], "defaults": dict(DEFAULTS),
            "limits": {k: list(v) for k, v in LIMITS.items()}, "rules": list(RULES), "rule": DEFAULT_RULE}
    try:
        import cv2  # noqa: F401
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
    except ImportError:
        info["available"] = False
        info["missing"] = "缺少 onnxruntime / numpy / opencv"
    return info
