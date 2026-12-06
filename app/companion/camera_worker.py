"""Marvis camera worker: reads the Mac camera (OpenCV / AVFoundation) and finds objects live (YOLOX-nano, 80 kinds).

Runs as its own process (started by companion/camera.py) so macOS can ask for camera permission from the main
thread. Talks over stdout with small binary packets: 1 letter + 4-byte length + data.
  S  status JSON   {"ready": true, "width": .., "height": ..} or {"error": "..."} or {"waiting": "permission"}
  F  one JPEG frame
  D  detections JSON  [{"label": "person", "score": 0.91, "box": [x1, y1, x2, y2]}, ...]   (box in 0..1)
Commands come in on stdin, one JSON per line (answered with an S packet carrying the same "id"):
  {"op": "photo", "path": ...}            full-resolution JPEG
  {"op": "record", "path": ..., "fps": 15} start a clip (MJPEG .avi, steady frame rate, made into MP4 by the server)
  {"op": "stop_record"}                    finish the clip
Stops when the server closes stdin.
"""
from __future__ import annotations

import argparse
import json
import queue
import struct
import sys
import threading
import time
from pathlib import Path

import numpy as np

COCO = ("person bicycle car motorcycle airplane bus train truck boat traffic-light fire-hydrant stop-sign "
        "parking-meter bench bird cat dog horse sheep cow elephant bear zebra giraffe backpack umbrella handbag tie "
        "suitcase frisbee skis snowboard sports-ball kite baseball-bat baseball-glove skateboard surfboard "
        "tennis-racket bottle wine-glass cup fork knife spoon bowl banana apple sandwich orange broccoli carrot "
        "hot-dog pizza donut cake chair couch potted-plant bed dining-table toilet tv laptop mouse remote keyboard "
        "cell-phone microwave oven toaster sink refrigerator book clock vase scissors teddy-bear hair-drier "
        "toothbrush").split()
COCO = tuple(name.replace("-", " ") for name in COCO)


class Detector:
    """YOLOX-nano (Apache-2.0, Megvii) through onnxruntime. Input BGR 416×416, letterboxed with grey 114."""
    SIZE = 416

    def __init__(self, model: Path):
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2            # leave the Mac's cores for speech and the brain
        self.session = ort.InferenceSession(str(model), opts, providers=["CPUExecutionProvider"])
        self.name = self.session.get_inputs()[0].name
        grids, strides = [], []
        for stride in (8, 16, 32):
            n = self.SIZE // stride
            xv, yv = np.meshgrid(np.arange(n), np.arange(n))
            grids.append(np.stack((xv, yv), 2).reshape(-1, 2))
            strides.append(np.full((n * n, 1), stride))
        self.grids = np.concatenate(grids).astype(np.float32)
        self.strides = np.concatenate(strides).astype(np.float32)

    def __call__(self, frame: np.ndarray, threshold: float = 0.45) -> list[dict]:
        import cv2
        h, w = frame.shape[:2]
        r = min(self.SIZE / h, self.SIZE / w)
        nh, nw = int(h * r), int(w * r)
        canvas = np.full((self.SIZE, self.SIZE, 3), 114, np.uint8)
        canvas[:nh, :nw] = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LINEAR)
        blob = canvas.transpose(2, 0, 1)[None].astype(np.float32)
        out = self.session.run(None, {self.name: blob})[0][0]
        xy = (out[:, :2] + self.grids) * self.strides
        wh = np.exp(out[:, 2:4]) * self.strides
        scores = out[:, 4:5] * out[:, 5:]
        cls = scores.argmax(1)
        best = scores[np.arange(len(cls)), cls]
        keep = best > threshold
        if not keep.any():
            return []
        xy, wh, cls, best = xy[keep], wh[keep], cls[keep], best[keep]
        boxes = np.concatenate([xy - wh / 2, xy + wh / 2], 1) / r
        found = []
        for i in nms(boxes, best, cls):
            x1, y1, x2, y2 = (float(v) for v in boxes[i])
            found.append({"label": COCO[int(cls[i])], "score": round(float(best[i]), 2),
                          "box": [round(max(0.0, x1 / w), 4), round(max(0.0, y1 / h), 4),
                                  round(min(1.0, x2 / w), 4), round(min(1.0, y2 / h), 4)]})
        return found[:20]


