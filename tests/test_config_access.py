"""Rules tests. They need root and a file system with ACLs: run tests/run.sh."""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, os.environ.get("APP_LIB", "/usr/lib/t3-app"))
import config_access  # noqa: E402

T3 = {"user": 1000, "group": 1000, "extra_groups": []}


class Tree(unittest.TestCase):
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

    def replace_with_files_without_room_for_an_acl(self):
        """As t3: secrets.yaml and .storage, full of other extended attributes."""
        self.apply()
        self.assert_t3_can(
            "rm secrets.yaml && echo mine > secrets.yaml && mv .storage old && mkdir .storage"
        )
        fill = (
            "import os\nfor name in ('secrets.yaml', '.storage'):\n"
            "    for kind in ('access', 'default'):\n"
            "        try: os.removexattr(name, 'system.posix_acl_' + kind)\n"
            "        except OSError: pass\n"
            "    os.chmod(name, 0o777)\n"
            "    for size in (1000, 100, 10, 1):\n"
            "        try:\n"
            "            for i in range(99): os.setxattr(name, f'user.{size}.{i}', b'x' * size)\n"
            "        except OSError: pass\n"
        )
        subprocess.run([sys.executable, "-c", fill], cwd=self.root, check=True, **T3)


class Rules(Tree):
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

    def test_a_file_that_cannot_take_an_acl_is_closed_anyway(self):
        self.replace_with_files_without_room_for_an_acl()
        self.apply()
        self.write("tmp", "new\n").rename(self.root / ".storage/new")
        self.assert_t3_cannot("cat secrets.yaml")
        self.assert_t3_cannot("cat .storage/new")

    def test_a_file_held_open_with_a_lease_is_closed_anyway(self):
        self.apply()
        self.assert_t3_can("rm secrets.yaml && echo mine > secrets.yaml")
        hold = (
            "import fcntl, os, signal, time\nsignal.signal(signal.SIGIO, signal.SIG_IGN)\n"
            "fd = os.open('secrets.yaml', os.O_RDWR)\n"
            "fcntl.fcntl(fd, fcntl.F_SETLEASE, fcntl.F_WRLCK)\nprint(flush=True)\ntime.sleep(60)"
        )
        holder = subprocess.Popen(
            [sys.executable, "-c", hold], cwd=self.root, stdout=subprocess.PIPE, **T3
        )
        self.addCleanup(holder.communicate)
        self.addCleanup(holder.kill)
        holder.stdout.readline()
        run = config_access.Pass()
        run.run(self.root)
        self.assertEqual(run.counts["exposed"], 1)  # the first pass must not call this fine
        info = (self.root / "secrets.yaml").stat()
        self.assertEqual((info.st_uid, stat.S_IMODE(info.st_mode)), (0, 0o600))

    def test_very_deep_folders_do_not_stop_the_rules(self):
        self.apply()
        self.assert_t3_can("for i in $(seq 1200); do mkdir d && cd -P d || exit 1; done")
        self.write("tmp", "new\n").rename(self.root / "secrets.yaml")
        run = config_access.Pass()
        run.run(self.root)
        self.assertEqual((run.counts["errors"], run.counts["exposed"]), (1, 0))
        self.assert_t3_cannot("cat secrets.yaml")

    def test_a_protected_file_in_a_very_deep_folder_does_not_stop_the_app(self):
        self.apply()
        self.assert_t3_can(
            "n=$(printf %0200d 0); for i in $(seq 201); do"
            " mkdir $n && cd -P $n && echo a > secrets.yaml || exit 1; done"
        )
        run = config_access.Pass()
        run.run(self.root)
        self.assertEqual((run.counts["errors"], run.counts["exposed"]), (1, 0))
        self.assertIn("too many folders", run.error_paths[0])
        self.assertEqual(run.counts["protected"], 6 + 200)

    def test_second_pass_changes_nothing(self):
        self.assertGreater(self.apply()["changed"], 0)
        self.assertEqual(self.apply()["changed"], 0)

    def test_dry_run_changes_nothing(self):
        self.assertGreater(self.apply(dry_run=True)["changed"], 0)
        self.assert_t3_cannot("echo b >> configuration.yaml")

    def test_only_named_entries(self):
        self.apply()
        for name in ("secrets.yaml", "home-assistant_v2.db"):
            self.write("tmp", "new\n").rename(self.root / name)
        config_access.Pass().run(self.root, ["secrets.yaml", "gone"])
        self.assert_t3_cannot("cat secrets.yaml")
        self.assert_t3_can("cat home-assistant_v2.db")


class Watch(Tree):
    """The program that keeps running."""

    def setUp(self):
        super().setUp()
        self.state = Path(tempfile.mkdtemp(dir="/work")) / "rules.json"
        self.addCleanup(shutil.rmtree, self.state.parent)

    def watch(self):
        program = subprocess.Popen(
            [sys.executable, config_access.__file__, self.root, "--watch", self.state]
        )
        self.addCleanup(program.wait)
        self.addCleanup(program.terminate)
        self.eventually(self.state.exists)
        return program

    def eventually(self, check):
        deadline = time.monotonic() + 5
        while not check():
            self.assertLess(time.monotonic(), deadline, "did not happen")
            time.sleep(0.01)

    def test_replaced_files_at_the_top_are_handled_at_once(self):
        self.watch()
        for name in ("secrets.yaml", "home-assistant_v2.db"):
            self.write("tmp", "new\n").rename(self.root / name)
            self.eventually(lambda name=name: not self.t3(f"cat {name}")[0])
        self.write("tmp", "new\n").rename(self.root / "configuration.yaml")
        self.eventually(lambda: self.t3("echo b >> configuration.yaml")[0])

    def test_a_new_folder_is_handled_with_its_contents(self):
        self.watch()
        outside = Path(tempfile.mkdtemp(dir="/work"))
        (outside / "secrets.yaml").write_text("pw\n")
        outside.chmod(0o755)
        outside.rename(self.root / "restored")
        self.eventually(lambda: not self.t3("cat restored/secrets.yaml")[0])

    def test_a_file_without_room_for_an_acl_does_not_keep_it_busy(self):
        self.replace_with_files_without_room_for_an_acl()
        stat_file = Path(f"/proc/{self.watch().pid}/stat")
        time.sleep(0.5)

        def ticks():  # processor time used, in hundredths of a second
            return sum(map(int, stat_file.read_text().rsplit(") ", 1)[1].split()[11:13]))

        before = ticks()
        time.sleep(1)
        self.assertLess(ticks() - before, 20)

    def test_state_says_when_the_last_pass_was(self):
        self.watch()
        state = json.loads(self.state.read_text())
        self.assertLess(time.time() - state["at"], 5)
        self.assertEqual(state["errors"], 0)


if __name__ == "__main__":
    unittest.main()
