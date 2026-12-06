#!/usr/bin/env python3
"""Stand-in for whisper.cpp's server that behaves like the real one:
detect_language=true returns no text, `json` has no language, `verbose_json` names it ("english")."""
import json, re, sys, time
from http.server import BaseHTTPRequestHandler, HTTPServer
port = int(sys.argv[sys.argv.index("--port") + 1])

def field(body, name):
    m = re.search(rb'name="' + name.encode() + rb'"\r\n\r\n([^\r]*)\r\n', body)
    return m.group(1).decode() if m else ""

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        time.sleep(0.05)
        french = len(body) > 60000   # long test clips are "French"
        text = "Bonjour tout le monde" if french else "Hello, how are you today?"
        name = "french" if french else "english"
        if field(body, "detect_language") == "true":
            text = ""
        out = {"text": text}
        if field(body, "response_format") == "verbose_json":
            out.update({"language": name, "segments": [{"text": text}]})
        data = json.dumps(out).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(data)
HTTPServer(("127.0.0.1", port), H).serve_forever()
