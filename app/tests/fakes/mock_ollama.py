"""Minimal Ollama API double that streams tokens with a realistic delay."""
import json, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REPLY = "Sure. I'm doing well, thank you for asking! Is there anything I can help you with today?"
VISION_REPLY = "I can see a desk with a laptop. The sign says Exit."
CALLS = []
EXTRA = []          # models "downloaded" during tests

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    def log_message(self, *a): pass
    def _json(self, obj):
        b = json.dumps(obj).encode(); self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path == "/api/tags":
            return self._json({"models": [
                {"name": "qwen2.5:3b", "size": 1_900_000_000, "details": {"family": "qwen2", "parameter_size": "3.1B"}},
                {"name": "qwen3:4b", "size": 2_600_000_000, "details": {"family": "qwen3", "parameter_size": "4.0B"}},
                {"name": "qwen2.5vl:3b", "size": 3_200_000_000, "details": {"family": "qwen25vl", "parameter_size": "3.8B"}}]
                + [{"name": n, "size": 4_700_000_000, "details": {"family": "qwen2", "parameter_size": "7.6B"}} for n in EXTRA]})
        if self.path == "/api/ps":
            return self._json({"models": [{"name": "qwen2.5:3b", "size": 2_000_000_000, "size_vram": 1_500_000_000}]})
        if self.path == "/api/version":
            return self._json({"version": "0.12.0"})
        self.send_response(404); self.end_headers()
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
        CALLS.append((self.path, body))
        if self.path == "/api/generate":
            return self._json({"done": True})
        if self.path == "/api/pull":
            self.send_response(200); self.send_header("Content-Type", "application/x-ndjson"); self.end_headers()
            for done in (0, 2_000_000_000, 4_700_000_000):
                self.wfile.write((json.dumps({"status": "pulling", "total": 4_700_000_000, "completed": done}) + "\n").encode())
            EXTRA.append(body["model"])
            self.wfile.write(b'{"status":"success"}\n')
            return
        if self.path == "/api/chat":
            last = body["messages"][-1]
            ask = str(last.get("content", "")).lower()
            tool = None
            if body.get("tools") and last.get("role") == "user":
                if "remind" in ask:
                    tool = {"name": "add_reminder", "arguments": {"text": "buy bread"}}
                elif "battery" in ask:
                    tool = {"name": "device_status", "arguments": {}}
                elif "around me" in ask:
                    tool = {"name": "look", "arguments": {"question": "What is around me?"}}
                elif "chinese" in ask:
                    tool = {"name": "open_app", "arguments": {"name": "Safari"}}
                elif "timer" in ask:
                    tool = {"name": "set_timer", "arguments": {"minutes": 5}}
            if tool:
                self.send_response(200); self.send_header("Content-Type", "application/x-ndjson"); self.end_headers()
                self.wfile.write((json.dumps({"message": {"content": "", "tool_calls": [{"function": tool}]}, "done": False}) + "\n").encode())
                self.wfile.write((json.dumps({"message": {"content": ""}, "done": True}) + "\n").encode())
                return
            if last.get("role") == "tool":
                text = "Your battery is fine."
            elif last.get("images"):
                text = VISION_REPLY
            elif "interpreter" in body["messages"][0]["content"]:
                text = "Salut tout le monde !"
            elif body.get("model", "").startswith("deepseek") and "australia" in ask:
                text = "The capital of Australia is Canberra."
            else:
                text = REPLY
            self.send_response(200); self.send_header("Content-Type", "application/x-ndjson"); self.end_headers()
            time.sleep(0.12)  # "prompt processing"
            for word in text.split(" "):
                self.wfile.write((json.dumps({"message": {"content": word + " "}, "done": False}) + "\n").encode()); self.wfile.flush()
                time.sleep(0.02)
            self.wfile.write((json.dumps({"message": {"content": ""}, "done": True}) + "\n").encode())
            return
        self.send_response(404); self.end_headers()

    def do_DELETE(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
        if body.get("model") in EXTRA:
            EXTRA.remove(body["model"])
            return self._json({})
        self.send_response(404); self.end_headers()

def start(port=0):
    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
