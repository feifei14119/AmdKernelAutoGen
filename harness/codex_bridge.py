"""Inside bubblewrap only. Forward the local CLI's Responses request over one mounted Unix socket."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import socket
import subprocess
import sys
import threading


class Relay(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/v1/responses" or "Content-Encoding" in self.headers:
            self.send_error(400)
            return
        length = int(self.headers.get("Content-Length", -1))
        if not 0 < length <= 8 * 1024 * 1024:
            self.send_error(413)
            return
        with socket.socket(socket.AF_UNIX) as conn:
            conn.connect("/broker.sock")
            conn.sendall(self.rfile.read(length))
            conn.shutdown(socket.SHUT_WR)
            data = conn.makefile("rb").read()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def run():
    server = HTTPServer(("127.0.0.1", 0), Relay)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/v1"
    command = ["/codex", "exec", "--sandbox", "read-only", "--skip-git-repo-check",
               "--ephemeral", "--ignore-user-config", "--ignore-rules", "--json",
               "--model", sys.argv[1], "-c", 'model_provider="broker"',
               "-c", 'model_providers.broker.name="Broker"',
               "-c", f'model_providers.broker.base_url="{url}"',
               "-c", 'model_providers.broker.wire_api="responses"',
               "-c", 'web_search="disabled"', "-c", 'model_providers.broker.request_max_retries=0',
               "-c", 'model_providers.broker.stream_max_retries=0',
               "--output-last-message", "/tmp/final"]
    for feature in ("shell_tool", "apps", "plugins", "multi_agent", "browser_use", "unified_exec"):
        command.extend(["--disable", feature])
    result = subprocess.run([*command, "-"], stdin=sys.stdin, stdout=subprocess.PIPE, check=True)
    events = [json.loads(line) for line in result.stdout.splitlines()]
    completed, = [e for e in events if e["type"] == "turn.completed"]
    with open("/tmp/final") as f:
        print(json.dumps(dict(answer=f.read(), usage=completed["usage"])))


if __name__ == "__main__":
    run()
