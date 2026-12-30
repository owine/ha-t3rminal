import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROGRAM = "/usr/lib/t3-app/register_ha_mcp.py"
OURS = {"url": "http://127.0.0.1:7682/mcp"}
# The shape T3 gives our entry when it saves the file.
OURS_SAVED = {"enabled": False, "transport": {"type": "http", "headers": [], **OURS}}
OTHER = {"url": "https://example.com/mcp"}


class Register(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "userdata/settings.json"

    def register(self, state, text=None):
        """Run the program on this file; returns its MCP servers afterwards."""
        if text is not None:
            self.path.parent.mkdir(exist_ok=True)
            self.path.write_text(text if isinstance(text, str) else json.dumps(text))
        self.output = subprocess.run(
            [sys.executable, "-I", PROGRAM, state, self.path],
            check=True, capture_output=True, text=True,
        )
        if not self.path.exists():
            return None
        return json.loads(self.path.read_text()).get("mcpServers")

    def test_first_start(self):
        self.assertEqual(self.register("on"), {"ha-mcp": OURS})
        self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode), 0o700)
        self.assertEqual(os.listdir(self.path.parent), ["settings.json"])

    def test_first_start_when_off(self):
        self.assertIsNone(self.register("off"))

    def test_other_settings_are_kept(self):
        self.register("on", {"environmentName": "Home", "mcpServers": {"other": OTHER}})
        settings = json.loads(self.path.read_text())
        self.assertEqual(settings["environmentName"], "Home")
        self.assertEqual(settings["mcpServers"], {"other": OTHER, "ha-mcp": OURS})

    def test_entry_saved_by_t3_is_recognised(self):
        saved = {"mcpServers": {"home": OURS_SAVED}}
        self.assertEqual(self.register("on", saved), {"home": OURS_SAVED})

    def test_off_removes_only_our_entries(self):
        before = {"mcpServers": {"home": OURS_SAVED, "ha-mcp": OURS, "other": OTHER}}
        self.assertEqual(self.register("off", before), {"other": OTHER})

    def test_someone_elses_ha_mcp_is_left_alone(self):
        for state in ("on", "off"):
            self.assertEqual(
                self.register(state, {"mcpServers": {"ha-mcp": OTHER}}), {"ha-mcp": OTHER}
            )

    def test_unreadable_file_is_left_alone(self):
        for text in ("{ not json", "[]", '{"mcpServers": []}'):
            self.path.parent.mkdir(exist_ok=True)
            self.path.write_text(text)
            done = subprocess.run(
                [sys.executable, "-I", PROGRAM, "on", self.path], capture_output=True, text=True
            )
            self.assertEqual((done.returncode, self.path.read_text()), (0, text))
            self.assertIn("leaving", done.stderr)


if __name__ == "__main__":
    unittest.main()
