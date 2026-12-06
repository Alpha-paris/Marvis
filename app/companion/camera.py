"""The Mac camera, read by the Marvis server (works inside the Marvis window, where the web camera is blocked).

camera_worker.py runs in its own process and sends frames + live object detections. This module keeps the
newest frame for the page (/api/camera/frame) and a short summary of what is seen for the brain
("person, laptop, 2 cups"), so Marvis can talk about the scene while you talk to it.
The camera switches itself off ~30 s after the page stops asking for frames.
"""
from __future__ import annotations

import base64
import importlib.util
import json
import struct
import subprocess
import sys
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any

from .settings import PROJECT_ROOT, config

WORKER = Path(__file__).with_name("camera_worker.py")
MODEL = PROJECT_ROOT / "models" / "vision" / "yolox_nano.onnx"
IDLE_STOP_S = 30.0

_lock = threading.Lock()
_new_frame = threading.Condition()
_waiters: dict[str, dict[str, Any]] = {}       # command id -> {"event", "reply"}
_rec: dict[str, Any] = {}                      # the clip being recorded
_s: dict[str, Any] = {"proc": None, "frame": b"", "seq": 0, "dets": [], "det_at": 0.0, "ready": False,
                      "error": "", "note": "", "waiting": "", "used": 0.0, "size": None}


def available() -> bool:
    return importlib.util.find_spec("cv2") is not None


def running() -> bool:
    p = _s["proc"]
    return bool(p and p.poll() is None)


def status() -> dict[str, Any]:
    return {"available": available(), "running": running(), "ready": bool(_s["ready"] and running()),
            "error": _s["error"], "note": _s["note"], "waiting": _s["waiting"] if running() else "",
            "detector": MODEL.is_file(), "seen": summary(), "detections": detections(), "size": _s["size"],
            "recording": recording(), "last_video": _s.get("last_video")}


def start(index: int = 0, source: str = "") -> dict[str, Any]:
    with _lock:
        _s["used"] = time.time()
        if running():
            return {"ok": True, **status()}
        if not available():
            return {"ok": False, "error": "The camera needs OpenCV in Marvis's Python (.venv)."}
        _s.update(frame=b"", seq=0, dets=[], ready=False, error="", note="", waiting="starting", size=None)
        cmd = [sys.executable, str(WORKER), "--index", str(int(index))]
        if MODEL.is_file():
            cmd += ["--model", str(MODEL)]
        if source:
            cmd += ["--source", source]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                start_new_session=True)
        _s["proc"] = proc
        threading.Thread(target=_read, args=(proc,), name="camera-read", daemon=True).start()
        threading.Thread(target=_watch, args=(proc,), name="camera-idle", daemon=True).start()
    return {"ok": True, **status()}


def stop() -> dict[str, Any]:
    if _rec:
        stop_recording()                 # never lose a clip when the camera closes
    with _lock:
        proc = _s["proc"]
        _s.update(proc=None, ready=False, waiting="", dets=[], frame=b"")
    if proc and proc.poll() is None:
        try:
            proc.stdin.close()
            proc.wait(timeout=3)
        except Exception:
            proc.kill()
    with _new_frame:
        _new_frame.notify_all()
    return {"ok": True, "running": False}


def _read(proc: subprocess.Popen) -> None:
    out = proc.stdout
    try:
        while True:
            head = out.read(5)
            if len(head) < 5:
                break
            kind, size = head[:1], struct.unpack(">I", head[1:])[0]
            data = out.read(size)
            if kind == b"F":
                with _new_frame:
                    _s["frame"], _s["seq"] = data, _s["seq"] + 1
                    _new_frame.notify_all()
            elif kind == b"D":
                _s["dets"], _s["det_at"] = json.loads(data or b"[]"), time.time()
            elif kind == b"S":
                msg = json.loads(data or b"{}")
                if msg.get("id") in _waiters:
                    w = _waiters[msg["id"]]
                    w["reply"] = msg
                    w["event"].set()
                    continue
                if msg.get("ready"):
                    _s.update(ready=True, waiting="", size=[msg.get("width"), msg.get("height")])
                if msg.get("waiting"):
                    _s["waiting"] = msg["waiting"]
                if msg.get("error"):
                    _s.update(error=msg["error"], waiting="")
                if msg.get("note"):
                    _s["note"] = msg["note"]
    except Exception as exc:
        _s["error"] = _s["error"] or f"Camera: {exc}"[:200]
    finally:
        if _s["proc"] is proc:
            _s.update(ready=False, waiting="")
        with _new_frame:
            _new_frame.notify_all()


