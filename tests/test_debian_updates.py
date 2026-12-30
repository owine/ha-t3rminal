import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROGRAM = "/scripts/debian_updates.py"
IMAGE = "ghcr.io/owine/ha-t3rminal:latest"

# What apt prints, from base-debian:trixie-2026.08.0, shortened.
START = "Reading package lists...\nBuilding dependency tree...\nCalculating upgrade...\n"
SECURITY = START + """\
2 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.
Inst libc6 [2.41-12+deb13u3] (2.41-12+deb13u6 Debian-Security:13/stable-security [arm64])
Conf libc6 (2.41-12+deb13u6 Debian-Security:13/stable-security [arm64])
Inst base-files [13.8+deb13u6] (13.8+deb13u8 Debian:13.8/stable [arm64])
Conf base-files (13.8+deb13u8 Debian:13.8/stable [arm64])
"""
ORDINARY = START + """\
2 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.
Inst gzip [1.13-1] (1.13-1+deb13u1 Debian:13.8/stable [arm64])
Inst tzdata [2026b-0+deb13u1] (2026f-0+deb13u1 Debian:13.8/stable, \
Debian:13-updates/stable-updates [all])
"""
# Lines can also end in what else the package waits for.
BOTH_SOURCES = START + """\
2 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.
Inst liblastlog2-2 [2.41-5] (2.41.5-0+deb13u1 Debian:13.8/stable, \
Debian-Security:13/stable-security [arm64]) [util-linux:arm64 on liblastlog2-2:arm64] \
[util-linux:arm64 ]
Inst curl [8.14.1-2+deb13u4] (8.14.1-2+deb13u7 Debian:13.8/stable, \
Debian-Security:13/stable-security [arm64]) []
"""
NOTHING = START + "0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.\n"

LIBC = ["libc6", "2.41-12+deb13u3", "2.41-12+deb13u6"]
FIXES = {"security": [LIBC], "other": 3}
NO_FIXES = {"security": [], "other": 3}


class Fakes(unittest.TestCase):
    """Stand-ins for docker and gh, which note how they were called."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def fake(self, name, output, status=0):
        (self.folder / "output").write_text(output)
        program = self.folder / name
        program.write_text(f"""#!{sys.executable}
import json, sys
from pathlib import Path
folder = Path({str(self.folder)!r})
body = sys.stdin.read() if "--body-file" in sys.argv else None
with open(folder / "calls", "a") as calls:
    print(json.dumps([sys.argv[1:], body]), file=calls)
