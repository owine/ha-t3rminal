"""Rules tests. They need root and a file system with ACLs: run tests/run.sh."""

import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.environ.get("APP_LIB", "/usr/lib/t3-app"))
import config_access  # noqa: E402

T3 = {"user": 1000, "group": 1000, "extra_groups": []}


class Rules(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(dir="/work"))
        self.addCleanup(shutil.rmtree, self.root)
        self.root.chmod(0o755)
        self.write("configuration.yaml", "a: 1\n")
        self.write("secrets.yaml", "pw: x\n")
        self.write("packages/secrets.yaml", "pw: y\n")
        self.write("home-assistant_v2.db", "db\n")
        self.write(".storage/auth", "token\n", 0o600)
        self.write(".storage/core.config", "c\n")

    def write(self, name, text, mode=0o644):
        path = self.root / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text)
        path.chmod(mode)
        return path

    def apply(self, *full, dry_run=False):
        run = config_access.Pass(full, dry_run)
        run.run(self.root)
        self.assertEqual(run.counts["errors"], 0, run.error_paths)
        return run.counts

    def t3(self, script):
        """Run a shell script as t3 in the tree; returns (succeeded, stdout)."""
        done = subprocess.run(
            ["sh", "-c", script], cwd=self.root, capture_output=True, text=True, **T3
        )
        return done.returncode == 0, done.stdout

    def assert_t3_can(self, script):
        self.assertTrue(self.t3(script)[0], script)

    def assert_t3_cannot(self, script):
        self.assertFalse(self.t3(script)[0], script)

    def test_ordinary_files_are_editable(self):
        self.assert_t3_cannot("echo b >> configuration.yaml")
        self.apply()
        self.assert_t3_can("echo b >> configuration.yaml && echo c > packages/new.yaml")

    def test_scripts_stay_executable(self):
        self.write("run.sh", "#!/bin/sh\nexit 0\n", 0o755)
        self.apply()
        self.assert_t3_can("./run.sh")

    def test_protected_files_are_unreadable(self):
        self.apply()
        for name in ("secrets.yaml", "packages/secrets.yaml", "home-assistant_v2.db",
                     ".storage/auth", ".storage/core.config"):
            self.assert_t3_cannot(f"cat {name}")

    def test_full_opens_only_its_own_paths(self):
        self.apply("storage")
        self.assert_t3_can("cat .storage/auth && echo x >> .storage/core.config")
        self.assert_t3_cannot("cat secrets.yaml")

    def test_changing_full_back_to_none(self):
        self.apply("secrets", "storage")
        self.assert_t3_can("echo mine > n && mv n secrets.yaml && echo x > .storage/new")
        self.apply()
        self.assert_t3_cannot("cat secrets.yaml")
        self.assert_t3_cannot("cat .storage/new")

    def test_changing_none_to_full(self):
        self.apply()
        self.apply("secrets", "storage", "database")
        self.assert_t3_can("cat secrets.yaml .storage/auth home-assistant_v2.db")

    def test_renaming_does_not_unlock(self):
        self.apply()
        self.assert_t3_can("mv secrets.yaml x.yaml && mv .storage st")
        self.apply()
        self.assert_t3_cannot("cat x.yaml")
        self.assert_t3_cannot("cat st/core.config")

    def test_links_are_not_followed(self):
        outside = Path(tempfile.mkdtemp(dir="/work"))
        self.addCleanup(shutil.rmtree, outside)
        outside.chmod(0o755)
        secret = outside / "token"
        secret.write_text("t\n")
        secret.chmod(0o640)
        before = stat.S_IMODE(secret.stat().st_mode)
        self.apply()
        self.assert_t3_can(f"ln -s {secret} a.yaml && ln -s {outside} dir && ln -s secrets.yaml b")
        self.apply()
        self.assert_t3_cannot("cat a.yaml")
        self.assert_t3_cannot("cat b")
        self.assertEqual(stat.S_IMODE(secret.stat().st_mode), before)

    def test_t3_owned_protected_file_is_taken_over(self):
        self.apply()
        self.assert_t3_can("rm -f secrets.yaml && echo mine > secrets.yaml")
        self.apply()
        self.assert_t3_cannot("cat secrets.yaml")

    def test_rules_return_after_home_assistant_replaces_files(self):
        self.apply()
        for name in ("secrets.yaml", "configuration.yaml"):
            self.write("tmp", "new\n").rename(self.root / name)
        self.apply()
        self.assert_t3_cannot("cat secrets.yaml")
        self.assert_t3_can("echo b >> configuration.yaml")

    def test_replaced_files_do_not_gain_access(self):
        self.apply()
        for name, mode in ((".storage/auth", 0o600), ("configuration.yaml", 0o644)):
            temporary = self.root / Path(name).parent / "tmp"
            with os.fdopen(os.open(temporary, os.O_CREAT | os.O_WRONLY, 0o600), "w") as new:
                new.write("new\n")
            temporary.chmod(mode)
            temporary.rename(self.root / name)
        self.apply()
        self.assertEqual(stat.S_IMODE((self.root / ".storage/auth").stat().st_mode), 0o600)
        mode = stat.S_IMODE((self.root / "configuration.yaml").stat().st_mode)
        self.assertEqual(mode & 0o111, 0, oct(mode))
        self.assert_t3_can("echo b >> configuration.yaml")
        self.assertEqual(self.apply()["changed"], 0)

    def test_private_files_stay_private(self):
        key = self.write("ssh/id", "key\n", 0o600)
        self.apply()
        self.assert_t3_cannot("cat ssh/id")
        self.assertEqual(stat.S_IMODE(key.stat().st_mode), 0o600)

    def test_pipes_are_skipped(self):
        os.mkfifo(self.root / "pipe")
        self.assertEqual(self.apply()["skipped"], 1)

    def test_second_pass_changes_nothing(self):
        self.assertGreater(self.apply()["changed"], 0)
        self.assertEqual(self.apply()["changed"], 0)

    def test_dry_run_changes_nothing(self):
        self.assertGreater(self.apply(dry_run=True)["changed"], 0)
        self.assert_t3_cannot("echo b >> configuration.yaml")


if __name__ == "__main__":
    unittest.main()
