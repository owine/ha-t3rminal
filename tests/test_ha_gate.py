import json
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, "/usr/lib/t3-app")
import ha_gate

OWN = "0a1b2c3d_t3rminal"


class Supervisor(BaseHTTPRequestHandler):
    """Records what arrives. /core/logs/follow sends a line and waits for the other side."""

    def do_GET(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.seen.append((self.command, self.path, dict(self.headers), body))
        if self.path == "/silent":
            self.connection.settimeout(5)
            self.server.hung_up = self.connection.recv(1) == b""
            self.server.done.set()
            return
        if self.path == "/core/logs/follow":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"first\n")
            self.server.go_on.wait(5)
            self.wfile.write(b"second\n")
            self.connection.settimeout(5)
            self.server.hung_up = self.connection.recv(1) == b""
            self.server.done.set()
            return
        payload = b'{"result": "ok", "data": {}}'
        self.send_response(404 if self.path == "/missing" else 200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_POST = do_PUT = do_DELETE = do_GET

    def log_message(self, *args):
        pass


class Gate(unittest.TestCase):
    def setUp(self):
        self.supervisor = ThreadingHTTPServer(("127.0.0.1", 0), Supervisor)
        self.supervisor.daemon_threads = True
        self.supervisor.seen = []
        self.supervisor.go_on, self.supervisor.done = threading.Event(), threading.Event()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = str(Path(folder.name) / "socket")
        self.gate = ha_gate.Server(self.path, "the-token", OWN, self.supervisor.server_address)
        for server in (self.supervisor, self.gate):
            threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)

    def connect(self, data):
        client = socket.socket(socket.AF_UNIX)
        self.addCleanup(client.close)
        client.settimeout(5)
        client.connect(self.path)
        client.sendall(data)
        return client

    def send(self, method, path, body=None, headers=""):
        """Return status and message or body. The request is written by hand, to send odd ones."""
        data = body if isinstance(body, bytes) else json.dumps(body).encode() if body else b""
        if data:
            headers += f"Content-Length: {len(data)}\r\n"
        start = f"{method} {path} HTTP/1.1\r\nHost: x\r\n{headers}\r\n"
        client = self.connect(start.encode() + data)
        answer = b""
        while part := client.recv(65536):
            answer += part
        head, _, payload = answer.partition(b"\r\n\r\n")
        return int(head.split()[1]), payload.decode()

    def assertRefused(self, method, path, body=None, headers=""):
        with self.subTest(method=method, path=path, body=body):
            self.supervisor.seen.clear()
            status, answer = self.send(method, path, body, headers)
            self.assertEqual(status, 403)
            self.assertEqual(json.loads(answer)["result"], "error")
            self.assertEqual(self.supervisor.seen, [])

    def assertPasses(self, method, path, body=None):
        with self.subTest(method=method, path=path, body=body):
            self.supervisor.seen.clear()
            self.assertEqual(self.send(method, path, body)[0], 200)
            [(seen_method, seen_path, headers, seen_body)] = self.supervisor.seen
            self.assertEqual((seen_method, seen_path), (method, path))
            self.assertEqual(headers["Authorization"], "Bearer the-token")
            self.assertEqual(json.loads(seen_body) if body else seen_body, body or b"")

    def test_passes_on_what_ha_needs(self):
        for method, path in [
            ("GET", "/core/info"), ("GET", "/core/logs"), ("GET", "/core/logs/boots/-1"),
            ("GET", "/host/logs/identifiers/NetworkManager"), ("GET", "/addons"),
            ("GET", "/addons/self/info"), ("GET", f"/addons/{OWN}/logs"), ("GET", "/v2/apps"),
            ("POST", "/core/check"), ("POST", "/core/restart"), ("POST", "/core/stop"),
            ("POST", "/addons/core_ssh/stop"), ("POST", f"/addons/{OWN}/restart"),
            ("POST", "/host/reboot"), ("POST", "/backups/new/full"),
            ("DELETE", "/backups/1234abcd"),
            ("GET", "/backups/1234abcd/info"), ("GET", "/core/logs?lines=5&no_colors"),
        ]:
            self.assertPasses(method, path)
        self.assertPasses("POST", "/supervisor/options", {"channel": "stable"})
        self.assertPasses("POST", "/mounts/options", {"default_backup_mount": "nas"})
        self.assertPasses("POST", "/supervisor/options")
        # As `ha` escapes "(udev-worker)" and "my, log".
        self.assertPasses("GET", "/host/logs/identifiers/%28udev-worker%29")
        self.assertPasses("GET", "/host/logs/identifiers/my%2C%20log")
        self.assertPasses("GET", "/host/logs/identifiers/worker%5B1%5D")

    def test_refuses_home_assistants_own_api(self):
        for start in ("/core", "/homeassistant", "/v2/core", "/v2/homeassistant"):
            for end in ("/api", "/api/", "/api/states", "/api/config/auth/create", "/websocket"):
                self.assertRefused("GET", start + end)
        self.assertRefused("POST", "/core/api/services/light/turn_on", {})
        self.assertRefused("GET", "/ingress/panels")
        self.assertRefused("POST", "/v2/ingress/session")

    def test_refuses_other_spellings(self):
        for path in (
            "/core%2Fapi/states", "/core/%61pi/states", "/core/%2561pi", "//core/api",
            "/core/%2e%2e/api", "/core/%2E/api", "/core/info%2f..", "/core/info%2c",
            "/core/info%0a", "/core/info%2", "/core/info%", "/core/info%3Fa", "/core/info%23a",
            "/core%5C/api", "/core//api/states",
            "/core/./api", "/core/logs/../api/states", "/./core/api", "/../core/api", "/core/api;x",
            "/core\\api", "/core/api#x", "/core/info#x", "http://supervisor/core/api/states",
            "supervisor/core/api", "/addons/%73elf/stop", "/core/info/", "*", "/",
            "/core/info?a#/../api",
        ):
            self.assertRefused("GET", path)

    def test_refuses_changes_to_apps_and_to_t3rminal(self):
        for base in ("/addons", "/v2/apps"):
            for app in ("self", OWN):
                for action in ("options", "stop", "uninstall"):
                    self.assertRefused("POST", f"{base}/{app}/{action}", {})
        for app in ("/addons/core_ssh", "/v2/apps/core_ssh", "/addons/self"):
            self.assertRefused("POST", f"{app}/security", {"protected": False})
            self.assertRefused("POST", f"{app}/options", {"options": {"password": "x"}})

    def test_refuses_supervisors_debug_mode(self):
        for body in ({"debug": True}, {"channel": "beta", "debug_block": "on"}, b"[]", b"x"):
            self.assertRefused("POST", "/supervisor/options", body)
        self.assertRefused("POST", "/v2/supervisor/options", {"debug": True})
        self.assertPasses("POST", "/supervisor/options", {"debug": False})

    def test_says_itself_how_to_read_a_body(self):
        """Supervisor would decode it as told: in UTF-7, +AGQ- is a "d" that the rules miss."""
        for path, body in (
            ("/supervisor/options", b'{"+AGQ-ebug": true}'),
            ("/backups/1234abcd/restore/partial", b'{"addons": ["+ADA-a1b2c3d_t3rminal"]}'),
            ("/core/options", b"{}"),
        ):
            self.supervisor.seen.clear()
            self.send("POST", path, body, "Content-Type: application/json; charset=utf-7\r\n"
                      "Content-Encoding: deflate\r\n")
            headers = self.supervisor.seen[0][2]
            self.assertEqual(headers["Content-Type"], "application/json")
            self.assertNotIn("Content-Encoding", headers)

    def test_only_the_user_adds_and_changes_drives(self):
        """The drive with the backups could be added a second time, as a share."""
        for start in ("/mounts", "/v2/mounts"):
            self.assertRefused("POST", start, {"name": "x", "usage": "share", "type": "cifs"})
            self.assertRefused("PUT", f"{start}/nas", {"usage": "media", "type": "cifs"})
        self.assertPasses("GET", "/mounts")
        self.assertPasses("POST", "/mounts/nas/reload")
        self.assertPasses("DELETE", "/mounts/nas")

    def test_refuses_to_copy_backups(self):
        for start in ("/backups", "/v2/backups"):
            self.assertRefused("GET", f"{start}/1234abcd/download")
            self.assertRefused("POST", f"{start}/new/upload", b"x")

    def test_restores_only_what_is_named_and_not_t3rminal(self):
        for start, key in (("/backups", "addons"), ("/v2/backups", "apps")):
            full, partial = f"{start}/1234abcd/restore/full", f"{start}/1234abcd/restore/partial"
            self.assertRefused("POST", full)
            self.assertRefused("POST", full, {"password": "x"})
            for odd in ("/restore", "/restore/other"):
                self.assertRefused("POST", f"{start}/1234abcd{odd}", {key: ["core_ssh"]})
            for names in ([OWN], ["core_ssh", OWN], ["self"], OWN, {OWN: 1}, [[OWN]], [None], None):
                self.assertRefused("POST", partial, {key: names})
            for body in (None, b"", b"{", b"[]", b'"x"', b"\xff", b"[" * 100000):
                self.assertRefused("POST", partial, body)
            self.assertPasses("POST", partial, {key: ["core_ssh"], "homeassistant": True})
            self.assertPasses("POST", partial, {"folders": ["share"]})

    def test_sends_the_restore_it_checked(self):
        body = f'{{"addons": ["{OWN}"], "addons": ["core_ssh"]}}'.encode()
        self.assertEqual(self.send("POST", "/backups/1234abcd/restore/partial", body)[0], 200)
        self.assertEqual(self.supervisor.seen[0][3], b'{"addons": ["core_ssh"]}')

    def test_nothing_can_follow_or_hide_in_a_request(self):
        second = b"GET /core/api/states HTTP/1.1\r\nHost: x\r\n\r\n"
        self.connect(b"GET /core/info HTTP/1.1\r\nHost: x\r\n\r\n" + second).recv(9)
        self.send("GET", "/core/info", second)
        self.assertEqual({path for _, path, _, _ in self.supervisor.seen}, {"/core/info"})
        self.assertRefused("POST", "/core/check", None, "Transfer-Encoding: chunked\r\n")
        for length in ("-1", "+5", "0x5", "9999999", "1" * 30):
            self.assertRefused("POST", "/core/check", None, f"Content-Length: {length}\r\n")

    def test_passes_on_few_headers(self):
        self.send("GET", "/core/logs", None, "Range: entries=:-9:\r\nAccept: text/x-log\r\n"
                  "Authorization: Bearer other\r\nX-Supervisor-Token: other\r\n"
                  "Mcp-Param-X: y\r\nrange: entries=:-5:\r\n"
                  "Upgrade: websocket\r\n")
        headers = self.supervisor.seen[0][2]
        self.assertEqual(headers["Range"], "entries=:-9:")
        self.assertEqual(headers["Accept"], "text/x-log")
        self.assertEqual(headers["Authorization"], "Bearer the-token")
        self.assertFalse({"X-Supervisor-Token", "Upgrade", "Mcp-Param-X", "range"} & headers.keys())

    def test_passes_on_errors(self):
        self.assertEqual(self.send("GET", "/missing")[0], 404)
        self.gate.supervisor = ("127.0.0.1", 1)
        status, answer = self.send("GET", "/core/info")
        self.assertEqual((status, json.loads(answer)["result"]), (502, "error"))

    def test_hangs_up_when_the_client_stops_waiting_for_an_answer(self):
        """`ha` has time limits of its own, so the gate needs none."""
        client = self.connect(b"GET /silent HTTP/1.1\r\nHost: x\r\n\r\n")
        while not self.supervisor.seen:
            time.sleep(0.01)
        client.close()
        self.assertTrue(self.supervisor.done.wait(4))
        self.assertTrue(self.supervisor.hung_up)

    def test_followed_log_arrives_at_once_and_ends_with_the_client(self):
        client = self.connect(b"GET /core/logs/follow HTTP/1.1\r\nHost: x\r\n\r\n")
        answer = b""
        while b"first\n" not in answer:
            answer += client.recv(1000)
        self.assertNotIn(b"second", answer)
        self.supervisor.go_on.set()
        self.assertEqual(client.recv(1000), b"second\n")
        client.close()
        self.assertTrue(self.supervisor.done.wait(5))
        self.assertTrue(self.supervisor.hung_up)


if __name__ == "__main__":
    unittest.main(buffer=True)
