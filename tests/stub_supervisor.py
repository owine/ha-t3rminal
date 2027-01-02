"""Stand-in for Home Assistant's Supervisor, for tests outside Home Assistant.

tests/container.sh runs it in a container at 172.30.32.2, the real one's address,
so that container can also play the ingress proxy. As the real one does, it gives
each app a socket of its own that only root may open, and knows the app by it.
Over HTTP it knows the app by its token, which is the same for all here, and prints
what arrives.
The options are config.yaml's own, changed as below for the scenario of that name.
"""

import base64
import hashlib
import json
import os
import socketserver
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import yaml

FULL = ("secrets_yaml_access", "storage_access", "database_access")
CHANGES = {
    "open": {**dict.fromkeys(FULL, "full"), "enable_ha_mcp": False, "apt_packages": ["tree"]},
    "app_network": {
        "app_network_access": True,
        "external_url": "https://t3.example.ts.net",
    },
    "no_address": {"app_network_access": True},
    "bad_package": {"apt_packages": ["no-such-package"], "pip_packages": ["six==0.0.0"]},
    "core_mcp": {"enable_core_mcp": True},
    "single_mcp": {
        "core_mcp_servers": [
            "3D Printer", "Дом", "Nobody's", "HA MCP", "T3 Code", "x" * 90,
            "ESPHome Device Builder", "esphome-device builder",
        ]
    },
    "ha_cli": {"enable_ha_cli": True},
    "no_name": {"enable_ha_cli": True},
    "other_apps": {"app_configs_access": "full"},
    "clean_up": {"app_configs_access": "full"},
    "pip": {"pip_packages": ["cowsay==6.1"]},
}
PORTS = {"open": 3773}

with open("/repo/t3rminal/config.yaml") as file:
    defaults = yaml.safe_load(file)["options"]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        app = Path(self.server.server_address).parent.name
        data = {
            "/addons/self/options/config": {**defaults, **CHANGES.get(app, {})},
            "/addons/self/info": {
                "slug": "0a1b2c3d_t3rminal" if app != "no_name" else None,
                "network": {"3773/tcp": PORTS.get(app)},
            },
            "/network/interface/default/info": {"ipv4": {"address": ["192.0.2.7/24"]}},
        }.get(self.path)
        self.answer(data)

    def answer(self, data):
        payload = json.dumps({"result": "ok" if data else "error", "data": data}).encode()
        self.send_response(200 if data else 404)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def address_string(self):
        return self.server.server_address


class OverHTTP(Handler):
    def do_GET(self):
        if self.path == "/core/websocket":
            self.websocket()
            return
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        if self.headers.get("Authorization") != "Bearer stub-token":
            self.answer(None)
            return
        print("got", self.command, self.path, body, flush=True)
        if self.path.endswith("/follow"):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            for line in range(100):
                self.wfile.write(f"line {line}\n".encode())
                time.sleep(0.2)
            return
        if self.path in ("/core/api/mcp", "/core/api/mcp/mcp-0a1b_esphome"):
            self.mcp(json.loads(body))
            return
        self.answer({"version": "2026.12.4"} if not self.path.startswith("/core/api") else None)

    def websocket(self):
        """As Supervisor's way to Home Assistant's: sign in, then one question."""
        key = self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
        self.protocol_version = "HTTP/1.1"
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        accept = base64.b64encode(hashlib.sha1(key.encode()).digest()).decode()
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()
        self.close_connection = True

        def send(message):
            data = json.dumps(message).encode()
            self.wfile.write(b"\x81\x7e" + len(data).to_bytes(2) + data)

        def receive():
            size = self.rfile.read(2)[1] & 0x7F
            size = int.from_bytes(self.rfile.read(2)) if size == 126 else size
            mask = self.rfile.read(4) * (size // 4 + 1)
            data = bytes(a ^ b for a, b in zip(self.rfile.read(size), mask, strict=False))
            return json.loads(data)

        send({"type": "auth_required"})
        if receive() != {"type": "auth", "access_token": "stub-token"}:
            send({"type": "auth_invalid"})
            return
        send({"type": "auth_ok"})
        question = receive()
        print("got websocket", question["type"], flush=True)
        sets = [{"id": "assist", "name": "Device control"}]
        sets.append({"id": "mcp-0a1b_esphome", "name": "ESPHome Device Builder"})
        send({"id": question["id"], "type": "result", "success": True, "result": {"apis": sets}})

    def mcp(self, message):
        """As Home Assistant's server: one JSON answer for each request, and no session."""
        params = message.get("params", {})
        did = " ".join(["did", str(params.get("name")), *params.get("arguments", {}).values()])
        results = {
            "initialize": {
                "protocolVersion": params.get("protocolVersion"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "home-assistant", "version": "1"},
            },
            "tools/list": {
                "tools": [{"name": "esphome__compile", "inputSchema": {"type": "object"}}]
            },
            "tools/call": {"content": [{"type": "text", "text": did}]},
        }
        answer = {"jsonrpc": "2.0", "id": message.get("id")}
        answer["result"] = results.get(message["method"])
        payload = json.dumps(answer).encode() if "id" in message else b""
        self.send_response(200 if payload else 202)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_POST = do_DELETE = do_GET

    def address_string(self):
        return self.client_address[0]


for folder in Path("/sockets").iterdir():
    if folder.name != "no_supervisor":
        path = str(folder / "supervisor.sock")
        server = socketserver.ThreadingUnixStreamServer(path, Handler)
        os.chmod(path, 0o600)
        threading.Thread(target=server.serve_forever).start()
threading.Thread(target=ThreadingHTTPServer(("", 80), OverHTTP).serve_forever).start()
print("ready", flush=True)
