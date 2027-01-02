"""Lets agents use Home Assistant's MCP server without the Supervisor's token.

Listens on 127.0.0.1 and passes every request on to one place, with the token. What that
server offers, the user decides in Home Assistant.

Environment: SUPERVISOR_TOKEN. Argument: the port.
"""

import json
import os
import re
import sys
import threading
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I leaves it out
from ha_gate import SUPERVISOR, Gate, Refused  # noqa: E402

TARGET = "/core/api/mcp"
# A website in T3's browser can send requests here, also under a name of its own that leads
# to 127.0.0.1. Browsers then add Origin or that name; the agents' programs do neither.
HOST = re.compile(r"(127\.0\.0\.1|localhost)(:[0-9]{1,5})?")
TOOL = re.compile(r"[A-Za-z0-9_.-]{1,128}")


class McpGate(Gate):
    passed_on = ("Accept", "User-Agent", "Last-Event-ID", "Mcp-Session-Id", "MCP-Protocol-Version",
                 "Mcp-Method", "Mcp-Name")  # fmt: skip
    passed_on_prefixes = ("mcp-param-",)

    def handle_request(self):
        if "Origin" in self.headers or not HOST.fullmatch(self.headers.get("Host", "")):
            return self.answer(403, "This is for programs in T3rminal, not for websites.")
        if self.path != "/mcp":
            return self.answer(404, "There is only /mcp.")
        if self.command != "POST":
            return self.answer(405, "Send requests with POST.")
        if self.headers.get("Content-Type", "").replace(" ", "").lower() not in (
            "application/json",
            "application/json;charset=utf-8",
        ):
            return self.answer(415, "Send JSON.")
        try:
            body = self.read_body()
        except Refused as reason:
            return self.answer(413, f"{reason}.")
        try:
            message = json.loads(body)
        except (ValueError, RecursionError):
            message = None
        if not isinstance(message, dict):
            return self.answer(400, "Send one JSON object.")
        if message.get("method") == "tools/call":
            params = message.get("params")
            name = params.get("name") if isinstance(params, dict) else None
            known = isinstance(name, str) and TOOL.fullmatch(name)
            print(f"tool: {name if known else '(odd name)'}", flush=True)
        # Here, 404 means nothing else: this address of Home Assistant's knows no sessions.
        status = self.pass_on(json.dumps(message).encode(), TARGET)
        if status == 404 and self.server.untold.acquire(blocking=False):
            print(
                'Home Assistant has no MCP server yet. Add the integration "Model Context'
                ' Protocol Server" there.',
                flush=True,
            )

    do_GET = do_POST = do_PUT = do_DELETE = handle_request


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128  # agents can call many tools at once

    def __init__(self, port, token, supervisor=SUPERVISOR):
        self.token, self.supervisor = token, supervisor
        self.untold = threading.Lock()  # taken once, by the first who tells
        super().__init__(("127.0.0.1", port), McpGate)


def main():
    token = os.environ.pop("SUPERVISOR_TOKEN", "")
    if not token:
        sys.exit("the gate needs the token")
    with Server(int(sys.argv[1]), token) as server:
        print("ready", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
