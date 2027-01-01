"""Rules tests. They need root and a file system with ACLs: run tests/run.sh."""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.environ.get("APP_LIB", "/usr/lib/t3-app"))
import config_access  # noqa: E402

T3_UID = config_access.T3_UID
T3 = {"user": T3_UID, "group": T3_UID, "extra_groups": []}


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
        """Run a shell script as t3 in the tree; returns (succeeded, stdout, stderr)."""
        done = subprocess.run(
            ["sh", "-c", script], cwd=self.root, capture_output=True, text=True, **T3
        )
        return done.returncode == 0, done.stdout, done.stderr

    def assert_t3_can(self, script):
        done, _, errors = self.t3(script)
        self.assertTrue(done, f"{script}\n{errors[-500:]}")

    def assert_t3_cannot(self, script):
        self.assertFalse(self.t3(script)[0], script)

    def as_t3(self, code, *names):
        """Run Python as t3 for each name in the tree."""
        code = f"import os, struct, sys\nfor name in sys.argv[1:]:\n{textwrap.indent(code, '    ')}"
        subprocess.run([sys.executable, "-c", code, *names], cwd=self.root, check=True, **T3)

    def deny_itself(self, *names):
        """As t3: give its own entries the rules' mark for closed ones."""
        acl = config_access.with_t3(config_access.acl_from_mode(0o755), 0)
        raw = config_access.VERSION + b"".join(config_access.ENTRY.pack(*e) for e in acl)
        self.as_t3(f"os.setxattr(name, 'system.posix_acl_access', {raw!r})", *names)

    def fill(self, *names):
        """As t3: leave its own entries no room for an ACL."""
        self.as_t3(
            "for kind in ('access', 'default'):\n"
            "    try: os.removexattr(name, 'system.posix_acl_' + kind)\n"
            "    except OSError: pass\n"
            "try: os.chmod(name, 0o777)\n"
            "except OSError: pass  # root's\n",
            *names,
        )
        self.fill_rest(*names)

    def fill_rest(self, *names):
        """As t3: use all the room that is left for attributes."""
        self.as_t3(
            "for size in (1000, 100, 10, 1):\n"
            "    try:\n"
            "        for i in range(99): os.setxattr(name, f'user.{size}.{i}', b'x' * size)\n"
            "    except OSError: pass\n",
            *names,
        )

    def replace_with_files_without_room_for_an_acl(self):
        self.apply()
        self.assert_t3_can(
            "rm secrets.yaml && echo mine > secrets.yaml && mv .storage old && mkdir .storage"
        )
        self.fill("secrets.yaml", ".storage")

    def hold_with_a_lease(self):
        """As t3: a secrets.yaml of its own that nobody else can open."""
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
        self.write("home-assistant_v2.db-journal", "db\n")
        self.apply()
        for name in ("secrets.yaml", "packages/secrets.yaml", "home-assistant_v2.db",
                     "home-assistant_v2.db-journal",
                     ".storage/auth", ".storage/core.config"):
            self.assert_t3_cannot(f"cat {name}")

    def test_key_files_at_the_top_are_closed(self):
        for name in ("bridge-key.pem", "server.key", "packages/cacert.pem"):
            self.write(name, "key\n")
        self.apply()
        self.assert_t3_cannot("cat bridge-key.pem")
        self.assert_t3_cannot("cat server.key")
        self.assert_t3_cannot("mv server.key packages/x.txt && cat packages/x.txt")
        self.assert_t3_can("cat packages/cacert.pem")  # tools bring files like this
        self.apply("storage", "database")
        self.assert_t3_cannot("cat bridge-key.pem")
        self.apply("secrets")
        self.assert_t3_can("cat bridge-key.pem")

    def test_private_key_files_stay_private_when_secrets_are_full(self):
        self.write("new.key", "key\n", 0o600)
        self.apply("secrets")
        self.assert_t3_cannot("cat new.key")
        self.assertEqual((self.root / "new.key").stat().st_mode & 0o777, 0o600)
        (self.root / "new.key").chmod(0o644)  # its owner opens it
        self.apply("secrets")
        self.assert_t3_can("cat new.key")
        self.write("old.key", "key\n", 0o600)
        self.apply()
        self.apply("secrets")
        self.assert_t3_cannot("cat old.key")

    def test_a_private_key_file_stays_private_under_another_name(self):
        self.write("old.key", "key\n", 0o600)
        self.write("keys.pem/id", "key\n").parent.chmod(0o700)
        self.apply()
        self.assert_t3_can("rm secrets.yaml && mv old.key secrets.yaml && mv keys.pem x.db")
        self.apply("secrets", "database")
        self.assert_t3_cannot("cat secrets.yaml")
        self.assert_t3_cannot("cat x.db/id")
        for name in ("secrets.yaml", "x.db"):  # until its owner opens it
            (self.root / name).chmod(0o755)
        self.apply("secrets", "database")
        self.assert_t3_can("cat secrets.yaml x.db/id")

    def test_key_files_in_storage_follow_its_option(self):
        self.write(".storage/ca.pem", "key\n", 0o600)
        self.apply("storage")
        self.assert_t3_can("cat .storage/ca.pem")

    def test_full_opens_only_its_own_paths(self):
        self.apply("storage")
        self.assert_t3_can("cat .storage/auth && echo x >> .storage/core.config")
        self.assert_t3_cannot("cat secrets.yaml")

    def test_full_does_not_open_what_another_option_closed(self):
        self.write("ssh/id", "key\n", 0o600).parent.chmod(0o700)
        self.write("id", "key\n", 0o600)
        for full, script, path in (
            ("database", "mv .storage x.db", "x.db/core.config"),
            ("database", "mv secrets.yaml x.db", "x.db"),
            ("database", "mv ssh x.db", "x.db/id"),
            ("database", "mv id x.db", "x.db"),
            ("database", "mv packages x.db", "x.db/secrets.yaml"),
            ("secrets", "mv secrets.yaml s; mv .storage secrets.yaml", "secrets.yaml/core.config"),
            ("secrets", "mv id packages/secrets.yaml", "packages/secrets.yaml"),
            ("storage", "mv secrets.yaml .storage/s", ".storage/s"),
            ("storage", "mv home-assistant_v2.db .storage/d", ".storage/d"),
            ("storage", "mv id .storage/id", ".storage/id"),
            ("storage", "mv .storage s; mv ssh .storage", ".storage/id"),
            ("storage", "mv .storage s; mv packages .storage", ".storage/secrets.yaml"),
        ):
            for first in ((), (full,)):  # the option was changed, or always so
                with self.subTest(full=full, script=script, first=first):
                    tree, kept = self.root, self.root.with_suffix(".kept")
                    subprocess.run(["cp", "-a", tree, kept], check=True)
                    try:
                        self.apply(*first)
                        self.apply(full)
                        self.assert_t3_can(script)
                        self.apply(full)
                        self.assertTrue((self.root / path).exists())
                        self.assert_t3_cannot(f"cat {path}")
                    finally:
                        shutil.rmtree(tree)
                        kept.rename(tree)

    def test_what_one_option_closed_is_not_taken_for_anothers_later(self):
        self.write("ssh/id", "key\n", 0o600).parent.chmod(0o700)
        self.apply()
        self.assert_t3_can("mv secrets.yaml x.db && mv .storage s && mv ssh .storage")
        self.apply()
        self.apply("database", "storage")
        self.assert_t3_cannot("cat x.db")
        self.assert_t3_cannot("cat .storage/id")

    def test_full_opens_what_was_closed_before_whatever_its_mode(self):
        self.write("secrets.yaml", "pw\n", 0o600)
        self.write("home-assistant_v2.db", "db\n", 0o600)
        self.apply()
        self.assert_t3_can("echo mine > n && mv n packages/secrets.yaml")
        self.apply()
        self.apply("secrets", "database")
        self.assert_t3_can("cat secrets.yaml packages/secrets.yaml home-assistant_v2.db")
        self.assertEqual(self.apply("secrets", "database")["changed"], 0)

    def test_an_entry_opens_only_when_all_that_closed_it_are_full(self):
        self.write(".storage/secrets.yaml", "pw\n")
        self.apply()
        # What the agent moved to one protected name and then to another.
        self.assert_t3_can("mv configuration.yaml x.db")
        self.apply()
        self.assert_t3_can("rm secrets.yaml && mv x.db secrets.yaml")
        self.apply()
        self.apply("database")
        self.assert_t3_can("mv secrets.yaml x")
        self.apply("database")
        self.assert_t3_cannot("cat x")
        self.apply("storage")
        self.assert_t3_can("mv .storage/secrets.yaml y")
        self.apply("storage")
        self.assert_t3_cannot("cat y")
        self.apply("storage", "secrets", "database")
        self.assert_t3_can("cat x y")

    def test_a_private_file_opens_when_its_owner_opens_it(self):
        key = self.write("id", "key\n", 0o600)
        self.apply()
        self.assert_t3_can("mv id x.db")
        self.apply()
        self.apply("database")
        self.assert_t3_cannot("cat x.db")
        (self.root / "x.db").rename(key)
        self.apply("database")
        self.assert_t3_cannot("cat id")
        key.chmod(0o644)
        self.apply("database")
        self.assert_t3_can("cat id")

    def test_a_deny_without_a_reason_stays(self):
        self.apply()
        for name in ("a", "b.db"):
            path = self.write(name, "x\n")
            acl = config_access.with_t3(config_access.acl_from_mode(0o644), 0)
            with path.open() as file:
                config_access.write_acl(file.fileno(), config_access.ACCESS, acl)
        self.apply("database")
        self.assert_t3_cannot("cat a")
        self.assert_t3_cannot("cat b.db")

    def test_the_reason_is_written_when_t3_cannot_change_it_any_more(self):
        self.apply()
        self.assert_t3_can("mv configuration.yaml packages/secrets.yaml")
        order, setxattr = [], os.setxattr

        def spy(entry, name, value):
            order.append(name)
            setxattr(entry, name, value)

        with mock.patch.object(config_access.os, "setxattr", spy):
            self.apply()
        self.assertEqual(order, [config_access.ACCESS, config_access.RECORD])

    def test_links_of_t3_with_protected_names_are_removed(self):
        self.apply()
        self.assert_t3_can(
            "mv .storage old && mkdir s && ln -s s .storage"
            " && rm secrets.yaml packages/secrets.yaml && ln -s s.yaml secrets.yaml"
            " && mkfifo packages/secrets.yaml && ln -s a b"
        )
        self.apply(dry_run=True)
        self.assertTrue((self.root / ".storage").is_symlink())
        self.apply()
        for name in (".storage", "secrets.yaml", "packages/secrets.yaml"):
            self.assertFalse(os.path.lexists(self.root / name), name)
        self.assertTrue((self.root / "b").is_symlink())
        self.assert_t3_can("ln -s a .storage")
        self.apply("storage")
        self.assertTrue((self.root / ".storage").is_symlink())

    def test_links_of_the_user_are_fine_if_they_lead_to_something_closed(self):
        (self.root / "packages/secrets.yaml").unlink()
        (self.root / "packages/secrets.yaml").symlink_to("../secrets.yaml")
        (self.root / "nowhere.db").symlink_to("nowhere")
        (self.root / "nothing.db").symlink_to("/dev/null")
        (self.root / "private").mkdir(0o700)
        self.write("private/s.yaml", "pw\n")
        (self.root / "hidden.db").symlink_to("private/s.yaml")
        run = config_access.Pass()
        run.run(self.root)
        self.assertEqual(run.error_paths, [])
        self.write("open.yaml", "pw\n")
        (self.root / "b").mkdir()
        link = self.root / "b/secrets.yaml"
        problem = f"{link}: agents can read what this link leads to"
        for target in ("../open.yaml", "/proc/version", "../mine.yaml"):  # /proc has no ACLs
            with self.subTest(target):
                link.unlink(missing_ok=True)
                link.symlink_to(target)
                self.assert_t3_can("rm -f mine.yaml; echo x > mine.yaml; chmod 0 mine.yaml")
                run = config_access.Pass()
                run.run(self.root)
                self.assertEqual((run.error_paths, run.counts["exposed"]), ([problem], 0))
                self.assertTrue(link.is_symlink())
        self.assertEqual(self.main(), 0)  # no reason to keep the app from starting

    def test_a_link_of_t3_that_leads_to_something_closed_stays_in_a_folder(self):
        self.apply()
        self.assert_t3_can("mkdir a && ln -s ../secrets.yaml a/secrets.yaml")
        self.assert_t3_can("ln -s secrets.yaml l.db")
        self.apply()
        self.assertTrue((self.root / "a/secrets.yaml").is_symlink())
        self.assertFalse((self.root / "l.db").is_symlink())
        for target in ("../n", "../b", "../mine"):  # nowhere, open to t3, its own
            with self.subTest(target):
                self.write("b", "x\n")
                self.assert_t3_can(f"touch mine; chmod 0 mine; ln -sf {target} a/secrets.yaml")
                self.apply()
                self.assertFalse((self.root / "a/secrets.yaml").is_symlink())

    def test_links_of_the_first_user_of_another_system_are_not_t3s(self):
        self.write("s.yaml", "pw\n")
        (self.root / "secrets.yaml").unlink()
        (self.root / "secrets.yaml").symlink_to("s.yaml")
        key = self.write("id", "key\n", 0o600)
        subprocess.run(["chown", "-Rh", "1000:1000", self.root], check=True)
        config_access.Pass().run(self.root)
        self.assertTrue((self.root / "secrets.yaml").is_symlink())
        self.assertEqual(key.stat().st_uid, 1000)
        self.assert_t3_cannot("cat id")

    def test_a_link_in_a_very_deep_folder_does_not_stop_the_app(self):
        self.apply()
        self.assert_t3_can(
            "n=$(printf %0200d 0); for i in $(seq 25); do mkdir $n && cd -P $n || exit 1; done;"
            " ln -s x secrets.yaml"
        )
        self.assertEqual(self.main(), 0)
        self.assert_t3_can(
            "n=$(printf %0200d 0); for i in $(seq 25); do cd -P $n || exit 1; done;"
            " [ ! -L secrets.yaml ]"
        )

    def test_a_protected_name_on_another_disk_is_a_problem(self):
        run = config_access.Pass()
        run.run("/mnt")
        problem = "/mnt/.storage: this is on another disk, which this app leaves alone"
        self.assertEqual(run.error_paths, [problem])

    def test_t3_cannot_say_what_closed_a_file(self):
        # Its own file, which it can also close itself, and root's that it may write to.
        for make in ("echo mine > secrets.yaml", "mv configuration.yaml secrets.yaml"):
            for option, elsewhere in (("database", "x.db"), ("storage", ".storage/x")):
                with self.subTest(make=make, option=option):
                    self.write("configuration.yaml", "a: 1\n")
                    self.apply(option)
                    self.assert_t3_can(f"rm -f secrets.yaml; {make}")
                    claim = f"os.setxattr(name, {config_access.RECORD!r}, {option.encode()!r})"
                    self.as_t3(claim, "secrets.yaml")
                    if make.startswith("echo"):
                        self.deny_itself("secrets.yaml")
                    self.apply(option)
                    self.assert_t3_can(f"mv secrets.yaml {elsewhere}")
                    self.apply(option)
                    self.assert_t3_cannot(f"cat {elsewhere}")

    def test_t3_cannot_leave_no_room_for_the_rules(self):
        self.apply("storage")
        self.fill("configuration.yaml", "packages")
        self.assert_t3_can("mv configuration.yaml packages/secrets.yaml")
        # A folder of its own can also have ACLs that are too large to add to.
        self.assert_t3_can("mkdir x.db")
        mask = (config_access.MASK, 5, config_access.NO_ID)
        rest = sorted([*config_access.acl_from_mode(0o755), mask], key=lambda e: e[0])
        rest = [config_access.ENTRY.pack(*entry) for entry in rest]
        start, end = config_access.VERSION + rest[0], b"".join(rest[1:])
        self.as_t3(
            "for kind in ('access', 'default'):\n"
            "    for count in range(500, 0, -1):\n"
            "        users = b''.join(struct.pack('<HHI', 2, 4, 2000 + i) for i in range(count))\n"
            f"        acl = {start!r} + users + {end!r}\n"
            "        try: os.setxattr(name, 'system.posix_acl_' + kind, acl); break\n"
            "        except OSError: pass\n",
            "x.db",
        )
        self.apply("storage")
        self.assert_t3_cannot("ls x.db")
        self.assert_t3_can("mv packages/secrets.yaml .storage/a")
        self.apply("storage")
        self.assert_t3_cannot("cat .storage/a")

    def test_a_folder_named_like_a_database_does_not_open_secrets_in_it(self):
        self.apply("database")
        self.assert_t3_can("mkdir x.db")
        self.write("x.db/secrets.yaml", "pw\n")
        self.write("x.db/id", "key\n", 0o600)
        self.apply("database")
        self.assert_t3_cannot("cat x.db/secrets.yaml")
        self.assert_t3_cannot("cat x.db/id")

    def test_other_folders_than_config(self):
        self.apply()
        share = Path(tempfile.mkdtemp(dir="/work"))
        self.addCleanup(shutil.rmtree, share)
        share.chmod(0o755)
        subprocess.run(["cp", "-a", self.root / ".storage", share / "copy"], check=True)
        for name in ("secrets.yaml", "x.db"):
            (share / name).write_text("x\n")
        for options, readable in (((), ["x.db"]), (("--full=secrets",), ["x.db", "secrets.yaml"])):
            program = [sys.executable, config_access.__file__, share, "--not-config", *options]
            subprocess.run(program, check=True, capture_output=True)
            for name in ("x.db", "secrets.yaml", "copy/core.config"):
                self.assertEqual(self.t3(f"cat {share}/{name}")[0], name in readable, name)

    def test_files_made_since_the_last_pass_open_with_their_option(self):
        self.apply()
        self.write(".storage/new", "n\n", 0o600)
        self.apply("storage")
        self.assert_t3_can("cat .storage/new .storage/auth")

    def test_no_folder_of_t3_escapes_the_rules(self):
        self.apply()
        for name in ("private", "denied", "filled"):
            self.assert_t3_can(f"mkdir {name}")
        self.assert_t3_can("chmod 700 private")
        self.deny_itself("denied")
        self.fill("filled")
        for name in ("private", "denied", "filled"):
            self.write(f"{name}/secrets.yaml", "pw\n")
        run = config_access.Pass()
        run.run(self.root)
        for name in ("private", "denied", "filled"):
            self.assertTrue((self.root / name / "secrets.yaml").exists())
            self.assert_t3_cannot(f"cat {name}/secrets.yaml")

    def test_exit_status_says_whether_t3_may_start(self):
        self.assertEqual(self.main(), 0)
        self.hold_with_a_lease()
        self.assertEqual(self.main(), 1)

    def main(self):
        program = [sys.executable, config_access.__file__, self.root]
        return subprocess.run(program, capture_output=True).returncode

    def test_other_file_systems_are_left_alone(self):
        run = config_access.Pass()
        run.run("/", ["proc", "dev", "sys"])
        self.assertEqual((run.counts["seen"], run.counts["skipped"]), (0, 3))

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

    def test_lists_the_closed_yaml_files_and_folders_that_are_not_hidden(self):
        self.write("lights.yaml", "a\n", 0o600)
        self.write("packages/Heating.YML", "a\n", 0o600)
        self.write("notes.txt", "a\n", 0o600)
        self.write(".cache/x.yaml", "a\n", 0o600)
        self.write(".hidden.yaml", "a\n", 0o600)
        self.write("open.yaml", "a\n")
        self.write("private/inside.yaml", "a\n", 0o600)
        (self.root / "private").chmod(0o700)
        os.chown(self.write("agents.yaml", "a\n", 0o600), T3_UID, T3_UID)
        self.write("secrets.yaml", "pw\n", 0o600)
        run = config_access.Pass()
        run.run(self.root)
        expected = [("lights.yaml", False), ("private", True), ("packages/Heating.YML", False)]
        self.assertEqual(
            run.closed_list(),
            [
                {"path": path, "folder": folder, "inode": (self.root / path).stat().st_ino}
                for path, folder in expected
            ],
        )
        self.assertEqual(len(run.closed), 3)

    def test_the_list_of_closed_files_has_an_end(self):
        for number in range(60):
            self.write(f"packages/{number}.yaml", "a\n", 0o600)
        self.write("z.yaml", "a\n", 0o600)
        run = config_access.Pass()
        run.run(self.root)
        self.assertEqual((len(run.closed_list()), len(run.closed)), (50, 61))
        self.assertEqual(run.closed_list()[0]["path"], "z.yaml")  # those at the top come first

    def test_private_files_stay_private(self):
        key = self.write("ssh/id", "key\n", 0o600)
        self.apply()
        self.assert_t3_cannot("cat ssh/id")
        self.assertEqual(stat.S_IMODE(key.stat().st_mode), 0o600)

    def test_a_file_made_private_while_a_pass_looks_at_it_stays_private(self):
        path = self.write("old.yaml", "a\n")
        read_acl = config_access.read_acl

        def chmod_first(fd, name):
            if os.fstat(fd).st_ino == path.stat().st_ino:
                path.chmod(0o600)
            return read_acl(fd, name)

        with mock.patch.object(config_access, "read_acl", chmod_first):
            self.apply()
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assert_t3_cannot("cat old.yaml")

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
        self.hold_with_a_lease()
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
            "n=$(printf %030d 0); for i in $(seq 201); do"  # longer than PATH_MAX
            " mkdir $n && cd -P $n && echo a > secrets.yaml || exit 1; done"
        )
        run = config_access.Pass()
        run.run(self.root)
        self.assertEqual((run.counts["errors"], run.counts["exposed"]), (1, 0))
        self.assertIn("too many folders", run.error_paths[0])
        self.assertEqual(run.counts["protected"], 6 + 200)

    def test_a_protected_file_with_a_path_too_long_for_apparmor_does_not_stop_the_app(self):
        # AppArmor lets nobody open a path of more than 8 KiB, but folders can be moved
        # into each other. One of the files is just past the limit, its folder is not.
        self.apply()
        self.assert_t3_can(
            "top=$PWD; mkdir a && cd a; for i in $(seq 100); do"
            " mkdir 12345678901 && cd -P 12345678901 && echo a > secrets.yaml || exit 1; done;"
            " cd $top; n=$(printf %0200d 0); for i in $(seq 37); do"
            " mkdir $n && cd -P $n || exit 1; done; mv $top/a ."
        )
        try:
            self.assertEqual(self.main(), 0)
            self.assert_t3_cannot("cat secrets.yaml")
        finally:  # or it cannot be deleted either
            self.assert_t3_can(
                "top=$PWD; n=$(printf %0200d 0); for i in $(seq 37); do cd -P $n || exit 1; done;"
                " mv a $top/"
            )
        self.apply()  # closes what it could not reach
        self.assert_t3_cannot("cat a/12345678901/secrets.yaml")

    def test_second_pass_changes_nothing(self):
        self.assertGreater(self.apply()["changed"], 0)
        self.assertEqual(self.apply()["changed"], 0)

    def test_dry_run_changes_nothing(self):
        os.chown(self.root / "secrets.yaml", T3_UID, T3_UID)
        self.assertGreater(self.apply(dry_run=True)["changed"], 0)
        self.assert_t3_cannot("echo b >> configuration.yaml")
        self.assertEqual((self.root / "secrets.yaml").stat().st_uid, T3_UID)

    def test_a_shallow_pass_leaves_out_what_is_in_folders(self):
        run = config_access.Pass(shallow=True)
        run.run(self.root, [".storage"])
        self.assertEqual(run.counts["seen"], 1)
        self.assert_t3_cannot("cat .storage/core.config")

    def test_only_named_entries(self):
        self.apply()
        for name in ("secrets.yaml", "home-assistant_v2.db"):
            self.write("tmp", "new\n").rename(self.root / name)
        config_access.Pass().run(self.root, ["secrets.yaml", "gone"])
        self.assert_t3_cannot("cat secrets.yaml")
        self.assert_t3_can("cat home-assistant_v2.db")


