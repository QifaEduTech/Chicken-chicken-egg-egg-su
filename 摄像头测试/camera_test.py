import os
import queue
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image, ImageDraw, ImageFont, ImageTk


MODEL = Path(__file__).with_name("best.onnx")
NAMES = ("黄嘴鸡", "鸡冠萎缩")
COLORS = ("#196d53", "#ab451b")
SIZE = 640


class Detector:
    def __init__(self):
        options = ort.SessionOptions()
        options.intra_op_num_threads = min(4, os.cpu_count() or 1)
        self.session = ort.InferenceSession(
            str(MODEL), options, providers=["CPUExecutionProvider"]
        )
        self.input = self.session.get_inputs()[0].name

    def detect(self, frame, thresholds):
        h, w = frame.shape[:2]
        scale = SIZE / max(w, h)
        nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
        x, y = (SIZE - nw) // 2, (SIZE - nh) // 2
        padded = np.full((SIZE, SIZE, 3), 114, dtype=np.uint8)
        padded[y:y + nh, x:x + nw] = cv2.resize(frame, (nw, nh))
        tensor = np.ascontiguousarray(padded[:, :, ::-1].transpose(2, 0, 1)[None],
                                      dtype=np.float32) / 255
        rows = self.session.run(None, {self.input: tensor})[0][0].T
        classes = rows[:, 4:].argmax(axis=1)
        found = []
        for k, threshold in enumerate(thresholds):
            candidates = rows[(classes == k) & (rows[:, 4 + k] >= threshold)]
            if not len(candidates):
                continue
            boxes = candidates[:, :4].copy()
            boxes[:, :2] -= boxes[:, 2:] / 2
            scores = candidates[:, 4 + k]
            keep = cv2.dnn.NMSBoxes(boxes.tolist(), scores.tolist(), 0.0, 0.45)
            for i in np.asarray(keep, dtype=int).ravel():
                l, t, bw, bh = boxes[i]
                x1, x2 = np.clip(np.rint((np.array([l, l + bw]) - x) * w / nw), 0, w - 1)
                y1, y2 = np.clip(np.rint((np.array([t, t + bh]) - y) * h / nh), 0, h - 1)
                if x2 > x1 and y2 > y1:
                    found.append((k, float(scores[i]), tuple(map(int, (x1, y1, x2, y2)))))
        return found


def overlay(frame, found, font):
    image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    draw = ImageDraw.Draw(image)
    for k, score, box in found:
        draw.rectangle(box, outline=COLORS[k], width=3)
        label = f"{NAMES[k]} {score:.2f}"
        width = round(draw.textlength(label, font=font)) + 10
        x = max(0, min(box[0], image.width - width))
        y = max(0, box[1] - 26)
        draw.rectangle((x, y, x + width, y + 25), fill=COLORS[k])
        draw.text((x + 5, y + 1), label, font=font, fill="white")
    return image


def open_camera(index):
    for backend in (cv2.CAP_DSHOW, cv2.CAP_MSMF):
        cap = cv2.VideoCapture(index, backend)
        if cap.isOpened():
            ok, frame = cap.read()
            if ok and frame is not None:
                return cap, frame
        cap.release()
    raise RuntimeError("无法读取摄像头。请切换编号，并检查 Windows 相机权限或关闭占用它的应用。")