def _watch(proc: subprocess.Popen) -> None:
    while proc.poll() is None:
        time.sleep(3)
        if _s["proc"] is proc and time.time() - _s["used"] > IDLE_STOP_S and not _rec:
            print("[camera] no one is watching: camera off", flush=True)
            stop()
            return


def frame(after: int = -1, wait_s: float = 0.5) -> tuple[int, bytes]:
    """The newest JPEG. With after=N, waits a little for a frame newer than N (smooth video without busy polling)."""
    _s["used"] = time.time()
    with _new_frame:
        if after >= 0 and _s["seq"] <= after and running():
            _new_frame.wait(timeout=wait_s)
        return _s["seq"], _s["frame"]


def frame_b64() -> str | None:
    _, jpg = frame()
    return base64.b64encode(jpg).decode() if jpg else None


def detections(max_age_s: float = 2.0) -> list[dict[str, Any]]:
    if not running() or time.time() - _s["det_at"] > max_age_s:
        return []
    return list(_s["dets"])


def summary() -> str:
    """What the detector sees right now, e.g. "2 persons, a laptop, a cup" (empty when nothing or camera off)."""
    counts = Counter(d["label"] for d in detections() if d.get("score", 0) >= 0.5)
    parts = []
    for label, n in counts.most_common(8):
        parts.append(f"{n} {label}s" if n > 1 else f"{'an' if label[0] in 'aeiou' else 'a'} {label}")
    return ", ".join(parts)


# ------------------------------------------------------------------ photos and videos
def _command(op: str, timeout: float = 5.0, **fields: Any) -> dict[str, Any]:
    """Send one command to the camera worker and wait for its answer."""
    proc = _s["proc"]
    if not (proc and proc.poll() is None and _s["ready"]):
        return {"failed": "The camera is off."}
    cid = f"{op}-{time.time_ns()}"
    waiter = {"event": threading.Event(), "reply": None}
    _waiters[cid] = waiter
    try:
        proc.stdin.write((json.dumps({"op": op, "id": cid, **fields}) + "\n").encode())
        proc.stdin.flush()
        if not waiter["event"].wait(timeout):
            return {"failed": "The camera did not answer."}
        return waiter["reply"] or {}
    except (BrokenPipeError, OSError):
        return {"failed": "The camera stopped."}
    finally:
        _waiters.pop(cid, None)


def media_url(path: Path) -> str:
    from . import tools
    return "/api/media?path=" + str(path.relative_to(tools.PHOTOS.parent)).replace("\\", "/")


def take_photo() -> dict[str, Any]:
    """Full-resolution photo (not the smaller preview) saved in media/photos."""
    from datetime import datetime
    from . import tools
    tools.PHOTOS.mkdir(parents=True, exist_ok=True)
    path = tools.PHOTOS / f"photo_{datetime.now():%Y%m%d_%H%M%S_%f}"[:-3]
    path = path.with_suffix(".jpg")
    _s["used"] = time.time()
    reply = _command("photo", path=str(path))
    if not reply.get("photo"):
        return {"ok": False, "error": reply.get("failed") or "Could not take the photo."}
    return {"ok": True, "path": str(path), "url": media_url(path), "name": path.name}


def recording() -> dict[str, Any] | None:
    if not _rec:
        return None
    return {"seconds": round(time.time() - _rec["started"], 1), "max": _rec["max"]}


def start_recording(max_seconds: float = 60) -> dict[str, Any]:
    from datetime import datetime
    from . import tools
    if _rec:
        return {"ok": False, "error": "Already recording."}
    tmp = tools.VIDEOS / ".recording"
    tmp.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.now():%Y%m%d_%H%M%S}"
    avi, wav = tmp / f"clip_{stamp}.avi", tmp / f"clip_{stamp}.wav"
    audio = _Audio(wav) if config().get("video_sound", True) else None
    reply = _command("record", path=str(avi), fps=15)
    if not reply.get("recording"):
        if audio:
            audio.stop()
        return {"ok": False, "error": reply.get("failed") or "Could not start the recording."}
    seconds = max(2.0, min(float(max_seconds or 60), 300.0))
    _rec.update(avi=avi, wav=wav, audio=audio, stamp=stamp, started=time.time(), max=seconds)
    timer = threading.Timer(seconds, lambda: _rec.get("stamp") == stamp and stop_recording())
    timer.daemon = True
    timer.start()
    _rec["timer"] = timer
    return {"ok": True, "recording": True, "max": seconds, "sound": bool(audio and audio.ok)}


