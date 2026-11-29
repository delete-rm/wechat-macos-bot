#!/usr/bin/env python3
"""接收 onebot 回调并落盘，用于验证消息链路。"""
import json, time, http.server, socketserver

LOG = "/tmp/onebot_events.log"

class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(n)
        with open(LOG, "a") as f:
            f.write(time.strftime("%H:%M:%S ") + body.decode("utf-8", "ignore") + "\n")
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass

with socketserver.TCPServer(("127.0.0.1", 36060), H) as s:
    print("listening 36060 ->", LOG, flush=True)
    s.serve_forever()
