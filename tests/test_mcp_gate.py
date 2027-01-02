import http.client
import io
import json
import sys
import threading
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, "/usr/lib/t3-app")
import ha_gate
import mcp_gate

SETS = {"esphome": "esphome device builder", "gone": "Gone"}
NOT_FOUND = (404, "text/plain", b"Unknown LLM API")
LIST = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}


def call(name):
    return {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": name}}


class Supervisor(BaseHTTPRequestHandler):
    """Records what arrives, and answers with what the test asks for."""

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.seen.append((self.path, dict(self.headers), body))
        gone = self.path.rpartition("/")[2] in self.server.gone
        status, kind, payload = NOT_FOUND if gone else self.server.reply
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Mcp-Session-Id", "s1")
        self.send_header("Set-Cookie", "no=1")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


class Gate(unittest.TestCase):
    def setUp(self):
        ThreadingHTTPServer.request_queue_size = 128  # or this one drops what the gate takes
        self.supervisor = ThreadingHTTPServer(("127.0.0.1", 0), Supervisor)
        self.supervisor.seen, self.supervisor.gone = [], set()
        self.supervisor.reply = (200, "application/json", b'{"ok": 1}')
        self.gate = mcp_gate.Server(
            0, "the-token", True, SETS, self.supervisor.server_address, self.tool_sets
        )
        self.known = [("assist", "Device control"), ("mcp-0a1b_esphome", "ESPHome Device Builder")]
        self.lookups = 0
        for server in (self.supervisor, self.gate):
            threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
        self.port = self.gate.server_address[1]
        self.log = io.StringIO()

    def tool_sets(self, supervisor, token):
        self.assertEqual((supervisor, token), (self.gate.supervisor, "the-token"))
        self.lookups += 1
        if self.known is None:
            raise OSError("down")
        return self.known

    def send(self, body=LIST, method="POST", path="/mcp", **headers):
        """Return status, headers and body. Underscores in names of headers stand for dashes."""
        client = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(client.close)
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        sent = {"Content-Type": "application/json", "Accept": "application/json"}
        sent |= {name.replace("_", "-"): value for name, value in headers.items()}
        with redirect_stdout(self.log):
            client.request(method, path, data, {k: v for k, v in sent.items() if v is not None})
            answer = client.getresponse()
            return answer.status, answer.headers, answer.read()

    def assertRefused(self, status, *args, **headers):
        with self.subTest(args=args, headers=headers):
            self.assertEqual(self.send(*args, **headers)[0], status)
            self.assertEqual(self.supervisor.seen, [])

    def test_passes_requests_on_with_the_token(self):
        status, headers, body = self.send(
            Authorization="Bearer other", MCP_Protocol_Version="2026-07-28", Mcp_Session_Id="s1",
            Mcp_Param_Region="x", Mcp_Method="tools/list", Mcp_Name="n", Last_Event_ID="7",
            X_Ha_Access="other", Cookie="a=b",
        )
        self.assertEqual((status, body), (200, b'{"ok": 1}'))
        self.assertEqual(headers["Mcp-Session-Id"], "s1")
        self.assertNotIn("Set-Cookie", headers)
        [(path, seen, sent)] = self.supervisor.seen
        self.assertEqual((path, json.loads(sent)), ("/core/api/mcp", LIST))
        self.assertEqual(seen["Authorization"], "Bearer the-token")
        self.assertEqual(seen["Content-Type"], "application/json")
        for name in ("MCP-Protocol-Version", "Mcp-Session-Id", "Mcp-Param-Region", "Mcp-Method",
                     "Mcp-Name", "Last-Event-ID", "Accept"):  # fmt: skip
            self.assertIn(name.lower(), {key.lower() for key in seen})
        self.assertFalse({"X-Ha-Access", "Cookie"} & seen.keys())

    def test_sends_what_it_read(self):
        """Or the log could name another tool than the one that runs."""
        twice = b'{"method": "tools/list", "method": "tools/call", "params": {"name": "a"}}'
        self.send(twice)
        self.assertEqual(
            self.supervisor.seen[0][2], b'{"method": "tools/call", "params": {"name": "a"}}'
        )
        self.assertEqual(self.log.getvalue(), "tool: a\n")

    def test_takes_many_requests_at_once(self):
        statuses = []

        def one():
            client = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            client.request("POST", "/mcp", b"{}", {"Content-Type": "application/json"})
            statuses.append(client.getresponse().status)
            client.close()

        threads = [threading.Thread(target=one) for _ in range(60)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(statuses, [200] * 60)
        self.assertIn("request_queue_size", vars(mcp_gate.Server))

    def test_goes_nowhere_else(self):
        for path in (
            "/", "/mcp/", "/mcp/assist", "/mcp/../states", "/api/states", "/mcp?a",
            "/mcp/mcp-0a1b_esphome", "/mcp/esphome/", "/mcp/esphome/../assist", "/mcp/esphome?a",
        ):
            self.assertRefused(404, path=path)
        self.assertRefused(403, path="http://supervisor/core/api/states")
        for method in ("GET", "DELETE", "PUT"):
            self.assertRefused(405, method=method)

    def test_refuses_websites(self):
        for origin in ("https://website.example", "http://127.0.0.1:7683", "null", ""):
            self.assertRefused(403, Origin=origin)
        for host in ("website.example", "website.example:7683", "127.0.0.1.website.example", ""):
            self.assertRefused(403, Host=host)
        for host in ("127.0.0.1:7683", "localhost:7683", "127.0.0.1"):
            self.supervisor.seen.clear()
            self.assertEqual(self.send(Host=host)[0], 200)

    def test_takes_only_json_objects(self):
        for body in (b"", b"{", b"\xff", b"[" * 100000, b"7", [LIST]):
            self.assertRefused(400, body)
        for kind in ("text/plain", None, "application/json; charset=utf-7"):
            self.assertRefused(415, Content_Type=kind)
        self.assertRefused(413, b"{}", Content_Length=str(ha_gate.MAX_BODY + 1))

    def test_passes_on_streams_and_errors(self):
        stream = (200, "text/event-stream", b"data: {}\n\n")
        self.supervisor.reply = stream
        status, headers, body = self.send()
        self.assertEqual((status, headers["Content-Type"], body), stream)
        self.supervisor.reply = (502, "text/plain", b"502: Bad Gateway")
        self.assertEqual(self.send()[0], 502)
        self.gate.supervisor = ("127.0.0.1", 1)
        self.assertEqual(self.send()[0], 502)

    def test_says_once_that_home_assistant_has_no_server(self):
        self.supervisor.reply = (404, "text/plain", b"not configured")
        for _ in range(3):
            self.assertEqual(self.send()[0], 404)
        self.assertEqual(self.log.getvalue().count("Model Context Protocol Server"), 1)

    def test_gives_an_app_a_server_of_its_own(self):
        for _ in range(2):
            self.assertEqual(self.send(path="/mcp/esphome")[0], 200)
        paths = [path for path, _, _ in self.supervisor.seen]
        self.assertEqual(paths, ["/core/api/mcp/mcp-0a1b_esphome"] * 2)
        self.assertEqual(self.lookups, 1)
        self.assertEqual(self.log.getvalue(), 'found "ESPHome Device Builder" in Home Assistant\n')

    def test_single_servers_do_not_open_the_shared_one(self):
        self.gate.shared = False
        self.assertRefused(404)
        self.assertEqual(self.send(path="/mcp/esphome")[0], 200)

    def test_says_which_names_there_are(self):
        self.known.append(("x", "Bad\n[t3] name"))
        for _ in range(2):
            self.assertEqual(self.send(path="/mcp/gone")[0], 404)
        self.assertNotIn(b"ESPHome", self.send(path="/mcp/gone")[2])  # only the user needs them
        self.assertEqual(self.supervisor.seen, [])
        self.assertEqual(
            self.log.getvalue(),
            'Home Assistant has no AI tools called "Gone". It has: "Device control", '
            '"ESPHome Device Builder", "Bad\\n[t3] name"\n',
        )
        self.known.append(("mcp-gone", "Gone"))  # its app started later
        self.assertEqual(self.send(path="/mcp/gone")[0], 200)
        self.assertIn('found "Gone"', self.log.getvalue())

    def test_an_id_settles_which_of_two_it_is(self):
        self.known += [("mcp-1", "Gone"), ("mcp-2", "Gone")]
        self.assertEqual(self.send(path="/mcp/gone")[0], 404)
        self.assertIn('"Gone" is more than one. Use an ID: mcp-1, mcp-2', self.log.getvalue())
        self.gate.sets = {"gone": "mcp-2"}
        self.assertEqual(self.send(path="/mcp/gone")[0], 200)
        self.assertEqual(self.supervisor.seen[0][0], "/core/api/mcp/mcp-2")

    def test_an_id_cannot_lead_elsewhere(self):
        for bad in ("../states", "a/b", "..", "", "a?b", "a b", "%2e%2e"):
            self.known = [(bad, "Gone")]
            self.assertRefused(404, path="/mcp/gone")

    def test_finds_an_app_again_that_was_added_anew(self):
        """In the same request: an agent that gets no answer at its start does without the tools."""
        self.send(path="/mcp/esphome")
        self.known = [("mcp-new", "ESPHome Device Builder")]
        self.supervisor.gone = {"mcp-0a1b_esphome"}
        self.supervisor.seen.clear()
        for _ in range(2):
            self.assertEqual(self.send(call("a"), path="/mcp/esphome")[0], 200)
        ids = [path.rpartition("/")[2] for path, _, _ in self.supervisor.seen]
        self.assertEqual(ids, ["mcp-0a1b_esphome", "mcp-new", "mcp-new"])
        self.assertEqual(json.loads(self.supervisor.seen[1][2]), call("a"))
        self.assertEqual(self.log.getvalue().count("tool: a"), 2)
        self.assertNotIn("Model Context", self.log.getvalue())

    def test_an_id_that_another_request_found_is_kept(self):
        self.send(path="/mcp/esphome")
        self.assertEqual(self.gate.find("esphome", "mcp-older"), "mcp-0a1b_esphome")
        self.assertEqual(self.lookups, 1)

    def test_an_app_that_is_gone(self):
        self.send(path="/mcp/esphome")
        self.known = []
        self.supervisor.gone = {"mcp-0a1b_esphome"}
        status, _, body = self.send(path="/mcp/esphome")
        self.assertEqual(status, 404)
        self.assertIn(b"no AI tools called", body)
        self.assertNotIn("Model Context", self.log.getvalue())

    def test_a_single_server_needs_the_integration_too(self):
        self.supervisor.reply = (404, "text/plain", b"404: Not Found")
        for _ in range(2):
            self.assertEqual(self.send(path="/mcp/esphome")[0], 404)
        self.assertEqual(self.log.getvalue().count("Model Context Protocol Server"), 1)

    def test_home_assistant_does_not_answer(self):
        known, self.known = self.known, None
        for _ in range(2):
            self.assertEqual(self.send(path="/mcp/esphome")[0], 502)
        self.assertEqual(self.log.getvalue().count("does not answer"), 1)
        self.known = [*known, ("odd", None), (None, "odd")]
        self.assertEqual(self.send(path="/mcp/esphome")[0], 200)

    def test_logs_tools_but_no_arguments(self):
        request = call("esphome-device-builder__install")
        request["params"]["arguments"] = {"configuration": "private.yaml"}
        self.send(request)
        self.assertEqual(json.loads(self.supervisor.seen[0][2]), request)
        self.send(call("a\n[t3] fake"))
        self.send(call(7))
        self.send(LIST)
        self.assertEqual(
            self.log.getvalue(),
            "tool: esphome-device-builder__install\ntool: (odd name)\ntool: (odd name)\n",
        )


if __name__ == "__main__":
    unittest.main()
