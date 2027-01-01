import re
import struct
import unittest
from pathlib import Path, PurePath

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

    def test_the_images_have_the_shape_home_assistant_wants(self):
        for name, size in (("icon.png", (128, 128)), ("logo.png", (500, 200))):
            image = Path("/app", name).read_bytes()
            self.assertEqual(image[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack(">II", image[16:24]), size)

    def test_the_release_workflow_can_raise_the_version(self):
        self.assertRegex(CONFIG, re.compile(r'^version: "\d+\.\d+\.\d+"$', re.M))
        self.assertEqual(Path("/app/CHANGELOG.md").read_text().splitlines()[0], "# Changelog")

    def test_the_documentation_names_every_option(self):
        texts = Path("/app/translations/en.yaml").read_text()
        names = re.findall(r"^    name: (.+)$", texts, re.M)
        options = CONFIG.split("\noptions:\n")[1].split("\nschema:")[0]
        options = re.findall(r"^  (\w+):", options, re.M)
        self.assertEqual(len(names), len(options))
        docs = Path("/app/DOCS.md").read_text()
        self.assertEqual([name for name in names if name not in docs], [])

    def test_backups_leave_out_the_downloaded_browser(self):
        data = PurePath("/data/apps/data/0a1b2c3d_t3rminal/t3")
        excluded = re.findall(r'^  - "(\*_[^"]+)"$', CONFIG, re.M)
        self.assertTrue(any((data / "tools/chrome-headless-shell").match(p) for p in excluded))
        self.assertFalse(any((data / "userdata").match(p) for p in excluded))


if __name__ == "__main__":
    unittest.main()
