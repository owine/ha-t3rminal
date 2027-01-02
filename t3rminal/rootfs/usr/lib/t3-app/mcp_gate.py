"""Lets agents use Home Assistant's MCP servers without the Supervisor's token.

Listens on 127.0.0.1 and passes requests on with the token: /mcp to the tools that the user
shares in Home Assistant, and /mcp/SLUG to one app's tools that they named in the options.

Environment: SUPERVISOR_TOKEN. Arguments: the port, whether /mcp is "on" or "off", and then
for each app its slug, a space, and its name.
"""

import json
import os
import re
import sys
import threading
from http.server import ThreadingHTTPServer

from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I leaves it out
from ha_gate import SUPERVISOR, Gate, Refused  # noqa: E402

TARGET = "/core/api/mcp"
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")  # goes into a path
# A website in T3's browser can send requests here, also under a name of its own that leads
# to 127.0.0.1. Browsers then add Origin or that name; the agents' programs do neither.
HOST = re.compile(r"(127\.0\.0\.1|localhost)(:[0-9]{1,5})?")
TOOL = re.compile(r"[A-Za-z0-9_.-]{1,128}")
NO_INTEGRATION = (
    'Home Assistant has no MCP server yet. Add the integration "Model Context Protocol Server"'
    " there."
)


def tool_sets(supervisor, token):
    """What Home Assistant has, as pairs of an ID and a name."""
    host, port = supervisor
    with connect(f"ws://{host}:{port}/core/websocket", open_timeout=10, proxy=None) as ws:

        def receive():
            return json.loads(ws.recv(timeout=10))

        receive()
        ws.send(json.dumps({"type": "auth", "access_token": token}))
        if receive()["type"] != "auth_ok":
            raise ValueError("not signed in")
        ws.send(json.dumps({"id": 1, "type": "llm/api/list"}))
        return [(entry["id"], entry["name"]) for entry in receive()["result"]["apis"]]


def quoted(name):
    return json.dumps(name, ensure_ascii=False)  # no line breaks, which could fake other lines


class NotFound(Exception):
    """Why an app's tools cannot be reached, with the HTTP status for it."""


class McpGate(Gate):
    passed_on = ("Accept", "User-Agent", "Last-Event-ID", "Mcp-Session-Id", "MCP-Protocol-Version",
                 "Mcp-Method", "Mcp-Name")  # fmt: skip
    passed_on_prefixes = ("mcp-param-",)

    def handle_request(self):
        if "Origin" in self.headers or not HOST.fullmatch(self.headers.get("Host", "")):
            return self.answer(403, "This is for programs in T3rminal, not for websites.")
        slug = self.path.removeprefix("/mcp/")
        single = slug != self.path
        offered = slug in self.server.sets if single else self.path == "/mcp" and self.server.shared
        if not offered:
            return self.answer(404, "The options of T3rminal do not offer this.")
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
        body = json.dumps(message).encode()
        if not single:
            status = self.pass_on(body, TARGET)
        else:
            try:
                known_id = self.server.find(slug)
                status = self.pass_on(body, f"{TARGET}/{known_id}", keep=404)
                if status == 404:  # it did nothing, so it can be sent again
                    known_id = self.server.find(slug, known_id)
                    status = self.pass_on(body, f"{TARGET}/{known_id}")
            except NotFound as reason:
                return self.answer(reason.args[1], f"{reason.args[0]}.")
        if status == 404:  # neither address knows sessions
            self.server.say(TARGET, NO_INTEGRATION)

    do_GET = do_POST = do_PUT = do_DELETE = handle_request


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128  # agents can call many tools at once

    def __init__(self, port, token, shared, sets, supervisor=SUPERVISOR, tool_sets=tool_sets):
        self.token, self.supervisor, self.tool_sets = token, supervisor, tool_sets
        self.shared, self.sets = shared, sets  # a name or an ID for each slug
        self.ids = {}
        self.said, self.lock = {}, threading.Lock()
        super().__init__(("127.0.0.1", port), McpGate)

    def say(self, about, text):
        """Log this, unless it was the last thing said about it."""
        with self.lock:
            if self.said.get(about) == text:
                return
            self.said[about] = text
            print(text, flush=True)

    def find(self, slug, wrong=None):
        """The ID of an app's tools, but not from memory if that is the wrong one.

        A name lasts longer: adding an app anew changes the ID.
        """
        known_id = self.ids.get(slug)
        if known_id and known_id != wrong:
            return known_id
        name = self.sets[slug]
        try:
            known = self.tool_sets(self.supervisor, self.token)
            known = {key: str(title) for key, title in known if ID.fullmatch(str(key))}
        except (OSError, WebSocketException, LookupError, TypeError, ValueError) as error:
            reason = "Home Assistant does not answer"
            self.say(slug, f"{reason}, so {quoted(name)} has to wait: {type(error).__name__}")
            raise NotFound(reason, 502) from None
        found = [name] if name in known else []
        found = found or [key for key in known if known[key].casefold() == name.casefold()]
        if len(found) != 1:
            if found:
                reason = f"{quoted(name)} is more than one. Use an ID: {', '.join(found)}"
            else:
                reason = f"Home Assistant has no AI tools called {quoted(name)}"
                names = ", ".join(map(quoted, known.values())) or "none"
            self.say(slug, reason if found else f"{reason}. It has: {names}")
            raise NotFound(reason, 404)
        self.say(slug, f"found {quoted(known[found[0]])} in Home Assistant")
        self.ids[slug] = found[0]
        return found[0]

    def find_all(self):
        """At the start, so that the log soon tells of a wrong name."""
        for slug in self.sets:
            try:
                self.find(slug)
            except NotFound:
                pass


def main():
    token = os.environ.pop("SUPERVISOR_TOKEN", "")
    if not token:
        sys.exit("the gate needs the token")
    port, shared, *sets = sys.argv[1:]
    sets = dict(line.split(" ", 1) for line in sets)
    with Server(int(port), token, shared == "on", sets) as server:
        print("ready", flush=True)
        threading.Thread(target=server.find_all, daemon=True).start()
        server.serve_forever()


if __name__ == "__main__":
    main()