def nms(boxes: np.ndarray, scores: np.ndarray, classes: np.ndarray, iou: float = 0.45) -> list[int]:
    """Plain non-maximum suppression, per class."""
    order = scores.argsort()[::-1]
    kept: list[int] = []
    area = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    while order.size:
        i = order[0]
        kept.append(int(i))
        rest = order[1:]
        xx1 = np.maximum(boxes[i, 0], boxes[rest, 0])
        yy1 = np.maximum(boxes[i, 1], boxes[rest, 1])
        xx2 = np.minimum(boxes[i, 2], boxes[rest, 2])
        yy2 = np.minimum(boxes[i, 3], boxes[rest, 3])
        inter = np.clip(xx2 - xx1, 0, None) * np.clip(yy2 - yy1, 0, None)
        overlap = inter / (area[i] + area[rest] - inter + 1e-9)
        order = rest[(overlap <= iou) | (classes[rest] != classes[i])]
    return kept


_out_lock = threading.Lock()


def send(kind: bytes, data: bytes) -> None:
    with _out_lock:
        sys.stdout.buffer.write(kind + struct.pack(">I", len(data)) + data)
        sys.stdout.buffer.flush()


def send_json(kind: bytes, obj) -> None:
    send(kind, json.dumps(obj).encode())


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, file=sys.stderr, flush=True)


