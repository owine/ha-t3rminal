"""Stand-in for Home Assistant's Supervisor, for tests outside Home Assistant.

tests/container.sh runs it in a container at 172.30.32.2, the real one's address,
so that container can also play the ingress proxy. As the real one does, it gives
each app a socket of its own that only root may open, and knows the app by it.
The options are config.yaml's own, changed as below for the scenario of that name.
"""

import json
import os
import socketserver
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import yaml

FULL = ("secrets_yaml_access", "storage_access", "database_access")
CHANGES = {
    "open": {**dict.fromkeys(FULL, "full"), "enable_ha_mcp": False, "apt_packages": ["tree"]},
    "bad_package": {"apt_packages": ["no-such-package"], "pip_packages": ["six==0.0.0"]},
    "other_apps": {"app_configs_access": "full"},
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
            "/addons/self/info": {"network": {"3773/tcp": PORTS.get(app)}},
        }.get(self.path)
        payload = json.dumps({"result": "ok" if data else "error", "data": data}).encode()
        self.send_response(200 if data else 404)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def address_string(self):
        return self.server.server_address


for folder in Path("/sockets").iterdir():
    if folder.name != "no_supervisor":
        path = str(folder / "supervisor.sock")
        server = socketserver.ThreadingUnixStreamServer(path, Handler)
        os.chmod(path, 0o600)
        threading.Thread(target=server.serve_forever).start()
print("ready", flush=True)