_stop_lock = threading.Lock()


def stop_recording() -> dict[str, Any]:
    """Finish the clip and make it a normal MP4 (H.264 video + AAC sound) in media/videos."""
    from . import tools
    with _stop_lock:
        if not _rec:
            return _s.get("last_video") or {"ok": False, "error": "Not recording."}
        rec = dict(_rec)
        _rec.clear()
        rec["timer"].cancel()
        reply = _command("stop_record", timeout=10)
        if rec["audio"]:
            rec["audio"].stop()
        if not reply.get("recorded"):
            return {"ok": False, "error": reply.get("failed") or "The recording was lost."}
        out = tools.VIDEOS / f"video_{rec['stamp']}.mp4"
        sound = bool(rec["audio"] and rec["audio"].ok and rec["wav"].is_file())
        try:
            make_mp4(rec["avi"], rec["wav"] if sound else None, out, float(reply.get("fps") or 15))
        except Exception as exc:
            print(f"[camera] mp4: {exc}", flush=True)
            out = tools.VIDEOS / f"video_{rec['stamp']}.avi"
            rec["avi"].replace(out)
            sound = False
        for f in (rec["avi"], rec["wav"]):
            try:
                f.unlink()
            except OSError:
                pass
        result = {"ok": True, "path": str(out), "url": media_url(out), "name": out.name,
                  "seconds": reply.get("seconds"), "sound": sound, "mb": round(out.stat().st_size / 1e6, 1)}
        _s["last_video"] = result
        return result


class _Audio:
    """The Mac microphone, recorded next to the video (16 kHz mono WAV)."""

    def __init__(self, path: Path):
        self.path, self.chunks, self.stream, self.ok = path, [], None, False
        try:
            import sounddevice as sd
            from . import speaker_mode as sm
            c = config()
            dev = sm._device(c.get("audio_in_name") or c.get("sm_input", ""), "input")
            self.rate = sm.RATE
            self.stream = sd.RawInputStream(samplerate=self.rate, channels=1, dtype="int16", device=dev,
                                            callback=lambda data, frames, t, st: self.chunks.append(bytes(data)))
            self.stream.start()
            self.ok = True
        except Exception as exc:
            print(f"[camera] no sound for the video: {exc}", flush=True)

    def stop(self) -> None:
        if not self.stream:
            return
        try:
            self.stream.stop()
            self.stream.close()
        except Exception:
            pass
        import wave
        with wave.open(str(self.path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.rate)
            w.writeframes(b"".join(self.chunks))


def make_mp4(avi: Path, wav: Path | None, out: Path, fps: float) -> None:
    """MJPEG clip (+ WAV) -> MP4 that plays everywhere (QuickTime, iPhone, the Marvis window)."""
    import wave
    from fractions import Fraction
    import av
    import numpy as np
    rate = Fraction(fps).limit_denominator(1000)
    with av.open(str(avi)) as src, av.open(str(out), "w") as dst:
        vin = src.streams.video[0]
        vs = dst.add_stream("libx264" if "libx264" in av.codecs_available else "h264", rate=rate)
        vs.width, vs.height = vin.codec_context.width, vin.codec_context.height
        vs.pix_fmt = "yuv420p"
        vs.options = {"preset": "veryfast", "crf": "23", "movflags": "+faststart"}
        aus = None
        if wav:
            with wave.open(str(wav)) as w:
                sr, pcm = w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), np.int16)
            aus = dst.add_stream("aac", rate=sr)
            aus.layout = "mono"
        for i, frame in enumerate(src.decode(vin)):
            frame = frame.reformat(format="yuv420p")
            frame.pts = i
            frame.time_base = Fraction(1) / rate
            for packet in vs.encode(frame):
                dst.mux(packet)
        for packet in vs.encode():
            dst.mux(packet)
        if aus is not None and len(pcm):
            resampler = av.AudioResampler(format="fltp", layout="mono", rate=sr)
            step = 1024
            for start in range(0, len(pcm), step):
                chunk = av.AudioFrame.from_ndarray(pcm[start:start + step].reshape(1, -1), format="s16", layout="mono")
                chunk.sample_rate = sr
                chunk.pts = start
                chunk.time_base = Fraction(1, sr)
                for rf in resampler.resample(chunk):
                    for packet in aus.encode(rf):
                        dst.mux(packet)
            for packet in aus.encode():
                dst.mux(packet)