def main() -> int:
    try:     # OpenCV and macOS write their camera messages to stderr: keep them in logs/camera.log
        logs = Path(__file__).resolve().parents[2] / "logs"
        logs.mkdir(exist_ok=True)
        import os
        fd = os.open(str(logs / "camera.log"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
        os.dup2(fd, 2)
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", type=int, default=0)
    ap.add_argument("--model", default="")
    ap.add_argument("--width", type=int, default=960)
    ap.add_argument("--fps", type=float, default=15)
    ap.add_argument("--source", default="", help="a video file instead of the camera (tests)")
    args = ap.parse_args()
    try:
        import cv2
    except Exception as exc:
        send_json(b"S", {"error": f"OpenCV is missing ({exc})."})
        return 1

    stop = threading.Event()
    commands: queue.Queue = queue.Queue()

    def read_commands():
        for line in sys.stdin:
            try:
                commands.put(json.loads(line))
            except ValueError:
                pass
        stop.set()                                    # the server closed us
    threading.Thread(target=read_commands, daemon=True).start()

    def open_camera():
        if args.source:
            return cv2.VideoCapture(args.source)
        return cv2.VideoCapture(args.index, cv2.CAP_AVFOUNDATION) if sys.platform == "darwin" else cv2.VideoCapture(args.index)

    send_json(b"S", {"waiting": "permission"})
    log(f"opening camera {args.index} {args.source}")
    cap = open_camera()
    log(f"opened={cap.isOpened()}")
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    first, deadline = None, time.time() + 60          # time to click "Allow" in the macOS prompt
    while first is None and time.time() < deadline and not stop.is_set():
        if cap.isOpened():
            ok, frame = cap.read()
            if ok and frame is not None:
                first = frame
                break
        else:
            log("not open yet, retrying")
            cap.release()
            time.sleep(1.0)
            cap = open_camera()
        time.sleep(0.2)
    log(f"first frame: {first is not None}")
    if first is None:
        send_json(b"S", {"error": "The camera did not open. Allow the camera for Terminal in System Settings → "
                                  "Privacy & Security → Camera, then try again."})
        return 2
    send_json(b"S", {"ready": True, "width": int(first.shape[1]), "height": int(first.shape[0])})

    detector = None
    if args.model and Path(args.model).is_file():
        try:
            detector = Detector(Path(args.model))
        except Exception as exc:
            send_json(b"S", {"note": f"Object detection is off: {exc}"[:200]})
    latest = {"frame": first}

    def detect_loop():
        last = None
        while not stop.is_set():
            frame = latest["frame"]
            if frame is not None and frame is not last:
                last = frame
                try:
                    send_json(b"D", detector(frame))
                except Exception as exc:
                    send_json(b"S", {"note": f"detector: {exc}"[:200]})
                    return
            time.sleep(0.2)

    if detector:
        threading.Thread(target=detect_loop, daemon=True).start()

    gap = 1.0 / max(1.0, args.fps)
    fails = 0
    rec: dict = {}

    def finish_recording(reply_id=None):
        if not rec:
            return
        rec["writer"].release()
        seconds = rec["written"] / rec["fps"]
        send_json(b"S", {"id": reply_id or rec["id"], "recorded": rec["path"], "seconds": round(seconds, 2),
                         "frames": rec["written"], "fps": rec["fps"]})
        log(f"recorded {rec['path']} {seconds:.1f}s")
        rec.clear()

    def handle(cmd: dict, full) -> None:
        op, cid = cmd.get("op"), cmd.get("id")
        try:
            if op == "photo":
                ok = cv2.imwrite(cmd["path"], full, [cv2.IMWRITE_JPEG_QUALITY, 92])
                send_json(b"S", {"id": cid, "photo": cmd["path"]} if ok else {"id": cid, "failed": "Could not save the photo."})
            elif op == "record":
                if rec:
                    send_json(b"S", {"id": cid, "failed": "Already recording."})
                    return
                fps = float(cmd.get("fps") or 15)
                h, w = full.shape[:2]
                writer = cv2.VideoWriter(cmd["path"], cv2.VideoWriter_fourcc(*"MJPG"), fps, (w, h))
                if not writer.isOpened():
                    send_json(b"S", {"id": cid, "failed": "Could not start the recording."})
                    return
                rec.update(writer=writer, path=cmd["path"], fps=fps, t0=time.time(), written=0, id=cid, size=(w, h))
                send_json(b"S", {"id": cid, "recording": cmd["path"], "width": w, "height": h})
            elif op == "stop_record":
                if rec:
                    finish_recording(cid)
                else:
                    send_json(b"S", {"id": cid, "failed": "Not recording."})
        except Exception as exc:
            send_json(b"S", {"id": cid, "failed": f"{op}: {exc}"[:200]})

    while not stop.is_set():
        t0 = time.time()
        ok, frame = cap.read()
        if (not ok or frame is None) and args.source:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)          # test video: loop it
            continue
        if not ok or frame is None:
            fails += 1
            if fails > 50:
                send_json(b"S", {"error": "The camera stopped sending pictures."})
                return 3
            time.sleep(0.05)
            continue
        fails = 0
        latest["frame"] = frame
        while not commands.empty():
            handle(commands.get_nowait(), frame)
        if rec and frame.shape[1] == rec["size"][0] and frame.shape[0] == rec["size"][1]:
            # Steady frame rate: repeat or skip frames so the clip runs in real time (keeps the sound in sync).
            due = int((time.time() - rec["t0"]) * rec["fps"]) + 1
            while rec["written"] < due:
                rec["writer"].write(frame)
                rec["written"] += 1
        h, w = frame.shape[:2]
        if w > args.width:
            frame = cv2.resize(frame, (args.width, int(h * args.width / w)), interpolation=cv2.INTER_AREA)
        ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
        if ok:
            send(b"F", jpg.tobytes())
        time.sleep(max(0.0, gap - (time.time() - t0)))
    finish_recording()
    cap.release()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (BrokenPipeError, KeyboardInterrupt):
        sys.exit(0)
