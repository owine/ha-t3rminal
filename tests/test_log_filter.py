import subprocess
import unittest

# What `t3 serve` prints when it starts, shortened.
T3 = """\
[23:06:11.323] INFO (#684): Listening on http://127.0.0.1:3773
[23:06:11.330] INFO (#679): V2 orchestration recovery completed
  {
    terminalizedRuns: 0
  }
T3 Code server is ready.
Connection string: http://127.0.0.1:3773
Token: ABCDEFGHJKLM
Pairing URL: http://127.0.0.1:3773/pair#token=ABCDEFGHJKLM

  █▀▀▀▀▀█ ▄▀█
  pairingUrl: http://127.0.0.1:3773/pair#token=ABCDEFGHJKLM
[23:06:12.000] INFO (#2): Next
  pairingUrl: http://127.0.0.1:3773/pair#token=ABCDEFGHJKLM
"""

HA_MCP = """\
2026-12-29 23:10:08 INFO:     127.0.0.1:41000 - "POST /mcp HTTP/1.1" 200 OK
2026-12-29 23:10:08 INFO:     127.0.0.1:41000 - "POST /mcp HTTP/1.1" 500 Internal Server Error
2026-12-29 23:10:08 httpx INFO: HTTP Request: GET http://supervisor/api "HTTP/1.1 200 OK"
2026-12-29 23:10:08 httpx INFO: HTTP Request: GET http://supervisor/api "HTTP/1.1 404 Not Found"
WARNING: Error calling tool 'ha_get_state'
"""


class LogFilter(unittest.TestCase):
    def filter(self, name, text):
        done = subprocess.run(
            ["/usr/lib/t3-app/log-filter", name],
            input=text, capture_output=True, text=True, check=True,
        )
        return done.stdout.splitlines()

    def test_pairing_codes_stay_out(self):
        self.assertEqual(self.filter("t3", T3), [
            "[t3] [23:06:11.323] INFO (#684): Listening on http://127.0.0.1:3773",
            "[t3] [23:06:11.330] INFO (#679): V2 orchestration recovery completed",
            "[t3]   {",
            "[t3]     terminalizedRuns: 0",
            "[t3]   }",
            "[t3] [23:06:12.000] INFO (#2): Next",
        ])

    def test_ha_mcp_keeps_only_what_failed(self):
        self.assertEqual([line.split()[-1] for line in self.filter("ha-mcp", HA_MCP)],
                         ["Error", 'Found"', "'ha_get_state'"])


if __name__ == "__main__":
    unittest.main()