class App:
    def __init__(self, root):
        self.root = root
        root.title("灵眸智检 | 摄像头测试")
        root.geometry("900x650")
        self.stop = threading.Event()
        self.messages = queue.SimpleQueue()
        self.frames = queue.Queue(maxsize=1)
        self.worker = None
        self.closing = False
        self.thresholds = (0.25, 0.25)
        bar = ttk.Frame(root, padding=10)
        bar.pack(fill="x")
        ttk.Label(bar, text="摄像头编号").pack(side="left")
        self.source = ttk.Combobox(bar, width=3, state="readonly", values=list(range(8)))
        self.source.current(0)
        self.source.pack(side="left", padx=6)
        self.button = ttk.Button(bar, text="开始检测", command=self.toggle)
        self.button.pack(side="left", padx=6)
        sliders = ttk.Frame(root, padding=(10, 0, 10, 8))
        sliders.pack(fill="x")
        self.levels = []
        for name in NAMES:
            ttk.Label(sliders, text=f"{name}阈值").pack(side="left")
            level = tk.DoubleVar(value=0.25)
            self.levels.append(level)
            tk.Scale(sliders, variable=level, from_=0.05, to=0.95, resolution=0.01,
                     orient="horizontal", length=132, command=self.update_thresholds).pack(side="left", padx=6)
        self.status = tk.StringVar(value="就绪 · 摄像头未开启")
        ttk.Label(root, textvariable=self.status, padding=8, wraplength=650).pack(side="bottom", fill="x")
        self.preview = tk.Canvas(root, bg="#202627", highlightthickness=0)
        self.preview.pack(fill="both", expand=True)
        self.preview.bind("<Configure>", lambda _: self.idle_view() if not self.worker else None)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(30, self.poll)

    def idle_view(self):
        self.preview.delete("all")
        self.preview.create_text(self.preview.winfo_width() // 2, self.preview.winfo_height() // 2,
                                 text="摄像头未开启", fill="#c7d0cf", font=("Microsoft YaHei UI", 16))
        self.photo = None

    def update_thresholds(self, _=None):
        self.thresholds = tuple(v.get() for v in self.levels)

    def toggle(self):
        if self.worker:
            self.stop.set()
            self.button.configure(state="disabled")
            self.status.set("正在释放摄像头…")
            return
        index = int(self.source.get())
        self.stop.clear()
        self.source.configure(state="disabled")
        self.button.configure(text="停止检测")
        self.status.set(f"正在加载模型并打开摄像头 {index}…")
        self.worker = threading.Thread(target=self.capture, args=(index,), daemon=True)
        self.worker.start()

    def capture(self, index):
        cap = None
        message = "已停止 · 摄像头已释放"
        try:
            detector = Detector()
            font = ImageFont.truetype(str(Path(os.environ["WINDIR"]) / "Fonts" / "msyh.ttc"), 17)
            cap, frame = open_camera(index)
            while not self.stop.is_set():
                started = time.perf_counter()
                found = detector.detect(frame, self.thresholds)
                ms = (time.perf_counter() - started) * 1000
                if not self.frames.full():
                    self.frames.put((overlay(frame, found, font),
                                     f"摄像头 {index}  |  黄嘴鸡 {sum(k == 0 for k, _, _ in found)}"
                                     f"  ·  鸡冠萎缩 {sum(k == 1 for k, _, _ in found)}  |  检测 {ms:.0f} ms"))
                ok, frame = cap.read()
                if not ok or frame is None:
                    raise RuntimeError("视频流中断，请重新连接摄像头后再试。")
        except Exception as exc:
            message = f"检测未运行：{exc}"
        finally:
            if cap is not None:
                cap.release()
            self.messages.put(message)

    def poll(self):
        if not self.frames.empty():
            image, text = self.frames.get_nowait()
            if not self.stop.is_set():
                image.thumbnail((max(1, self.preview.winfo_width()), max(1, self.preview.winfo_height())))
                self.photo = ImageTk.PhotoImage(image)
                self.preview.delete("all")
                self.preview.create_image(self.preview.winfo_width() // 2, self.preview.winfo_height() // 2,
                                          image=self.photo)
                self.status.set(text)
        if not self.messages.empty():
            self.status.set(self.messages.get_nowait())
            self.worker = None
            self.source.configure(state="readonly")
            self.button.configure(state="normal", text="开始检测")
            self.idle_view()
        if self.closing and not self.worker:
            self.root.destroy()
        else:
            self.root.after(30, self.poll)

    def close(self):
        self.closing = True
        self.stop.set()
        self.button.configure(state="disabled")
        self.status.set("正在关闭…")


if __name__ == "__main__":
    window = tk.Tk()
    App(window)
    window.mainloop()
