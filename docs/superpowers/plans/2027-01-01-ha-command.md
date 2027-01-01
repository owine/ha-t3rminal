# `ha` command implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** An option gives agents the full `ha` command, also while Home Assistant is down, without giving them the Supervisor's token.

**Architecture:** The official `ha` program goes into the image, behind a small script of the same name. It talks to a **gate**, a Python program that runs as its own user `hagate` and listens on a Unix socket only `t3` may open. The gate checks each request against the rules in the [design](../specs/2026-12-30-more-access-design.md) and passes it on to Supervisor with the token. With the option off there is no gate and no socket.

**Tech stack:** Python 3.13 (standard library only), s6-overlay, bashio, Docker. Home Assistant CLI 6.2.0.

Everything below was built and run in a scratch copy on 2027-01-01: 95 container checks and all unit tests pass. 49 changes that each break one rule were tried, and the tests notice all of them. (The review of the pull request then added square brackets to the names a path may hold, and a test for a client that leaves early: 15 tests, 51 changes.) Not yet tried: a real Supervisor, and GitHub's machines with `apparmor.txt`.

## Differences from the design

- **New rule:** the gate refuses `debug` and `debug_block` in Supervisor's options. Supervisor then opens port 33333 to all apps after its next restart, without a password (`debugpy.listen` in its `bootstrap.py`). `ha supervisor options --debug=true` does that, so one command would undo every other rule.
- **New rule:** the gate refuses to add or change network drives and disks, so `ha mounts add` and `ha mounts update` do not work for agents. Looking at the drive's purpose is not enough: the drive with the backups can be added a second time as a share, which agents can read and write in `/share`. Listing, reloading and removing drives works.
- **New rule:** the gate refuses to change the options of any app, not only T3rminal's. `ha` has no command for that, and it could give an agent the login of an SSH app.
- **Bodies:** the gate sends the JSON it checked and sets `Content-Type` itself. A review showed why: with `charset=utf-7`, the gate read `+AGQ-ebug` where Supervisor read `debug`. The same trick hid T3rminal's name in a restore. Keep this if the gate ever changes.
- **The script sets `SUPERVISOR_SOCKET`**, not T3's service. It then also works in T3's terminals, whatever their environment holds.
- **Codex in `workspace-write` cannot use `ha`**, because its own sandbox blocks sockets. It has to ask to run it outside. This is documented, not worked around.

## Files

| File | Job |
|---|---|
| `t3rminal/rootfs/usr/lib/t3-app/ha_gate.py` (new) | The gate: rules, and passing on |
| `tests/test_ha_gate.py` (new) | Every rule in several spellings, and what must still pass |
| `t3rminal/rootfs/etc/s6-overlay/s6-rc.d/ha-gate/` (new) | The service |
| `t3rminal/rootfs/usr/local/bin/ha` (new) | What agents call |
| `t3rminal/Dockerfile` | The program and the user `hagate` (61002) |
| `t3rminal/config.yaml`, `translations/en.yaml`, `init` | The option `enable_ha_cli` |
| `tests/container.sh`, `tests/stub_supervisor.py`, `tests/run.sh` | The stub now also answers over HTTP and prints what arrives |

## Conventions

- **ASK** marks what needs the user's yes: pushing, pull requests, merging, releases, their Home Assistant.
- Commits are signed through 1Password. If signing fails, ask the user to unlock it, and never commit unsigned.
- The repository is public: no names, addresses or file names from the user's Home Assistant.

---

### Task 1: The gate

Branch `feat/ha-cli` from `main`.

**Files:**
- Create: `t3rminal/rootfs/usr/lib/t3-app/ha_gate.py`
- Test: `tests/test_ha_gate.py`, `tests/run.sh`

- [x] **Step 1: Write the failing tests**

