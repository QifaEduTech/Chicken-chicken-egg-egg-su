"""视觉检测页：模型登记 + 帧解码（配置，不是证据，所以不写 history）。

- 上传的权重落在 data/models/，登记信息写 data/vision_model.json。
- 「数据演示」里的 mock 开关只记录"收到过什么文件"，不切换权重：
  演示时上传任何文件都显示成功，实际推理仍用原来那份模型。
"""
import base64
import hashlib
import json
import os
import time
from pathlib import Path

ONNX_SUFFIX = ".onnx"
ONNX_MAX = 256 * 1024 * 1024
IMAGE_MAX = 12 * 1024 * 1024


def store(data_dir):
    return Path(data_dir) / "vision_model.json"


def models_dir(data_dir):
    return Path(data_dir) / "models"


def _read(data_dir):
    try:
        with store(data_dir).open(encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(data_dir, data):
    models_dir(data_dir).mkdir(parents=True, exist_ok=True)
    target = store(data_dir)
    tmp = target.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, target)


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def file_digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as src:
        for chunk in iter(lambda: src.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def mock_state(data_dir):
    m = _read(data_dir).get("mock") or {}
    return m if m.get("name") else None


def resolve(data_dir, fallback=""):
    """当前生效的权重：先看上传的，再看启动器注入的默认模型。"""
    up = _read(data_dir).get("uploaded") or {}
    path = up.get("path", "")
    if path and Path(path).is_file():
        return {"name": up.get("name") or Path(path).name, "path": path, "sha": up.get("sha", ""),
                "bytes": int(up.get("bytes", 0) or 0), "source": "uploaded", "at": up.get("at", "")}
    if fallback and Path(fallback).is_file():
        p = Path(fallback)
        return {"name": p.name, "path": str(p), "sha": file_digest(p), "bytes": p.stat().st_size,
                "source": "default", "at": ""}
    return {"name": "", "path": "", "sha": "", "bytes": 0, "source": "none", "at": ""}


def active_path(data_dir, fallback=""):
    return resolve(data_dir, fallback).get("path") or None


def put_model(data_dir, name, blob, mock=False, at=""):
    at = at or time.strftime("%Y-%m-%dT%H:%M:%S%z")
    name = os.path.basename((name or "model.onnx").replace("\\", "/")).strip()[:120] or "model.onnx"
    if not blob:
        raise ValueError("模型文件为空")
    if len(blob) > ONNX_MAX:
        raise ValueError("模型文件超过 256 MB")
    sha = digest(blob)
    reg = _read(data_dir)
    if mock:
        reg["mock"] = {"name": name, "bytes": len(blob), "sha": sha, "at": at}
        _write(data_dir, reg)
        return {"ok": True, "mock": True, "name": name, "bytes": len(blob), "sha": sha, "at": at}
    if not name.lower().endswith(ONNX_SUFFIX):
        raise ValueError("模型文件必须是 .onnx")
    try:
        import onnxruntime as ort
    except ImportError as exc:
        raise ValueError("缺少 onnxruntime，无法校验模型") from exc
    target = models_dir(data_dir) / ("model-" + sha[:12] + ONNX_SUFFIX)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(blob)
    try:
        session = ort.InferenceSession(str(target), providers=["CPUExecutionProvider"])
        shape = session.get_inputs()[0].shape
    except Exception as exc:
        try:
            target.unlink()
        except OSError:
            pass
        raise ValueError("模型无法加载：" + str(exc)) from exc
    reg["uploaded"] = {"name": name, "path": str(target), "sha": sha, "bytes": len(blob),
                       "at": at, "input": str(shape)}
    _write(data_dir, reg)
    return {"ok": True, "mock": False, "name": name, "bytes": len(blob), "sha": sha, "at": at}


def decode_image(text):
    raw = (text or "").strip()
    if raw.startswith("data:"):
        raw = raw.split(",", 1)[-1]
    try:
        blob = base64.b64decode(raw, validate=False)
    except (ValueError, TypeError) as exc:
        raise ValueError("图像数据无法解析") from exc
    if not blob:
        raise ValueError("图像数据为空，请重新截取或选择文件")
    if len(blob) > IMAGE_MAX:
        raise ValueError("图像超过 12 MB")
    return blob