class OtherApps(Tree):
    """The folder with other apps' config folders."""

    def setUp(self):
        super().setUp()
        for path in list(self.root.iterdir()):
            shutil.rmtree(path) if path.is_dir() else path.unlink()
        self.write("esphome/lamp.yaml", "a: 1\n")
        self.write("esphome/secrets.yaml", "pw: x\n")
        self.write("esphome/id", "key\n", 0o600)
        self.write("esphome/x.db", "db\n")
        config_access.set_top(self.root, 0)

    def run_once(self, *full):
        """One round of the program that keeps running."""

        class Stop(BaseException):
            pass

        with (
            mock.patch.object(config_access.time, "sleep", side_effect=Stop),
            self.assertRaises(Stop),
        ):
            config_access.watch_other_apps(self.root, full)

    def test_closed_shows_no_names(self):
        self.assert_t3_cannot(f"ls {self.root}")
        self.assert_t3_cannot("cat esphome/lamp.yaml")

    def test_closed_leaves_no_mark_on_new_folders(self):
        self.write("zigbee2mqtt/configuration.yaml", "a: 1\n")
        self.assertEqual(os.listxattr(self.root / "zigbee2mqtt"), [])
        self.run_once()
        self.assert_t3_can("echo b >> zigbee2mqtt/configuration.yaml")

    def test_open_follows_the_rules(self):
        self.run_once()
        self.assert_t3_can("ls && echo b >> esphome/lamp.yaml && touch esphome/new.yaml")
        self.assert_t3_can("cat esphome/x.db")
        self.assert_t3_cannot("cat esphome/secrets.yaml")
        self.assert_t3_cannot("cat esphome/id")
        self.run_once("secrets")
        self.assert_t3_can("cat esphome/secrets.yaml")

    def test_agents_cannot_replace_an_apps_folder(self):
        """Home Assistant would mount what a link in its place leads to."""
        self.run_once()
        self.assert_t3_cannot("mv esphome moved")
        self.assert_t3_cannot("mkdir new")

    def test_nothing_is_open_before_the_first_pass_ends(self):
        seen = []
        visit = config_access.Pass.visit

        def spy(run, parent, name, *rest):
            visit(run, parent, name, *rest)
            seen.append(self.t3(f"ls {self.root}")[0])

        with mock.patch.object(config_access.Pass, "visit", spy):
            self.run_once()
        self.assertEqual(set(seen), {False})
        self.assert_t3_can("ls")

    def test_a_failed_pass_closes_it_until_one_succeeds(self):
        self.run_once()
        self.assert_t3_can("ls")
        visit = config_access.Pass.visit

        def fail(run, parent, name, *rest):
            if name == "secrets.yaml":
                raise OSError(5, "broken")
            visit(run, parent, name, *rest)

        with (
            mock.patch.object(config_access.Pass, "visit", fail),
            mock.patch("sys.stderr") as log,
        ):
            self.run_once()
        said = "".join(call.args[0] for call in log.write.call_args_list)
        self.assertRegex(said, r"is closed to agents: .*/esphome/secrets\.yaml")
        self.assert_t3_cannot(f"ls {self.root}")
        self.run_once()
        self.assert_t3_can("ls")

    def test_a_folder_it_cannot_look_into_closes_it(self):
        listdir = os.listdir

        def fail(fd):
            if os.readlink(f"/proc/self/fd/{fd}").endswith("/esphome"):
                raise OSError(5, "broken")
            return listdir(fd)

        with mock.patch.object(config_access.os, "listdir", fail):
            self.run_once()
        self.assert_t3_cannot(f"ls {self.root}")

    def test_other_problems_are_logged_and_leave_it_open(self):
        (self.root / "esphome/real.yaml").write_text("pw\n")
        (self.root / "esphome/secrets.yaml").unlink()
        (self.root / "esphome/secrets.yaml").symlink_to("real.yaml")
        with mock.patch("sys.stderr") as log:
            self.run_once()
        said = "".join(call.args[0] for call in log.write.call_args_list)
        self.assertIn("agents can read what this link leads to", said)
        self.assert_t3_can("ls")

    def test_it_keeps_trying_when_it_can_change_nothing(self):
        with mock.patch.object(config_access.os, "open", side_effect=OSError(5, "broken")):
            self.run_once()
        self.assert_t3_cannot(f"ls {self.root}")
        self.run_once()
        self.assert_t3_can("ls")

    def test_folders_closed_to_others_do_not_look_more_open(self):
        """PostgreSQL, for one, does not start if they do."""
        self.write("postgres/file", "x\n", 0o640)
        folder = self.root / "postgres"
        folder.chmod(0o750)
        for _ in range(2):
            self.run_once()
            self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o750)
            self.assertEqual(stat.S_IMODE((folder / "file").stat().st_mode), 0o640)
        self.assert_t3_can("ls postgres && cat postgres/file")
        self.assert_t3_cannot("touch postgres/new")

    def as_app(self, script):
        """Run a shell script as an app that has a user of its own."""
        user = {"user": 1234, "group": 1234, "extra_groups": []}
        return subprocess.run(["sh", "-c", script], cwd=self.root, **user).returncode == 0

    def app_folder(self, mode):
        folder = self.root / "app"
        folder.mkdir()
        os.chown(folder, 1234, 1234)
        folder.chmod(mode)
        return folder

    def test_apps_keep_their_access_to_what_agents_make_or_replace(self):
        self.app_folder(0o770)
        self.assertTrue(self.as_app("echo a > app/file && echo a > app/secrets.yaml"))
        self.run_once()
        self.assert_t3_can("sed -i s/a/b/ app/file && mkdir app/new && echo c > app/new/file")
        self.assert_t3_can("rm -f app/secrets.yaml && echo b > app/secrets.yaml")
        self.run_once()
        self.assertTrue(self.as_app("echo b >> app/file && echo b >> app/new/file"))
        self.assertTrue(self.as_app("touch app/new/more && cat app/secrets.yaml"))
        self.assert_t3_can("echo c >> app/file && echo c >> app/new/file")
        self.assert_t3_cannot("cat app/secrets.yaml")

    def test_private_files_of_agents_stay_theirs(self):
        self.run_once()
        self.assert_t3_can("umask 077 && echo a > esphome/mine")
        self.run_once()
        self.assert_t3_can("echo b >> esphome/mine")

    def test_agents_lose_a_secrets_file_in_their_own_folder(self):
        self.run_once()
        self.assert_t3_can("umask 077 && mkdir esphome/p && echo a > esphome/p/secrets.yaml")
        self.run_once()
        self.assertEqual((self.root / "esphome/p/secrets.yaml").stat().st_uid, 0)
        self.assert_t3_cannot("cat esphome/p/secrets.yaml")

    def test_nothing_of_an_agent_runs_as_the_apps_user(self):
        self.app_folder(0o777)
        self.run_once()
        self.assert_t3_can("cp /bin/sh app/sh && chmod 6755 app/sh")
        self.run_once()
        self.assertEqual((self.root / "app/sh").stat().st_uid, 1234)
        self.assertEqual((self.root / "app/sh").stat().st_mode & 0o6000, 0)

    def test_what_apps_make_gets_the_mode_they_ask_for(self):
        """A default ACL would take the place of their umask, and of one they set."""
        folder = self.app_folder(0o755)
        self.run_once()
        self.assertTrue(self.as_app("umask 077 && echo a > app/private && mkdir app/folder"))
        self.assertEqual(stat.S_IMODE((folder / "private").stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((folder / "folder").stat().st_mode), 0o700)
        self.assert_t3_cannot("cat app/private")
        own = config_access.with_t3(config_access.acl_from_mode(0o755), 7)
        fd = os.open(folder, os.O_RDONLY)
        self.addCleanup(os.close, fd)
        config_access.write_acl(fd, config_access.DEFAULT, own)
        self.run_once()
        self.assertEqual(config_access.read_acl(fd, config_access.DEFAULT), own)

    def test_agents_get_what_the_group_has_not_what_the_mask_allows(self):
        path = self.write("app/file", "x\n", 0o600)
        fd = os.open(path, os.O_RDONLY)
        self.addCleanup(os.close, fd)
        acl = [
            (config_access.USER_OBJ, 6, config_access.NO_ID),
            (config_access.USER, 6, 1234),
            (config_access.GROUP_OBJ, 0, config_access.NO_ID),
            (config_access.MASK, 6, config_access.NO_ID),
            (config_access.OTHER, 0, config_access.NO_ID),
        ]
        config_access.write_acl(fd, config_access.ACCESS, acl)
        self.run_once()
        self.assert_t3_cannot("cat app/file")
        self.assertEqual(config_access.read_acl(fd, config_access.ACCESS), acl)

    def test_the_command_closes_it_and_says_if_it_could_not(self):
        self.run_once()
        program = [sys.executable, config_access.__file__, "--close"]
        self.assertEqual(subprocess.run([*program, self.root]).returncode, 0)
        self.assert_t3_cannot(f"ls {self.root}")
        done = subprocess.run([*program, self.root / "none"], capture_output=True)
        self.assertEqual(done.returncode, 1)


class Watch(Tree):
    """The program that keeps running."""

    def setUp(self):
        super().setUp()
        self.state = Path(tempfile.mkdtemp(dir="/work")) / "rules.json"
        self.addCleanup(shutil.rmtree, self.state.parent)

    def watch(self, *options, setup=""):
        code = f"import config_access, os, sys\n{setup}\nconfig_access.main(sys.argv[1:])"
        program = subprocess.Popen(
            [sys.executable, "-c", code, self.root, "--watch", self.state, *options],
            env={**os.environ, "PYTHONPATH": os.path.dirname(config_access.__file__)},
            stderr=subprocess.DEVNULL,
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

    def test_files_made_or_changed_in_place_are_handled_at_once(self):
        self.watch()
        self.write("new.yaml", "n\n")
        self.eventually(lambda: self.t3("echo b >> new.yaml")[0])
        secrets = self.root / "secrets.yaml"
        secrets.unlink()
        secrets.write_text("made in place\n")  # and no change of its mode after that
        self.eventually(lambda: not self.t3("cat secrets.yaml")[0])
        os.removexattr(secrets, config_access.ACCESS)
        secrets.chmod(0o644)
        self.eventually(lambda: not self.t3("cat secrets.yaml")[0])

    def test_changes_in_folders_are_handled_by_the_next_full_pass(self):
        often = "config_access.FULL_PASS_SECONDS = 0.2"
        cannot_watch = "config_access.Changes = lambda root: os.listdir('/none')"
        for setup in (often, f"{often}\n{cannot_watch}"):
            with self.subTest(setup):
                self.state.unlink(missing_ok=True)
                self.watch(setup=setup)
                self.write("packages/tmp", "new\n").rename(self.root / "packages/secrets.yaml")
                self.eventually(lambda: not self.t3("cat packages/secrets.yaml")[0])

    def test_lost_changes_lead_to_a_full_pass(self):
        with mock.patch.object(config_access.os, "read") as read:
            read.return_value = config_access.EVENT.pack(-1, config_access.IN_Q_OVERFLOW, 0, 0)
            changes = config_access.Changes(self.root)
            self.write("new", "n\n")
            changes.wait(1)
        self.assertTrue(changes.lost)
        passes = []

        class Stop(BaseException):
            pass

        def run(_, root, names=None):
            passes.append(names)
            if len(passes) == 2:
                raise Stop

        with (
            mock.patch.object(config_access, "Changes", return_value=changes),
            mock.patch.object(config_access.Pass, "run", run),
            self.assertRaises(Stop),
        ):
            config_access.watch(self.root, (), self.state)
        self.assertEqual(passes, [None, None])

    def test_options_count_while_it_runs(self):
        self.watch("--full", "database")
        self.assert_t3_can("cat home-assistant_v2.db")
        self.write("tmp", "new\n").rename(self.root / "home-assistant_v2.db")
        self.eventually(lambda: self.t3("echo b >> home-assistant_v2.db")[0])

    def test_a_long_full_pass_does_not_delay_protected_files(self):
        for i in range(300):
            self.write(f"big/{i}", "")
        self.check_a_long_pass()

    def test_many_links_do_not_delay_protected_files(self):
        looks = []
        for i in range(250):
            (self.root / str(i)).mkdir()
            (self.root / str(i) / "secrets.yaml").symlink_to("../secrets.yaml")
        run = config_access.Pass(look=lambda: looks.append(run.visited))
        run.run(self.root)
        self.assertGreaterEqual(looks.count(run.visited), 3)  # after the last visit

    def test_a_large_new_folder_does_not_delay_protected_files(self):
        run = config_access.Pass.run

        def spy(this, root, names=None):
            run(this, root, names)
            if names is None:
                for i in range(300):
                    self.write(f"big/{i}", "")

        with mock.patch.object(config_access.Pass, "run", spy):
            self.check_a_long_pass()

    def check_a_long_pass(self):
        visit, seen, readable = config_access.Pass.visit, [], []
        both = "cat secrets.yaml || cat home-assistant_v2.db"

        class Stop(BaseException):
            pass

        def spy(run, parent, name, *rest):
            visit(run, parent, name, *rest)
            if name.isdigit():
                seen.append(name)
            if len(seen) == 1:
                for name in ("secrets.yaml", "home-assistant_v2.db"):
                    self.write("tmp", "new\n").rename(self.root / name)
                readable.append(self.t3(both)[0])
                seen.append("")
            if len(seen) == 250:
                readable.append(self.t3(both)[0])
                raise Stop

        with mock.patch.object(config_access.Pass, "visit", spy), self.assertRaises(Stop):
            config_access.watch(self.root, (), self.state)
        self.assertEqual(readable, [True, False])

    def test_changes_during_a_full_pass_are_handled_after_it(self):
        (self.root / "big").mkdir()
        for i in range(300):
            (self.root / "big" / str(i)).touch()
        slow = (
            "import time; visit = config_access.Pass.visit\n"
            "def slow(this, parent, name, *rest):\n"
            "    visit(this, parent, name, *rest)\n"
            "    if name == '0': open(sys.argv[3] + '.go', 'w')\n"
            "    if name.isdigit(): time.sleep(0.002)\n"
            "config_access.Pass.visit = slow"
        )
        watch = threading.Thread(target=self.watch, kwargs={"setup": slow})
        watch.start()
        self.eventually(Path(f"{self.state}.go").exists)
        self.write("tmp", "new\n").rename(self.root / "configuration.yaml")
        watch.join()
        self.eventually(lambda: self.t3("echo b >> configuration.yaml")[0])

    def test_a_failed_look_leads_to_a_full_pass(self):
        run, passes = config_access.Pass.run, []

        class Stop(BaseException):
            pass

        def spy(this, root, names=None):
            passes.append(names)
            self.assertEqual(this.shallow, len(passes) == 2)  # a look must be short
            if len(passes) == 1:
                self.write("tmp", "new\n").rename(self.root / "secrets.yaml")
            elif names is None:
                raise Stop
            else:
                raise OSError("no")
            run(this, root, names)

        with mock.patch.object(config_access.Pass, "run", spy), self.assertRaises(Stop):
            config_access.watch(self.root, (), self.state)
        self.assertIn("secrets.yaml", passes[1])
        self.assertEqual((passes[0], passes[2:]), (None, [None]))

    def test_a_file_made_private_right_after_it_was_made_stays_private(self):
        """Many programs make a file first and then run chmod, while the rules look at it."""
        self.watch("--full=secrets")
        # Key files take another way through the rules, and stay private even with this option.
        files = [self.root / f"{n}.{'key' if n % 2 else 'yaml'}" for n in range(3000)]
        for number, path in enumerate(files):
            os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o644))
            if number % 3:
                time.sleep(number % 7 * 0.0001)
            path.chmod(0o600)
            if number % 100 == 99:
                time.sleep(0.05)
        self.write("shared.yaml", "a\n")
        self.eventually(lambda: self.t3("echo b >>shared.yaml")[0])
        self.assertEqual([p.name for p in files if p.stat().st_mode & 0o077], [])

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