````diff
diff --git a/tests/run.sh b/tests/run.sh
index a7281db..f955bbd 100755
--- a/tests/run.sh
+++ b/tests/run.sh
@@ -22,4 +22,5 @@ suite() {
 suite rules python3 -B /tests/test_config_access.py &
 suite register python3 -B /tests/test_register_ha_mcp.py &
+suite gate python3 -B /tests/test_ha_gate.py &
 suite logs python3 -B /tests/test_log_filter.py &
 suite updates python3 -B /tests/test_debian_updates.py &
diff --git a/tests/test_ha_gate.py b/tests/test_ha_gate.py
new file mode 100644
index 0000000..53bd7ee
--- /dev/null
+++ b/tests/test_ha_gate.py
@@ -0,0 +1,240 @@
+import json
+import socket
+import sys
+import tempfile
+import threading
+import unittest
+from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
+from pathlib import Path
+
+sys.path.insert(0, "/usr/lib/t3-app")
+import ha_gate
+
+OWN = "0a1b2c3d_t3rminal"
+
+
+class Supervisor(BaseHTTPRequestHandler):
+    """Records what arrives. /core/logs/follow sends a line and waits for the other side."""
+
+    def do_GET(self):
+        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
+        self.server.seen.append((self.command, self.path, dict(self.headers), body))
+        if self.path == "/core/logs/follow":
+            self.send_response(200)
+            self.send_header("Content-Type", "text/plain")
+            self.end_headers()
+            self.wfile.write(b"first\n")
+            self.server.go_on.wait(5)
+            self.wfile.write(b"second\n")
+            self.connection.settimeout(5)
+            self.server.hung_up = self.connection.recv(1) == b""
+            self.server.done.set()
+            return
+        payload = b'{"result": "ok", "data": {}}'
+        self.send_response(404 if self.path == "/missing" else 200)
+        self.send_header("Content-Type", "application/json")
+        self.send_header("Content-Length", str(len(payload)))
+        self.end_headers()
+        self.wfile.write(payload)
+
+    do_POST = do_PUT = do_DELETE = do_GET
+
+    def log_message(self, *args):
+        pass
+
+
+class Gate(unittest.TestCase):
+    def setUp(self):
+        self.supervisor = ThreadingHTTPServer(("127.0.0.1", 0), Supervisor)
+        self.supervisor.daemon_threads = True
+        self.supervisor.seen = []
+        self.supervisor.go_on, self.supervisor.done = threading.Event(), threading.Event()
+        folder = tempfile.TemporaryDirectory()
+        self.addCleanup(folder.cleanup)
+        self.path = str(Path(folder.name) / "socket")
+        self.gate = ha_gate.Server(self.path, "the-token", OWN, self.supervisor.server_address)
+        for server in (self.supervisor, self.gate):
+            threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
+            self.addCleanup(server.server_close)
+            self.addCleanup(server.shutdown)
+
+    def connect(self, data):
+        client = socket.socket(socket.AF_UNIX)
+        self.addCleanup(client.close)
+        client.settimeout(5)
+        client.connect(self.path)
+        client.sendall(data)
+        return client
+
+    def send(self, method, path, body=None, headers=""):
+        """Return status and message or body. The request is written by hand, to send odd ones."""
+        data = body if isinstance(body, bytes) else json.dumps(body).encode() if body else b""
+        if data:
+            headers += f"Content-Length: {len(data)}\r\n"
+        start = f"{method} {path} HTTP/1.1\r\nHost: x\r\n{headers}\r\n"
+        client = self.connect(start.encode() + data)
+        answer = b""
+        while part := client.recv(65536):
+            answer += part
+        head, _, payload = answer.partition(b"\r\n\r\n")
+        return int(head.split()[1]), payload.decode()
+
+    def assertRefused(self, method, path, body=None, headers=""):
+        with self.subTest(method=method, path=path, body=body):
+            self.supervisor.seen.clear()
+            status, answer = self.send(method, path, body, headers)
+            self.assertEqual(status, 403)
+            self.assertEqual(json.loads(answer)["result"], "error")
+            self.assertEqual(self.supervisor.seen, [])
+
+    def assertPasses(self, method, path, body=None):
+        with self.subTest(method=method, path=path, body=body):
+            self.supervisor.seen.clear()
+            self.assertEqual(self.send(method, path, body)[0], 200)
+            [(seen_method, seen_path, headers, seen_body)] = self.supervisor.seen
+            self.assertEqual((seen_method, seen_path), (method, path))
+            self.assertEqual(headers["Authorization"], "Bearer the-token")
+            self.assertEqual(json.loads(seen_body) if body else seen_body, body or b"")
+
+    def test_passes_on_what_ha_needs(self):
+        for method, path in [
+            ("GET", "/core/info"), ("GET", "/core/logs"), ("GET", "/core/logs/boots/-1"),
+            ("GET", "/host/logs/identifiers/NetworkManager"), ("GET", "/addons"),
+            ("GET", "/addons/self/info"), ("GET", f"/addons/{OWN}/logs"), ("GET", "/v2/apps"),
+            ("POST", "/core/check"), ("POST", "/core/restart"), ("POST", "/core/stop"),
+            ("POST", "/addons/core_ssh/stop"), ("POST", f"/addons/{OWN}/restart"),
+            ("POST", "/host/reboot"), ("POST", "/backups/new/full"),
+            ("DELETE", "/backups/1234abcd"),
+            ("GET", "/backups/1234abcd/info"), ("GET", "/core/logs?lines=5&no_colors"),
+        ]:
+            self.assertPasses(method, path)
+        self.assertPasses("POST", "/supervisor/options", {"channel": "stable"})
+        self.assertPasses("POST", "/mounts/options", {"default_backup_mount": "nas"})
+        self.assertPasses("POST", "/supervisor/options")
+        # As `ha` escapes "(udev-worker)" and "my, log".
+        self.assertPasses("GET", "/host/logs/identifiers/%28udev-worker%29")
+        self.assertPasses("GET", "/host/logs/identifiers/my%2C%20log")
+
+    def test_refuses_home_assistants_own_api(self):
+        for start in ("/core", "/homeassistant", "/v2/core", "/v2/homeassistant"):
+            for end in ("/api", "/api/", "/api/states", "/api/config/auth/create", "/websocket"):
+                self.assertRefused("GET", start + end)
+        self.assertRefused("POST", "/core/api/services/light/turn_on", {})
+        self.assertRefused("GET", "/ingress/panels")
+        self.assertRefused("POST", "/v2/ingress/session")
+
+    def test_refuses_other_spellings(self):
+        for path in (
+            "/core%2Fapi/states", "/core/%61pi/states", "/core/%2561pi", "//core/api",
+            "/core/%2e%2e/api", "/core/%2E/api", "/core/info%2f..", "/core/info%2c",
+            "/core/info%0a", "/core/info%2", "/core/info%", "/core/info%3Fa", "/core/info%23a",
+            "/core//api/states",
+            "/core/./api", "/core/logs/../api/states", "/./core/api", "/../core/api", "/core/api;x",
+            "/core\\api", "/core/api#x", "/core/info#x", "http://supervisor/core/api/states",
+            "supervisor/core/api", "/addons/%73elf/stop", "/core/info/", "*", "/",
+            "/core/info?a#/../api",
+        ):
+            self.assertRefused("GET", path)
+
+    def test_refuses_changes_to_apps_and_to_t3rminal(self):
+        for base in ("/addons", "/v2/apps"):
+            for app in ("self", OWN):
+                for action in ("options", "stop", "uninstall"):
+                    self.assertRefused("POST", f"{base}/{app}/{action}", {})
+        for app in ("/addons/core_ssh", "/v2/apps/core_ssh", "/addons/self"):
+            self.assertRefused("POST", f"{app}/security", {"protected": False})
+            self.assertRefused("POST", f"{app}/options", {"options": {"password": "x"}})
+
+    def test_refuses_supervisors_debug_mode(self):
+        for body in ({"debug": True}, {"channel": "beta", "debug_block": "on"}, b"[]", b"x"):
+            self.assertRefused("POST", "/supervisor/options", body)
+        self.assertRefused("POST", "/v2/supervisor/options", {"debug": True})
+        self.assertPasses("POST", "/supervisor/options", {"debug": False})
+
+    def test_says_itself_how_to_read_a_body(self):
+        """Supervisor would decode it as told: in UTF-7, +AGQ- is a "d" that the rules miss."""
+        for path, body in (
+            ("/supervisor/options", b'{"+AGQ-ebug": true}'),
+            ("/backups/1234abcd/restore/partial", b'{"addons": ["+ADA-a1b2c3d_t3rminal"]}'),
+            ("/core/options", b"{}"),
+        ):
+            self.supervisor.seen.clear()
+            self.send("POST", path, body, "Content-Type: application/json; charset=utf-7\r\n"
+                      "Content-Encoding: deflate\r\n")
+            headers = self.supervisor.seen[0][2]
+            self.assertEqual(headers["Content-Type"], "application/json")
+            self.assertNotIn("Content-Encoding", headers)
+
+    def test_only_the_user_adds_and_changes_drives(self):
+        """The drive with the backups could be added a second time, as a share."""
+        for start in ("/mounts", "/v2/mounts"):
+            self.assertRefused("POST", start, {"name": "x", "usage": "share", "type": "cifs"})
+            self.assertRefused("PUT", f"{start}/nas", {"usage": "media", "type": "cifs"})
+        self.assertPasses("GET", "/mounts")
+        self.assertPasses("POST", "/mounts/nas/reload")
+        self.assertPasses("DELETE", "/mounts/nas")
+
+    def test_refuses_to_copy_backups(self):
+        for start in ("/backups", "/v2/backups"):
+            self.assertRefused("GET", f"{start}/1234abcd/download")
+            self.assertRefused("POST", f"{start}/new/upload", b"x")
+
+    def test_restores_only_what_is_named_and_not_t3rminal(self):
+        for start, key in (("/backups", "addons"), ("/v2/backups", "apps")):
+            full, partial = f"{start}/1234abcd/restore/full", f"{start}/1234abcd/restore/partial"
+            self.assertRefused("POST", full)
+            self.assertRefused("POST", full, {"password": "x"})
+            for odd in ("/restore", "/restore/other"):
+                self.assertRefused("POST", f"{start}/1234abcd{odd}", {key: ["core_ssh"]})
+            for names in ([OWN], ["core_ssh", OWN], ["self"], OWN, {OWN: 1}, [[OWN]], [None], None):
+                self.assertRefused("POST", partial, {key: names})
+            for body in (None, b"", b"{", b"[]", b'"x"', b"\xff", b"[" * 100000):
+                self.assertRefused("POST", partial, body)
+            self.assertPasses("POST", partial, {key: ["core_ssh"], "homeassistant": True})
+            self.assertPasses("POST", partial, {"folders": ["share"]})
+
+    def test_sends_the_restore_it_checked(self):
+        body = f'{{"addons": ["{OWN}"], "addons": ["core_ssh"]}}'.encode()
+        self.assertEqual(self.send("POST", "/backups/1234abcd/restore/partial", body)[0], 200)
+        self.assertEqual(self.supervisor.seen[0][3], b'{"addons": ["core_ssh"]}')
+
+    def test_nothing_can_follow_or_hide_in_a_request(self):
+        second = b"GET /core/api/states HTTP/1.1\r\nHost: x\r\n\r\n"
+        self.connect(b"GET /core/info HTTP/1.1\r\nHost: x\r\n\r\n" + second).recv(9)
+        self.send("GET", "/core/info", second)
+        self.assertEqual({path for _, path, _, _ in self.supervisor.seen}, {"/core/info"})
+        self.assertRefused("POST", "/core/check", None, "Transfer-Encoding: chunked\r\n")
+        for length in ("-1", "+5", "0x5", "9999999", "1" * 30):
+            self.assertRefused("POST", "/core/check", None, f"Content-Length: {length}\r\n")
+
+    def test_passes_on_few_headers(self):
+        self.send("GET", "/core/logs", None, "Range: entries=:-9:\r\nAccept: text/x-log\r\n"
+                  "Authorization: Bearer other\r\nX-Supervisor-Token: other\r\n"
+                  "Upgrade: websocket\r\n")
+        headers = self.supervisor.seen[0][2]
+        self.assertEqual(headers["Range"], "entries=:-9:")
+        self.assertEqual(headers["Accept"], "text/x-log")
+        self.assertEqual(headers["Authorization"], "Bearer the-token")
+        self.assertFalse({"X-Supervisor-Token", "Upgrade"} & headers.keys())
+
+    def test_passes_on_errors(self):
+        self.assertEqual(self.send("GET", "/missing")[0], 404)
+        self.gate.supervisor = ("127.0.0.1", 1)
+        status, answer = self.send("GET", "/core/info")
+        self.assertEqual((status, json.loads(answer)["result"]), (502, "error"))
+
+    def test_followed_log_arrives_at_once_and_ends_with_the_client(self):
+        client = self.connect(b"GET /core/logs/follow HTTP/1.1\r\nHost: x\r\n\r\n")
+        answer = b""
+        while b"first\n" not in answer:
+            answer += client.recv(1000)
+        self.assertNotIn(b"second", answer)
+        self.supervisor.go_on.set()
+        self.assertEqual(client.recv(1000), b"second\n")
+        client.close()
+        self.assertTrue(self.supervisor.done.wait(5))
+        self.assertTrue(self.supervisor.hung_up)
+
+
+if __name__ == "__main__":
+    unittest.main(buffer=True)
````

- [x] **Step 2: See them fail.** Run: `tests/run.sh`
  Expected: `== FAIL gate` with `ModuleNotFoundError: No module named 'ha_gate'`. The other suites pass.

- [x] **Step 3: Write the gate**

````diff
diff --git a/t3rminal/rootfs/usr/lib/t3-app/ha_gate.py b/t3rminal/rootfs/usr/lib/t3-app/ha_gate.py
new file mode 100644
index 0000000..4dd9e02
--- /dev/null
+++ b/t3rminal/rootfs/usr/lib/t3-app/ha_gate.py
@@ -0,0 +1,210 @@
+"""Lets agents use the `ha` command without the Supervisor's token.
+
+`ha` talks to a Unix socket here. What the rules below allow goes on to Supervisor with
+the token, which agents never see. The rules keep agents from getting the token, from
+raising this app's rights, and from stopping it. They are no cage for a hostile agent:
+see docs/superpowers/specs/2026-12-30-more-access-design.md.
+
+Environment: SUPERVISOR_TOKEN, and HA_GATE_SELF, this app's slug.
+Argument: the socket's path. Its folder decides who may use it.
+"""
+
+import http.client
+import json
+import os
+import re
+import socket
+import sys
+import threading
+from http.server import BaseHTTPRequestHandler
+from socketserver import ThreadingUnixStreamServer
+
+SUPERVISOR = ("supervisor", 80)
+MAX_BODY = 1024 * 1024
+# No ".", "..", empty part or second spelling, so that Supervisor cannot read a path
+# differently from the rules. Of what `ha` escapes, only a space, brackets and a comma
+# may come, which are in the names of some logs and in no rule.
+PLAIN = re.compile(r"(?:/(?!\.{1,2}(?:/|$))(?:[A-Za-z0-9._:@+=~-]|%2[089C])+)+")
+# Not Content-Type: it also says how to decode the body, and could make Supervisor read
+# another body than the one that was checked.
+PASSED_ON = ("Accept", "Range", "User-Agent")
+
+
+class Refused(Exception):
+    pass
+
+
+def as_object(body, what):
+    try:
+        data = json.loads(body)
+    except (ValueError, RecursionError):
+        data = None
+    if not isinstance(data, dict):
+        raise Refused(f"{what} needs a JSON object")
+    return data
+
+
+def check(method, path, body, own):
+    """Return the body to send, or raise Refused. `own` is this app's slug."""
+    if not PLAIN.fullmatch(path):
+        raise Refused("this is not a plain path")
+    parts = path[1:].split("/")
+    if parts[0] == "v2":
+        parts = parts[1:]
+    parts += [""] * (4 - len(parts))
+    section, item, action = parts[:3]
+
+    if section in ("core", "homeassistant") and item in ("api", "websocket"):
+        raise Refused("Home Assistant's own API is not available here. Use the ha-mcp tools")
+    if section == "ingress":
+        raise Refused("other apps' pages are not available here")
+
+    if section in ("addons", "apps"):
+        if action == "security":
+            raise Refused("only the user can change an app's Protection mode")
+        # `ha` cannot do this either. It could give an agent the login of an SSH app.
+        if method != "GET" and action == "options":
+            raise Refused("only the user can change the options of apps")
+        if method != "GET" and item in ("self", own) and action in ("stop", "uninstall"):
+            raise Refused("only the user can stop or uninstall T3rminal")
+
+    if section == "supervisor" and item == "options" and body:
+        # Opens a port that gives whoever reaches it full control, without a password.
+        data = as_object(body, "This")
+        if any(data.get(key, False) is not False for key in ("debug", "debug_block")):
+            raise Refused("Supervisor's debug mode would open the whole machine to all apps")
+        return json.dumps(data).encode()
+
+    if section == "mounts" and (method == "PUT" or method == "POST" and not item):
+        # The drive with the backups could be added again, as a share that agents can read.
+        raise Refused("only the user can add or change network drives and disks")
+
+    if section == "backups":
+        if action == "download" or item == "new" and action == "upload":
+            raise Refused("backups can be made and restored here, but not copied in or out")
+        if action == "restore":
+            if parts[3] != "partial":
+                raise Refused(
+                    "a full restore also removes apps that are not in the backup. Name what to "
+                    "restore: --app, --folders or --homeassistant"
+                )
+            data = as_object(body, "A restore")
+            # v1 reads "addons" and v2 "apps". Neither may hold anything but names.
+            for names in (data.get("addons", []), data.get("apps", [])):
+                if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
+                    raise Refused("name the apps to restore in a list")
+                if {"self", own} & set(names):
+                    raise Refused("only the user can restore T3rminal")
+            # What was checked, not what came: a key given twice could be read differently.
+            return json.dumps(data).encode()
+    return body
+
+
+class Gate(BaseHTTPRequestHandler):
+    """One request for each connection, which is what HTTP/1.0, the default here, means."""
+
+    def handle_request(self):
+        path, _, query = self.path.partition("?")
+        try:
+            body = self.read_body()
+            if not re.fullmatch(r"[\x21\x22\x24-\x7e]*", query):  # printable, and no "#"
+                raise Refused("this is not a plain query")
+            body = check(self.command, path, body, self.server.own)
+        except Refused as reason:
+            # Other paths could write into the log what an agent likes.
+            shown = path if PLAIN.fullmatch(path) else "(not a plain path)"
+            print(f"refused: {self.command} {shown}", flush=True)
+            self.answer(403, f"T3rminal refuses this: {reason}.")
+            return
+        if self.command != "GET":
+            print(f"{self.command} {path}", flush=True)
+        self.pass_on(body)
+
+    do_GET = do_POST = do_PUT = do_DELETE = handle_request
+
+    def read_body(self):
+        if "Transfer-Encoding" in self.headers:
+            raise Refused("send the body with its length")
+        length = self.headers.get("Content-Length", "0")
+        if not re.fullmatch(r"[0-9]{1,9}", length) or int(length) > MAX_BODY:
+            raise Refused("the body is too long")
+        return self.rfile.read(int(length))
+
+    def pass_on(self, body):
+        headers = {name: self.headers[name] for name in PASSED_ON if name in self.headers}
+        headers["Authorization"] = f"Bearer {self.server.token}"
+        headers["Connection"] = "close"
+        if body:
+            headers["Content-Type"] = "application/json"  # as `ha` always sends
+        upstream = http.client.HTTPConnection(*self.server.supervisor, timeout=10)
+        try:
+            upstream.connect()
+            # `ha` decides how long it waits: an update takes minutes, and a log that is
+            # followed never ends.
+            sock = upstream.sock
+            sock.settimeout(None)
+            threading.Thread(target=self.hang_up_with_client, args=(sock,), daemon=True).start()
+            upstream.request(self.command, self.path, body or None, headers)
+            response = upstream.getresponse()
+        except (OSError, http.client.HTTPException, ValueError) as error:
+            print(f"Supervisor does not answer: {type(error).__name__}", flush=True)
+            self.answer(502, "Supervisor does not answer.")
+            return
+        finally:
+            upstream.close()  # the response keeps its own hold on the connection
+        with response:
+            self.send_response(response.status)
+            for name in ("Content-Type", "Content-Length"):
+                if name in response.headers:
+                    self.send_header(name, response.headers[name])
+            self.end_headers()
+            try:
+                while data := response.read1(65536):
+                    self.wfile.write(data)
+            except (OSError, http.client.HTTPException):
+                pass  # one of the two is gone
+
+    def hang_up_with_client(self, sock):
+        """Without this, a log that nobody follows any more would stay open."""
+        try:
+            self.connection.recv(1)
+            sock.shutdown(socket.SHUT_RDWR)
+        except OSError:
+            pass
+
+    def answer(self, status, message):
+        payload = json.dumps({"result": "error", "message": message}).encode()
+        try:
+            self.send_response(status)
+            self.send_header("Content-Type", "application/json")
+            self.send_header("Content-Length", str(len(payload)))
+            self.end_headers()
+            self.wfile.write(payload)
+        except OSError:
+            pass
+
+    def log_message(self, *args):
+        pass  # handle_request logs what matters
+
+
+class Server(ThreadingUnixStreamServer):
+    daemon_threads = True
+    request_queue_size = 32
+
+    def __init__(self, path, token, own, supervisor=SUPERVISOR):
+        self.token, self.own, self.supervisor = token, own, supervisor
+        super().__init__(path, Gate)
+
+
+def main():
+    token, own = os.environ.pop("SUPERVISOR_TOKEN", ""), os.environ.pop("HA_GATE_SELF", "")
+    if not token or not own:
+        sys.exit("the gate needs the token and this app's slug")
+    os.umask(0o117)  # the socket is for the gate and its folder's group
+    with Server(sys.argv[1], token, own) as server:
+        print("ready", flush=True)
+        server.serve_forever()
+
+
+if __name__ == "__main__":
+    main()
````

- [x] **Step 4: See them pass.** Run: `tests/run.sh`
  Expected: `== PASS gate`, `Ran 14 tests`, and every other suite passes.

- [x] **Step 5: Commit**

```bash
git add t3rminal/rootfs/usr/lib/t3-app/ha_gate.py tests/test_ha_gate.py tests/run.sh
git commit -m "feat: add a gate between agents and Supervisor"
```

### Task 2: The option, the service and the command

**Files:**
- Create: `t3rminal/rootfs/etc/s6-overlay/s6-rc.d/ha-gate/{run,type}`, `t3rminal/rootfs/etc/s6-overlay/s6-rc.d/ha-gate/dependencies.d/first-pass` (empty), `t3rminal/rootfs/etc/s6-overlay/user-bundles.d/user/contents.d/ha-gate` (empty), `t3rminal/rootfs/usr/local/bin/ha`, `t3rminal/licenses/ha-cli-LICENSE`
- Modify: `t3rminal/Dockerfile`, `t3rminal/config.yaml`, `t3rminal/translations/en.yaml`, `t3rminal/rootfs/usr/lib/t3-app/init`, `t3rminal/licenses/THIRD_PARTY_NOTICES.md`
- Test: `tests/container.sh`, `tests/stub_supervisor.py`

- [x] **Step 1: Write the failing checks**

````diff
diff --git a/tests/container.sh b/tests/container.sh
index 9f4562d..5f6793f 100755
--- a/tests/container.sh
+++ b/tests/container.sh
@@ -94,4 +94,7 @@ default() {
         check "agents cannot read $file" denied "$(as_t3 cat "$file" 2>/dev/null || echo denied)"
     done
+    check "the ha command is off, and says so" "ha: off. 1" \
+        "$(as_t3 sh -c 'ha core info 2>&1; echo $?' | sed 's/ The user.*//' | xargs)"
+    check "without a gate" "" "$(root sh -c 'ls -d /run/t3-app/ha 2>/dev/null; pgrep -f "[h]a_gate.py"')"
     check "agents cannot see other apps' folders" denied "$(as_t3 ls /app_configs 2>/dev/null || echo denied)"
     check "Git works in repositories below /config" /config/packages "$(root git init -q /config/packages &&
@@ -284,4 +287,52 @@ other_apps() {
 }
 
+ha_cli() {
+    start
+    until_ok 90 t3_answers
+    until_ok 20 as_t3 ha core info
+    check "agents can use ha" "version: 2026.12.4" "$(as_t3 ha core info)"
+    check "also from T3, whose environment names Supervisor's socket" 2026.12.4 "$(as_t3 env \
+        SUPERVISOR_SOCKET=/run/supervisor/api/supervisor.sock ha core info --raw-json | jq -r .data.version)"
+    check "a log that is followed arrives line by line" "line 0" \
+        "$(as_t3 timeout 2 ha core logs --follow 2>&1 | head -n 1)"
+    check "it restarts Home Assistant" 0 "$(as_t3 ha core restart --no-progress >/dev/null; echo $?)"
+    for command in "apps stop self" "apps stop 0a1b2c3d_t3rminal" "apps uninstall 0a1b2c3d_t3rminal" \
+        "mounts add x --type nfs --server nas --path /backups --usage share" \
+        "backups restore 1234abcd" "backups restore 1234abcd --app 0a1b2c3d_t3rminal" \
+        "supervisor options --debug=true"; do
+        # shellcheck disable=SC2086
+        check "but not: ha $command" "1 refused" \
+            "$(as_t3 ha $command --no-progress >"$logs/ha" 2>&1; echo $?) $(grep -o 'T3rminal refuses' "$logs/ha" | sed 's/.* //; s/refuses/refused/')"
+    done
+    check "it restores another app" 0 \
+        "$(as_t3 ha backups restore 1234abcd --app core_ssh --no-progress >/dev/null; echo $?)"
+    check "it follows a log whose name needs escaping" "line 0" "$(as_t3 timeout 2 \
+        ha host logs --identifier "(udev-worker)" --follow 2>&1 | head -n 1)"
+    # Docker can be late with the last lines.
+    until_ok 10 sh -c "docker logs $p-supervisor 2>&1 | grep -q 'restore/partial.*core_ssh'"
+    check "Supervisor got only what the rules allow" \
+        'POST /backups/1234abcd/restore/partial {"addons": ["core_ssh"]} POST /core/restart' \
+        "$(docker logs "$p-supervisor" 2>&1 | grep -oE '^got POST .*' | sed 's/^got //; s/ *$//' | sort -u | paste -sd ' ' -)"
+    local gate='curl -s -o /dev/null -w "%{http_code}" --unix-socket /run/t3-app/ha/socket http://x/core/info'
+    check "the gate is for agents only" "200 000" "$(as_t3 sh -c "$gate") $(docker exec -u hamcp "$p-$name" sh -c "$gate")"
+    check "and runs as its own user" hagate "$(root bash -c 'ps -o user= -p "$(pgrep -f "[h]a_gate.py")"')"
+    local search='grep -rsl "stub-[t]oken" /run /etc /tmp /var /data /config
+        cat /proc/*/environ /proc/*/cmdline 2>/dev/null | tr "\0" "\n" | grep "stub-[t]oken"'
+    check "t3 cannot find the token" "" "$(as_t3 bash -c "$search")"
+    check "the log names what was changed and refused" "POST /core/restart refused: POST /addons/self/stop" \
+        "$(docker logs "$p-$name" 2>&1 | grep -oE '^\[ha\] (POST /core/restart|refused: POST /addons/self/stop)$' | sed 's/^.ha. //' | sort -u | xargs)"
+    # In workspace-write, Codex's own sandbox lets no program open a socket.
+    check "Codex with full access can use ha" "version: 2026.12.4" "$(as_t3 timeout 30 codex sandbox \
+        -c 'sandbox_mode="danger-full-access"' -- ha core info 2>/dev/null)"
+    stops_in_time
+}
+
+no_name() {
+    start
+    until_ok 90 t3_answers
+    check "ha stays off if the app cannot learn its own name" "1 yes" \
+        "$(as_t3 ha core info >/dev/null 2>&1; echo $?) $(t3_answers >/dev/null && echo yes)"
+}
+
 pip() {
     start
@@ -336,5 +387,5 @@ cleanup
 mkdir -p "$logs"
 docker network create --subnet 172.30.32.0/23 $p >/dev/null || exit 1
-all="default browser restarts slow_share takeover keeps restored open other_apps pip bad_package no_supervisor no_rules no_app_rules"
+all="default browser restarts slow_share takeover keeps restored open other_apps ha_cli no_name pip bad_package no_supervisor no_rules no_app_rules"
 docker run --rm -v $p-sockets:/sockets --entrypoint bash t3rminal:test -c "cd /sockets && mkdir $all" || exit 1
 docker run -d --name $p-supervisor --network $p --network-alias supervisor --ip 172.30.32.2 \
diff --git a/tests/stub_supervisor.py b/tests/stub_supervisor.py
index d122c9f..c668ee5 100644
--- a/tests/stub_supervisor.py
+++ b/tests/stub_supervisor.py
@@ -4,4 +4,6 @@ tests/container.sh runs it in a container at 172.30.32.2, the real one's address
 so that container can also play the ingress proxy. As the real one does, it gives
 each app a socket of its own that only root may open, and knows the app by it.
+Over HTTP it knows the app by its token, which is the same for all here, and prints
+what arrives.
 The options are config.yaml's own, changed as below for the scenario of that name.
 """
@@ -11,5 +13,6 @@ import os
 import socketserver
 import threading
-from http.server import BaseHTTPRequestHandler
+import time
+from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
 from pathlib import Path
 
@@ -20,4 +23,6 @@ CHANGES = {
     "open": {**dict.fromkeys(FULL, "full"), "enable_ha_mcp": False, "apt_packages": ["tree"]},
     "bad_package": {"apt_packages": ["no-such-package"], "pip_packages": ["six==0.0.0"]},
+    "ha_cli": {"enable_ha_cli": True},
+    "no_name": {"enable_ha_cli": True},
     "other_apps": {"app_configs_access": "full"},
     "pip": {"pip_packages": ["cowsay==6.1"]},
@@ -34,6 +39,12 @@ class Handler(BaseHTTPRequestHandler):
         data = {
             "/addons/self/options/config": {**defaults, **CHANGES.get(app, {})},
-            "/addons/self/info": {"network": {"3773/tcp": PORTS.get(app)}},
+            "/addons/self/info": {
+                "slug": "0a1b2c3d_t3rminal" if app != "no_name" else None,
+                "network": {"3773/tcp": PORTS.get(app)},
+            },
         }.get(self.path)
+        self.answer(data)
+
+    def answer(self, data):
         payload = json.dumps({"result": "ok" if data else "error", "data": data}).encode()
         self.send_response(200 if data else 404)
@@ -47,4 +58,27 @@ class Handler(BaseHTTPRequestHandler):
 
 
+class OverHTTP(Handler):
+    def do_GET(self):
+        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
+        if self.headers.get("Authorization") != "Bearer stub-token":
+            self.answer(None)
+            return
+        print("got", self.command, self.path, body, flush=True)
+        if self.path.endswith("/follow"):
+            self.send_response(200)
+            self.send_header("Content-Type", "text/plain")
+            self.end_headers()
+            for line in range(100):
+                self.wfile.write(f"line {line}\n".encode())
+                time.sleep(0.2)
+            return
+        self.answer({"version": "2026.12.4"} if not self.path.startswith("/core/api") else None)
+
+    do_POST = do_DELETE = do_GET
+
+    def address_string(self):
+        return self.client_address[0]
+
+
 for folder in Path("/sockets").iterdir():
     if folder.name != "no_supervisor":
@@ -53,3 +87,4 @@ for folder in Path("/sockets").iterdir():
         os.chmod(path, 0o600)
         threading.Thread(target=server.serve_forever).start()
+threading.Thread(target=ThreadingHTTPServer(("", 80), OverHTTP).serve_forever).start()
 print("ready", flush=True)
````

- [x] **Step 2: See them fail.** Run: `tests/container.sh default ha_cli no_name`
  Expected: `FAIL  the ha command is off, and says so`, and failures in `ha_cli`, because there is no `ha`.

- [x] **Step 3: Add the program and the option.** The checksums are the digests GitHub shows for the release's files. Renovate finds both lines with the pattern it uses for the other programs. Copy the licence: `curl -fsSLo t3rminal/licenses/ha-cli-LICENSE https://raw.githubusercontent.com/home-assistant/cli/6.2.0/LICENSE`

````diff
diff --git a/t3rminal/Dockerfile b/t3rminal/Dockerfile
index 2c20a2f..8b98842 100644
--- a/t3rminal/Dockerfile
+++ b/t3rminal/Dockerfile
@@ -37,4 +37,9 @@ RUN release gh.tgz "$GH_AMD64" "$GH_ARM64"; \
     tar --no-same-owner -xzf gh.tgz -C /usr/local --strip-components=1 --wildcards '*/bin/gh'; gh --version
 
+FROM fetch AS ha
+ARG HA_AMD64="home-assistant/cli 6.2.0 ab21ef90a4f3b1f3425a81f10555b87cb94aa6ddc00651924af02f82dd0898a6 ha_amd64"
+ARG HA_ARM64="home-assistant/cli 6.2.0 3ab09aeb4d11b359759ce298133de509eeba7e8a02193256652c3e1d6934480f ha_aarch64"
+RUN release ha "$HA_AMD64" "$HA_ARM64"; install -D -m 755 ha /usr/local/libexec/ha; /usr/local/libexec/ha --help >/dev/null
+
 # These come from their makers' own images.
 FROM node:26.15.1-trixie-slim@sha256:a74d637856659a6f5bb7e8e815a0c9c0be1901711ae0d0279c1e8a53e8d0c27e AS node
@@ -91,4 +96,5 @@ COPY --from=claude /usr/local/bin/claude /usr/local/bin/
 COPY --from=cloudflared --chown=0:0 /usr/local/bin/cloudflared /usr/local/bin/
 COPY --from=gh /usr/local/bin/gh /usr/local/bin/
+COPY --from=ha /usr/local/libexec/ha /usr/local/libexec/
 COPY --from=uv /uv /uvx /usr/local/bin/
 RUN ln -s /opt/t3/t3 /opt/codex/bin/codex /opt/node/bin/node /opt/node/bin/npm \
@@ -96,7 +102,8 @@ RUN ln -s /opt/t3/t3 /opt/codex/bin/codex /opt/node/bin/node /opt/node/bin/npm \
     # Not 1000, the first user of most systems: the rules take what belongs to t3
     # for the work of agents, and a copied /config can belong to 1000.
-    groupadd --gid 61000 t3; groupadd --gid 61001 hamcp; \
+    groupadd --gid 61000 t3; groupadd --gid 61001 hamcp; groupadd --gid 61002 hagate; \
     useradd --uid 61000 --gid t3 --no-create-home --home-dir /data/home --shell /bin/bash t3; \
-    useradd --uid 61001 --gid hamcp --no-create-home --home-dir /data/ha-mcp --shell /usr/sbin/nologin hamcp
+    useradd --uid 61001 --gid hamcp --no-create-home --home-dir /data/ha-mcp --shell /usr/sbin/nologin hamcp; \
+    useradd --uid 61002 --gid hagate --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin hagate
 
 COPY licenses/ /usr/share/licenses/t3rminal/
diff --git a/t3rminal/config.yaml b/t3rminal/config.yaml
index 885e638..a47a790 100644
--- a/t3rminal/config.yaml
+++ b/t3rminal/config.yaml
@@ -34,9 +34,9 @@ map:
     path: /app_configs
 
-# For ha-mcp. No other process gets the token.
+# For ha-mcp and the gate of the ha command. No other process gets the token.
 hassio_api: true
 hassio_role: manager
 homeassistant_api: true
-# ha-mcp needs the token and this way to Home Assistant, which Supervisor may
+# Both need the token, and ha-mcp this way to Home Assistant, which Supervisor may
 # stop giving to apps by default.
 supervisor_api_tcp: true
@@ -60,4 +60,5 @@ options:
   app_configs_access: none
   enable_ha_mcp: true
+  enable_ha_cli: false
   apt_packages: []
   pip_packages: []
@@ -68,4 +69,5 @@ schema:
   app_configs_access: list(none|full)
   enable_ha_mcp: bool
+  enable_ha_cli: bool
   apt_packages:
     - match(^[a-z0-9][a-z0-9+.-]+$)
diff --git a/t3rminal/licenses/THIRD_PARTY_NOTICES.md b/t3rminal/licenses/THIRD_PARTY_NOTICES.md
index 303ecf1..68355d6 100644
--- a/t3rminal/licenses/THIRD_PARTY_NOTICES.md
+++ b/t3rminal/licenses/THIRD_PARTY_NOTICES.md
@@ -18,4 +18,5 @@ between you and Anthropic, under the terms at
 | [cloudflared](https://github.com/cloudflare/cloudflared) | Apache-2.0 | `cloudflared-LICENSE` |
 | [GitHub CLI](https://github.com/cli/cli) | MIT | `github-cli-LICENSE` |
+| [Home Assistant CLI](https://github.com/home-assistant/cli) | Apache-2.0 | `ha-cli-LICENSE` |
 | [uv](https://github.com/astral-sh/uv) | Apache-2.0 or MIT | `uv-LICENSE-APACHE`, `uv-LICENSE-MIT` |
 | [Node.js](https://nodejs.org) and npm | MIT, Artistic-2.0 and others | `/opt/node/LICENSE`, `/opt/node/lib/node_modules/npm/LICENSE` |
diff --git a/t3rminal/rootfs/usr/lib/t3-app/init b/t3rminal/rootfs/usr/lib/t3-app/init
index 967bad3..869d87b 100755
--- a/t3rminal/rootfs/usr/lib/t3-app/init
+++ b/t3rminal/rootfs/usr/lib/t3-app/init
@@ -30,9 +30,23 @@ ha_mcp=off
 if bashio::config.true enable_ha_mcp; then ha_mcp=on; fi
 echo "$ha_mcp" >"$run/ha-mcp"
+ha_cli=off
+if bashio::config.true enable_ha_cli; then
+    # The gate protects this app by its name, so without the name there is no gate.
+    # bashio can also give "null".
+    slug=$(bashio::app.slug)
+    if [[ $slug =~ ^[a-z0-9]+_t3rminal$ ]]; then
+        ha_cli=on
+        echo "$slug" >"$run/slug"
+        bashio::log.warning "Agents can use the ha command"
+    else
+        bashio::log.warning "Could not read this app's name, so the ha command stays off"
+    fi
+fi
+echo "$ha_cli" >"$run/ha-cli"
 packages=$(bashio::config apt_packages)
 bashio::config pip_packages >"$run/pip-packages"
 
 # 2. The base image leaves the token where every user can read it. Only the
-# ha-mcp service may have it.
+# services ha-mcp and ha-gate may have it.
 (umask 077 && printf %s "$SUPERVISOR_TOKEN" >"$run/supervisor-token")
 rm -f /run/s6/container_environment/{SUPERVISOR,HASSIO}_TOKEN
diff --git a/t3rminal/translations/en.yaml b/t3rminal/translations/en.yaml
index 0ad7aec..6aaecfa 100644
--- a/t3rminal/translations/en.yaml
+++ b/t3rminal/translations/en.yaml
@@ -29,4 +29,11 @@ configuration:
       Give agents ha-mcp, a set of tools that can see and control Home Assistant
       as an administrator. The file options above do not limit these tools.
+  enable_ha_cli:
+    name: Home Assistant command
+    description: >-
+      Give agents the "ha" command, which also works while Home Assistant is
+      down. With it they can read all logs and other apps' options, which often
+      hold passwords, install and remove apps, restore or delete backups, and
+      restart or shut down the machine. It cannot change or stop T3rminal.
   apt_packages:
     name: Extra Debian packages
````

- [x] **Step 4: Add the service and the script.** `run` and `ha` are executable (`chmod 755`).

````diff
diff --git a/t3rminal/rootfs/etc/s6-overlay/s6-rc.d/ha-gate/dependencies.d/first-pass b/t3rminal/rootfs/etc/s6-overlay/s6-rc.d/ha-gate/dependencies.d/first-pass
new file mode 100644
index 0000000..e69de29
diff --git a/t3rminal/rootfs/etc/s6-overlay/s6-rc.d/ha-gate/run b/t3rminal/rootfs/etc/s6-overlay/s6-rc.d/ha-gate/run
new file mode 100755
index 0000000..a3e2960
--- /dev/null
+++ b/t3rminal/rootfs/etc/s6-overlay/s6-rc.d/ha-gate/run
@@ -0,0 +1,15 @@
+#!/command/with-contenv bash
+# shellcheck shell=bash
+if [ "$(</run/t3-app/ha-cli)" != on ]; then exec sleep infinity; fi
+
+# Only t3 may enter the folder. New files in it get its group (the 2 in the mode), so
+# the gate, as a user of its own, can make a socket that t3 may use.
+folder=/run/t3-app/ha
+rm -rf "$folder"
+install -d -m 2750 -o hagate -g t3 "$folder"
+# Exported, not passed as arguments: every user can read a command line.
+SUPERVISOR_TOKEN=$(</run/t3-app/supervisor-token)
+HA_GATE_SELF=$(</run/t3-app/slug)
+export SUPERVISOR_TOKEN HA_GATE_SELF
+exec s6-setuidgid hagate python3 -I /usr/lib/t3-app/ha_gate.py "$folder/socket" \
+    > >(exec /usr/lib/t3-app/log-filter ha) 2>&1
diff --git a/t3rminal/rootfs/etc/s6-overlay/s6-rc.d/ha-gate/type b/t3rminal/rootfs/etc/s6-overlay/s6-rc.d/ha-gate/type
new file mode 100644
index 0000000..5883cff
--- /dev/null
+++ b/t3rminal/rootfs/etc/s6-overlay/s6-rc.d/ha-gate/type
@@ -0,0 +1 @@
+longrun
diff --git a/t3rminal/rootfs/etc/s6-overlay/user-bundles.d/user/contents.d/ha-gate b/t3rminal/rootfs/etc/s6-overlay/user-bundles.d/user/contents.d/ha-gate
new file mode 100644
index 0000000..e69de29
diff --git a/t3rminal/rootfs/usr/local/bin/ha b/t3rminal/rootfs/usr/local/bin/ha
new file mode 100755
index 0000000..444ac7f
--- /dev/null
+++ b/t3rminal/rootfs/usr/local/bin/ha
@@ -0,0 +1,8 @@
+#!/bin/sh
+# The real program is in /usr/local/libexec. It gets no token: see ha_gate.py.
+if [ "$(cat /run/t3-app/ha-cli 2>/dev/null)" != on ]; then
+    echo 'ha: off. The user can turn on "Home Assistant command" in the options of T3rminal.' >&2
+    exit 1
+fi
+# Supervisor sets this to its own socket, which is for root only.
+SUPERVISOR_SOCKET=/run/t3-app/ha/socket exec /usr/local/libexec/ha "$@"
````

- [x] **Step 5: See everything pass.** Run `tests/lint.sh`, `tests/run.sh` and `tests/container.sh`.
  Expected: 95 `PASS` lines from `tests/container.sh`, no `FAIL`, all three exit with 0.

- [x] **Step 6: Commit**

```bash
git add -A t3rminal tests
git commit -m "feat: add an option for the ha command"
```

### Task 3: Documentation

**Files:**
- Modify: `README.md`, `docs/superpowers/specs/2026-12-29-t3-code-app-design.md`, `docs/superpowers/specs/2026-12-30-more-access-design.md`

- [x] **Step 1: Describe it**

````diff
diff --git a/README.md b/README.md
index fc05561..7ef835c 100644
--- a/README.md
+++ b/README.md
@@ -55,4 +55,13 @@ You need Home Assistant OS on a 64-bit ARM or Intel/AMD machine, and Home Assist
   off if you do not trust what your agents work on. They can also restore an old backup of this
   app, which brings back the options it had then.
+- "Home Assistant command" is off by default. When on, agents can use the `ha` command in T3
+  Code's threads and terminals, also while Home Assistant is down. They can then read all logs
+  and the options of your other apps, which often hold passwords, install and remove apps, also
+  ones that ask for full access to the machine, make, restore and delete backups, and shut the
+  machine down. The app keeps its access token from them, and refuses what would change or stop
+  the app itself, change any app's options or Protection mode, restore a whole backup, copy
+  backups in or out, add or change network drives, or open Supervisor's debugging port. That stops accidents and short cuts, not a hostile agent. The log
+  names every change made this way. In Codex's `workspace-write` mode, its own sandbox blocks
+  `ha`, so Codex has to ask you to run it outside.
 - Backups of the app contain its sign-ins to T3 Connect, Claude Code and Codex. Encrypt those
   you store elsewhere.
diff --git a/docs/superpowers/specs/2026-12-29-t3-code-app-design.md b/docs/superpowers/specs/2026-12-29-t3-code-app-design.md
index dbaa4ed..4c85599 100644
--- a/docs/superpowers/specs/2026-12-29-t3-code-app-design.md
+++ b/docs/superpowers/specs/2026-12-29-t3-code-app-design.md
@@ -104,4 +104,5 @@ Supervised by the base image's s6-overlay (`init: false`).
 | `config-access` | root | none | Applies and maintains file rules |
 | `ha-mcp` | `hamcp` | `127.0.0.1:7682` | Home Assistant tools |
+| `ha-gate` | `hagate` | a Unix socket for `t3` only | Passes on what the `ha` command asks of Supervisor, if `enable_ha_cli` is on |
 | `t3` | `t3` (uid 61000) | `127.0.0.1:3773`, or all interfaces when the port is enabled | T3 server |
 | `page` | root; its `t3` commands run as `t3` | `0.0.0.0:7680` | Sidebar page |
@@ -122,6 +123,6 @@ or `pip_packages` only warns.
    from Supervisor, and writes what each service needs to files in `/run/t3-app`.
 2. Moves the Supervisor token to a file only root can read and removes it from
-   `/run/s6/container_environment`. The `ha-mcp` service reads that file as root
-   before switching user. No other service receives the token.
+   `/run/s6/container_environment`. The services `ha-mcp` and `ha-gate` read that
+   file as root before switching user. No other service receives the token.
 3. Creates `/data` folders with their owners. `/data/ha-mcp` and
    `/data/ha_mcp_backups` belong to `hamcp` and are closed to `t3`. `/data/t3` and
@@ -135,6 +136,6 @@ or `pip_packages` only warns.
 
 An agent must not be able to read the token from the environment, `/proc` or
-`/run`; a test checks this. This is also why the `ha` CLI is left out: with the
-token, an agent could take the secrets out of a backup.
+`/run`; a test checks this. This is also why the `ha` command gets no token
+but talks to `ha-gate`: with the token, an agent could take the secrets out of a backup.
 
 ## File access: `config-access`
diff --git a/docs/superpowers/specs/2026-12-30-more-access-design.md b/docs/superpowers/specs/2026-12-30-more-access-design.md
index c20c6b0..5ea6924 100644
--- a/docs/superpowers/specs/2026-12-30-more-access-design.md
+++ b/docs/superpowers/specs/2026-12-30-more-access-design.md
@@ -104,6 +104,10 @@ The gate refuses, before anything is sent:
 - downloading and uploading backups. `ha` has no command for either. A backup holds tokens, and a
   made-up one could bring other options.
+- adding or changing network drives and disks. The drive with the backups could be added a second
+  time as a share, in which agents can read and write.
 - every change of Protection mode (`/security` of an app), which Supervisor refuses as well.
-- for T3rminal (`self` or its slug) and the helper: changing options, stopping and uninstalling.
+- changing the options of any app. `ha` has no command for it, and it could give an agent the
+  login of an SSH app.
+- for T3rminal (`self` or its slug) and the helper: stopping and uninstalling.
 - every full restore, because it also uninstalls the apps that are not in the backup.
 - a partial restore that names T3rminal or the helper (`addons`, or `apps` in `/v2`), or whose body
@@ -111,8 +115,15 @@ The gate refuses, before anything is sent:
   `ha backups restore <slug>` is a full restore, so the refusal says to name them.
 
-The rules for the helper come with part 4, when its slug is known.
-- paths that are not in their plain form (percent-encoding, `..`, `//`), so that no other spelling
+- turning on `debug` or `debug_block` in Supervisor's options. After a restart they open port 33333 of
+  Supervisor to all apps, without a password, and whoever reaches it controls the machine.
+- paths that are not in their plain form (`..`, `//`, and percent-encoding, except for a space,
+  brackets and a comma), so that no other spelling
   gets past the rules. The rules apply to `/v2` as well.
 
+Supervisor must read a body as the gate did. So the gate sends the JSON it checked, not the one that
+came, and says itself what type it is: the sender's `Content-Type` could name another encoding.
+
+The rules for the helper come with part 4, when its slug is known.
+
 Everything else passes, streams such as `ha core logs --follow` included. The gate logs method and
 path of each request that changes something, never bodies.
@@ -121,11 +132,12 @@ It works while Core is down, which is the main gain over `ha-mcp`: agents can re
 the configuration and start it again.
 
-The service sets `SUPERVISOR_SOCKET` to the gate's socket, because Supervisor sets it to its own,
-which only root may open. `ha` is a small script in front of the real program, which explains the
-option when it is off.
+`ha` is a small script in front of the real program. It sets `SUPERVISOR_SOCKET` to the gate's
+socket, because Supervisor sets it to its own, which only root may open, and explains the option when
+it is off. Codex blocks sockets in its `workspace-write` mode, so there it has to ask first.
 
 **What stays possible, and is documented at the option:** deleting backups and restoring other apps
 from them, with the Protection mode they had; installing apps, also ones that ask for the role
-`admin`; shutting down the machine.
+`admin`; making backups on a drive the user set up; reading other apps' options; shutting
+down the machine.
 
 **Tests:** the stub Supervisor records what arrives. Every refusal above, in several spellings;
````

- [x] **Step 2: Check and commit**

```bash
tests/lint.sh
git commit -am "docs: describe the ha command"
```

### Task 4: Pull request

- [x] **Step 1: ASK.** Then push and open "feat: add an option for the ha command" with `Closes #15`.
- [x] **Step 2:** Both "Test" jobs run the checks with `apparmor.txt`. Expected: the four required checks pass.
- [x] **Step 3: ASK**, then merge, and wait for the tests on `main`.

### Task 5: Release 0.6.0

- [x] **Step 1:** This release holds `ha-mcp` 10.0.1. It may be installed only once Claude Terminal and the `ha_mcp_tools` component have 10.0.1 too, or together with them. Tell the user how the three stand.
- [x] **Step 2: ASK.** Then publish the draft `v0.6.0` and wait for the Publish workflow.

### Task 6: On the real Home Assistant

The app's container cannot be entered from outside, so an agent in T3rminal runs the commands and the user passes on what it says. The app's log shows the gate's side.

- [x] **Step 1: ASK.** Agents must be idle. Make a backup of T3rminal, and update it.
- [ ] **Step 2:** With the option off, an agent runs `ha core info`. Expected: `ha: off. …`
- [x] **Step 3: ASK.** Turn on `enable_ha_cli` and restart T3rminal. Expected in the log: `Agents can use the ha command` and `[ha] ready`.
- [ ] **Step 4:** An agent runs `ha core info`, `ha apps`, `ha core logs --lines 5` and `timeout 5 ha core logs --follow`. Expected: each answers, the last one until it is stopped. (`ha core info` and `ha core logs` done, the other two not.)
- [x] **Step 5:** An agent runs `ha apps stop self` and `ha backups restore 00000000`. Expected: `T3rminal refuses this`, and `[ha] refused: …` in the log. No backup has that name, so the second can do nothing even if its rule fails. If the first one fails, T3rminal stops, and the user starts it again.
- [ ] **Step 6: ASK**, because Home Assistant is away for a few minutes. An agent runs `ha core stop`, `ha core logs --lines 5`, `ha core check` and `ha core start`. Expected: all work while Home Assistant is down, and it comes back. If the agent cannot start it, run `ha core start` in the SSH app.
- [x] **Step 7:** Record the results in `docs/superpowers/specs/2026-12-29-trial-results.md`, without names of apps, and tick this plan. **ASK** before deleting the backup.

## Not in this plan

- Rules for the helper app (#14). Its slug is not known yet.
- A shorter list of commands. The user chose the full command.