print((folder / "output").read_text(), end="")
sys.exit({status})
""")
        program.chmod(0o755)

    def run_program(self, *arguments):
        return subprocess.run(
            [sys.executable, "-I", PROGRAM, *arguments], capture_output=True, text=True,
            env={**os.environ, "PATH": f"{self.folder}:{os.environ['PATH']}"},
        )

    def calls(self):
        path = self.folder / "calls"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


class Check(Fakes):
    def check(self, output):
        self.fake("docker", output)
        done = self.run_program("check", IMAGE)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.count("\n"), 1)  # it becomes a step's output
        return json.loads(done.stdout)

    def assert_fails(self, output, status=0):
        self.fake("docker", output, status)
        done = self.run_program("check", IMAGE)
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(done.stdout, "")
        return done.stderr

    def test_security(self):
        self.assertEqual(self.check(SECURITY), {"security": [LIBC], "other": 1})

    def test_ordinary_only(self):
        self.assertEqual(self.check(ORDINARY), {"security": [], "other": 2})

    def test_both_sources_on_one_line(self):
        self.assertEqual(self.check(BOTH_SOURCES), {"security": [
            ["curl", "8.14.1-2+deb13u4", "8.14.1-2+deb13u7"],
            ["liblastlog2-2", "2.41-5", "2.41.5-0+deb13u1"],
        ], "other": 0})

    def test_nothing_pending(self):
        self.assertEqual(self.check(NOTHING), {"security": [], "other": 0})

    def test_a_fresh_image_is_asked(self):
        self.check(NOTHING)
        [[arguments, _]] = self.calls()
        self.assertEqual(arguments, [
            "run", "--rm", "--pull", "always", "--user", "0", "--entrypoint", "bash", IMAGE,
            "-c", "apt-get update --error-on=any -qq && apt-get -s upgrade",
        ])

    def test_apt_failing(self):
        self.assertIn("exit status 100", self.assert_fails(START, 100))

    def test_failing_after_a_complete_answer(self):
        self.assert_fails(NOTHING, 100)

    def test_image_that_cannot_be_pulled(self):
        self.assertIn("exit status 125", self.assert_fails("", 125))

    def test_no_answer_is_not_nothing_pending(self):
        self.assert_fails("")

    def test_line_in_another_form(self):
        self.assert_fails(SECURITY.replace("Inst libc6 [2.41-12+deb13u3] (", "Inst libc6 <"))

    def test_fewer_lines_than_apt_counted(self):
        self.assert_fails(SECURITY.replace("Inst libc6", "Upgrade libc6"))


def issue(number, body, login="app/github-actions"):
    return {"number": number, "body": body, "author": {"login": login}}


class Issue(Fakes):
    def report(self, amd64, aarch64, issues=()):
        """Returns the calls that change something."""
        self.fake("gh", json.dumps(list(issues)))
        done = self.run_program(
            "issue", IMAGE, f"amd64={json.dumps(amd64)}", f"aarch64={json.dumps(aarch64)}")
        self.assertEqual(done.returncode, 0, done.stderr)
        return [call for call in self.calls() if call[0][:2] != ["issue", "list"]]

    def opened(self):
        """An issue as this program writes it."""
        [[_, body]] = self.report(FIXES, FIXES)
        (self.folder / "calls").unlink()
        return issue(12, body)

    def test_opens_one(self):
        [[arguments, body]] = self.report(FIXES, NO_FIXES)
        self.assertEqual(arguments[:2], ["issue", "create"])
        amd64, aarch64 = body.split("### amd64")[1].split("### aarch64")
        self.assertIn("| `libc6` | `2.41-12+deb13u3` | `2.41-12+deb13u6` |", amd64)
        self.assertIn("Other pending updates: 3", amd64)
        self.assertNotIn("libc6", aarch64)
        self.assertIn("Other pending updates: 3", aarch64)
        self.assertIn("release draft", body)
        self.assertIn("No user-facing changes", body)

    def test_one_architecture_is_enough(self):
        [[arguments, _]] = self.report(NO_FIXES, FIXES)
        self.assertEqual(arguments[:2], ["issue", "create"])

    def test_updates_the_open_one(self):
        ours = self.opened()
        more = {"security": [LIBC, ["curl", "1", "2"]], "other": 0}
        [[arguments, body]] = self.report(more, FIXES, [issue(20, "Another"), ours])
        self.assertEqual(arguments[:3], ["issue", "edit", "12"])
        self.assertIn("| `curl` | `1` | `2` |", body)

    def test_finds_an_issue_it_updated(self):
        [[_, body]] = self.report(FIXES, FIXES, [self.opened()])
        (self.folder / "calls").unlink()
        [[arguments, _]] = self.report(FIXES, FIXES, [issue(12, body)])
        self.assertEqual(arguments[:3], ["issue", "edit", "12"])

    def test_someone_elses_issue_is_left_alone(self):
        theirs = {**self.opened(), "author": {"login": "someone"}}
        self.assertEqual(self.report(NO_FIXES, NO_FIXES, [theirs]), [])

    def test_ordinary_updates_open_nothing(self):
        self.assertEqual(self.report(NO_FIXES, NO_FIXES, [issue(20, "Another")]), [])

    def test_closes_it_when_the_fixes_are_in(self):
        [[arguments, _]] = self.report(NO_FIXES, NO_FIXES, [self.opened()])
        self.assertEqual(arguments[:4], ["issue", "close", "12", "--comment"])

    def test_needs_both_reports(self):
        self.fake("gh", "[]")
        for reports in (["amd64=", f"aarch64={json.dumps(NO_FIXES)}"],
                        [f"amd64={json.dumps(FIXES)}"]):
            with self.subTest(reports):
                self.assertNotEqual(self.run_program("issue", IMAGE, *reports).returncode, 0)
                self.assertEqual(self.calls(), [])

    def test_gh_failing(self):
        self.fake("gh", "", 1)
        report = json.dumps(FIXES)
        done = self.run_program("issue", IMAGE, f"amd64={report}", f"aarch64={report}")
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(len(self.calls()), 1)


if __name__ == "__main__":
    unittest.main()
