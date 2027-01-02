"""Lets agents use the `ha` command without the Supervisor's token.

`ha` talks to a Unix socket here. What the rules below allow goes on to Supervisor with
the token, which agents never see. The rules keep agents from getting the token, from
raising this app's rights, and from stopping it. They are no cage for a hostile agent:
see docs/superpowers/specs/2026-12-30-more-access-design.md.

Environment: SUPERVISOR_TOKEN, and HA_GATE_SELF, this app's slug.
Argument: the socket's path. Its folder decides who may use it.
"""

import http.client
import json
import os
import re
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler
from socketserver import ThreadingUnixStreamServer

SUPERVISOR = ("supervisor", 80)
MAX_BODY = 1024 * 1024
# No ".", "..", empty part or second spelling, so that Supervisor cannot read a path
# differently from the rules. Of what `ha` escapes, only a space, brackets and a comma
# may come, which are in the names of some logs and in no rule.
PLAIN = re.compile(r"(?:/(?!\.{1,2}(?:/|$))(?:[A-Za-z0-9._:@+=~-]|%2[089C]|%5[BD])+)+")


class Refused(Exception):
    pass


def as_object(body, what):
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        raise Refused(f"{what} needs a JSON object")
    return data


def check(method, path, body, own):
    """Return the body to send, or raise Refused. `own` is this app's slug."""
    if not PLAIN.fullmatch(path):
        raise Refused("this is not a plain path")
    parts = path[1:].split("/")
    if parts[0] == "v2":
        parts = parts[1:]
    parts += [""] * (4 - len(parts))
    section, item, action = parts[:3]

    if section in ("core", "homeassistant") and item in ("api", "websocket"):
        raise Refused("Home Assistant's own API is not available here. Use the ha-mcp tools")
    if section == "ingress":
        raise Refused("other apps' pages are not available here")

    if section in ("addons", "apps"):
        if action == "security":
            raise Refused("only the user can change an app's Protection mode")
        # `ha` cannot do this either. It could give an agent the login of an SSH app.
        if method != "GET" and action == "options":
            raise Refused("only the user can change the options of apps")
        if method != "GET" and item in ("self", own) and action in ("stop", "uninstall"):
            raise Refused("only the user can stop or uninstall T3rminal")

    if section == "supervisor" and item == "options" and body:
        # Opens a port that gives whoever reaches it full control, without a password.
        data = as_object(body, "This")
        if any(data.get(key, False) is not False for key in ("debug", "debug_block")):
            raise Refused("Supervisor's debug mode would open the whole machine to all apps")
        return json.dumps(data).encode()

    if section == "mounts" and (method == "PUT" or method == "POST" and not item):
        # The drive with the backups could be added again, as a share that agents can read.
        raise Refused("only the user can add or change network drives and disks")

    if section == "backups":
        if action == "download" or item == "new" and action == "upload":
            raise Refused("backups can be made and restored here, but not copied in or out")
        if action == "restore":
            if parts[3] != "partial":
                raise Refused(
                    "a full restore also removes apps that are not in the backup. Name what to "
                    "restore: --app, --folders or --homeassistant"
                )
            data = as_object(body, "A restore")
            # v1 reads "addons" and v2 "apps". Neither may hold anything but names.
            for names in (data.get("addons", []), data.get("apps", [])):
                if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
                    raise Refused("name the apps to restore in a list")
                if {"self", own} & set(names):
                    raise Refused("only the user can restore T3rminal")
            # What was checked, not what came: a key given twice could be read differently.
            return json.dumps(data).encode()
    return body


class Gate(BaseHTTPRequestHandler):
    """One request for each connection, which is what HTTP/1.0, the default here, means."""

    # Not Content-Type: it also says how to decode the body, and could make Supervisor read
    # another body than the one that was checked.
    passed_on = ("Accept", "Range", "User-Agent")
    passed_on_prefixes = ()  # in lower case

    def handle_request(self):
        path, _, query = self.path.partition("?")
        try:
            body = self.read_body()
            if not re.fullmatch(r"[\x21\x22\x24-\x7e]*", query):  # printable, and no "#"
                raise Refused("this is not a plain query")
            body = check(self.command, path, body, self.server.own)
        except Refused as reason:
            # Other paths could write into the log what an agent likes.
            shown = path if PLAIN.fullmatch(path) else "(not a plain path)"
            print(f"refused: {self.command} {shown}", flush=True)
            self.answer(403, f"T3rminal refuses this: {reason}.")
            return
        if self.command != "GET":
            print(f"{self.command} {path}", flush=True)
        self.pass_on(body)

    do_GET = do_POST = do_PUT = do_DELETE = handle_request

    def read_body(self):
        if "Transfer-Encoding" in self.headers:
            raise Refused("send the body with its length")
        length = self.headers.get("Content-Length", "0")
        if not re.fullmatch(r"[0-9]{1,9}", length) or int(length) > MAX_BODY:
            raise Refused("the body is too long")
        return self.rfile.read(int(length))

    def pass_on(self, body, target=None, keep=None):
        """Send the request to Supervisor and its answer back. Returns the answer's status.

        An answer with the status `keep` does not go back: the caller has to answer.
        """
        headers = {name: self.headers[name] for name in self.passed_on if name in self.headers}
        for name, value in self.headers.items():
            if name.lower().startswith(self.passed_on_prefixes):
                headers[name] = value
        headers["Authorization"] = f"Bearer {self.server.token}"
        headers["Connection"] = "close"
        if body:
            headers["Content-Type"] = "application/json"  # as `ha` always sends
        upstream = http.client.HTTPConnection(*self.server.supervisor, timeout=10)
        try:
            upstream.connect()
            # `ha` decides how long it waits: an update takes minutes, and a log that is
            # followed never ends.
            sock = upstream.sock
            sock.settimeout(None)
            threading.Thread(target=self.hang_up_with_client, args=(sock,), daemon=True).start()
            upstream.request(self.command, target or self.path, body or None, headers)
            response = upstream.getresponse()
        except (OSError, http.client.HTTPException, ValueError) as error:
            print(f"Supervisor does not answer: {type(error).__name__}", flush=True)
            self.answer(502, "Supervisor does not answer.")
            return 502
        finally:
            upstream.close()  # the response keeps its own hold on the connection
        with response:
            if response.status == keep:
                return keep
            self.send_response(response.status)
            for name in ("Content-Type", "Content-Length", "Mcp-Session-Id"):
                if name in response.headers:
                    self.send_header(name, response.headers[name])
            self.end_headers()
            try:
                while data := response.read1(65536):
                    self.wfile.write(data)
            except (OSError, http.client.HTTPException):
                pass  # one of the two is gone
        return response.status

    def hang_up_with_client(self, sock):
        """Without this, a log that nobody follows any more would stay open."""
        try:
            self.connection.recv(1)
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def answer(self, status, message):
        payload = json.dumps({"result": "error", "message": message}).encode()
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except OSError:
            pass

    def log_message(self, *args):
        pass  # handle_request logs what matters


class Server(ThreadingUnixStreamServer):
    daemon_threads = True
    request_queue_size = 32

    def __init__(self, path, token, own, supervisor=SUPERVISOR):
        self.token, self.own, self.supervisor = token, own, supervisor
        super().__init__(path, Gate)


def main():
    token, own = os.environ.pop("SUPERVISOR_TOKEN", ""), os.environ.pop("HA_GATE_SELF", "")
    if not token or not own:
        sys.exit("the gate needs the token and this app's slug")
    os.umask(0o117)  # the socket is for the gate and its folder's group
    with Server(sys.argv[1], token, own) as server:
        print("ready", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
