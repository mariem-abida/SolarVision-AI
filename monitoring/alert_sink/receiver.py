"""Local alert receiver: stores every Alertmanager webhook as one JSON line. No secrets, no outbound traffic.

POST /real | /test  -> append to $SINK_DIR/alerts.jsonl      GET /alerts?limit=50 -> latest notifications      GET /health
"""

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

SINK = Path(os.getenv("SINK_DIR", "/data")) / "alerts.jsonl"
LOCK = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):  # noqa: N802
        channel = urlparse(self.path).path.strip("/")
        if channel not in ("real", "test"):
            return self._send(404, {"error": "unknown channel"})
        size = min(int(self.headers.get("Content-Length", 0)), 1_000_000)
        try:
            payload = json.loads(self.rfile.read(size) or b"{}")
        except ValueError:
            return self._send(400, {"error": "invalid json"})
        record = {"received_at": time.time(), "channel": channel, "status": payload.get("status"), "receiver": payload.get("receiver"),
                  "alerts": [{"status": a.get("status"), "labels": a.get("labels", {}), "annotations": a.get("annotations", {}),
                              "startsAt": a.get("startsAt"), "endsAt": a.get("endsAt")} for a in payload.get("alerts", [])]}
        with LOCK:
            SINK.parent.mkdir(parents=True, exist_ok=True)
            with open(SINK, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(record) + "\n")
        self._send(200, {"stored": len(record["alerts"])})

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/health":
            return self._send(200, {"status": "ok"})
        if parsed.path == "/alerts":
            limit = int(parse_qs(parsed.query).get("limit", ["50"])[0])
            lines = SINK.read_text(encoding="utf-8").splitlines()[-limit:] if SINK.is_file() else []
            return self._send(200, [json.loads(line) for line in lines])
        self._send(404, {"error": "not found"})

    def log_message(self, *args):
        return


if __name__ == "__main__":
    port = int(os.getenv("SINK_PORT", "9095"))
    print(json.dumps({"event": "alert_sink_listening", "port": port}), flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()  # noqa: S104 - container-internal; published on loopback only
    sys.exit(0)
