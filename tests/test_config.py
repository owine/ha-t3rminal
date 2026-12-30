import re
import unittest
from pathlib import Path

CONFIG = Path("/app/config.yaml").read_text()


def numbers(version):
    return [int(part) for part in version.split(".")]


class Config(unittest.TestCase):
    def test_home_assistant_is_new_enough_for_ha_mcp(self):
        """An update of ha-mcp can raise this. Then raise it in config.yaml too."""
        [module] = Path("/opt/ha-mcp/.venv/lib").glob("*/site-packages/ha_mcp/core_floor.py")
        floor = module.read_text()
        needs = re.search(r'^MIN_HOME_ASSISTANT_VERSION\b.*?"([\d.]+)"', floor, re.M)[1]
        ours = re.search(r'^homeassistant: "([\d.]+)"', CONFIG, re.M)[1]
        self.assertGreaterEqual(numbers(ours), numbers(needs))

    def test_the_release_workflow_can_raise_the_version(self):
        self.assertRegex(CONFIG, re.compile(r'^version: "\d+\.\d+\.\d+"$', re.M))
        self.assertEqual(Path("/app/CHANGELOG.md").read_text().splitlines()[0], "# Changelog")


if __name__ == "__main__":
    unittest.main()
