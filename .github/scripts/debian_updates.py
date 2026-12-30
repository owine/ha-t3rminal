#!/usr/bin/env python3
"""Debian security fixes that a published image lacks. See debian-updates.yml.

check IMAGE                               print this machine's report on it, as JSON
issue IMAGE amd64=REPORT aarch64=REPORT   open, update or close the issue about it
"""
import json
import re
import subprocess
import sys

ARCHITECTURES = ["amd64", "aarch64"]
APT = "apt-get update --error-on=any -qq && apt-get -s upgrade"
# Inst NAME [INSTALLED] (NEW SOURCE, SOURCE [ARCHITECTURE]), then at times more brackets
PENDING = re.compile(r"Inst (\S+) \[(\S+)\] \((\S+) (.+?) \[\w+\]\)")
COUNT = re.compile(r"^(\d+) upgraded, (\d+) newly installed, ", re.MULTILINE)

# This finds the issue again, so do not change it while one is open.
MARKER = "<!-- debian-security-fixes -->"
AUTHOR = "app/github-actions"  # anyone can write the marker
TITLE = "Debian security fixes are waiting"
BODY = """\
{marker}
`{image}` is missing Debian security fixes.

**To install them, publish the [release draft](https://github.com/owine/ha-t3rminal/releases).** \
That rebuilds the image with current Debian packages. If the draft says "No user-facing \
changes", first add a line about the Debian security fixes, because its text becomes the \
changelog in Home Assistant.

A daily check updates this issue, and closes it once the published image has the fixes.
"""


def check(image):
    # Without --pull, a copy that is already here would do, however old.
    done = subprocess.run(
        ["docker", "run", "--rm", "--pull", "always", "--user", "0", "--entrypoint", "bash",
         image, "-c", APT],
        stdout=subprocess.PIPE, text=True,
    )
    if done.returncode:
        sys.exit(f"{done.stdout}docker run: exit status {done.returncode}")
    lines = [line for line in done.stdout.splitlines() if line.startswith("Inst ")]
    # An answer that this program misreads must not pass for "nothing pending".
    count = COUNT.search(done.stdout)
    if not count or int(count[1]) + int(count[2]) != len(lines):
        sys.exit(f"{done.stdout}These lines do not match apt's own count, or it gave none.")
    security = []
    for line in lines:
        match = PENDING.match(line)
        if not match:
            sys.exit(f"Cannot read this line: {line}")
        name, installed, new, sources = match.groups()
        if any(source.startswith("Debian-Security:") for source in sources.split(", ")):
            security.append([name, installed, new])
    return {"security": sorted(security), "other": len(lines) - len(security)}


def describe(architecture, report):
    text = f"\n### {architecture}\n\n"
    if report["security"]:
        text += "| Package | Installed | New |\n| --- | --- | --- |\n"
        # As code, because Markdown has a meaning for the ~ in versions.
        text += "".join(f"| `{name}` | `{installed}` | `{new}` |\n"
                        for name, installed, new in report["security"])
    else:
        text += "No security fix is pending.\n"
    return f"{text}\nOther pending updates: {report['other']}\n"


def gh(*arguments, body=None):
    return subprocess.run(["gh", "issue", *arguments], input=body, stdout=subprocess.PIPE,
                          text=True, check=True).stdout


def update_issue(image, reports):
    found = json.loads(gh("list", "--state", "open", "--limit", "1000",
                          "--json", "number,body,author"))
    number = next((str(issue["number"]) for issue in found
                   if MARKER in issue["body"] and issue["author"]["login"] == AUTHOR), None)
    if any(report["security"] for report in reports.values()):
        body = BODY.format(marker=MARKER, image=image) + "".join(
            describe(architecture, reports[architecture]) for architecture in ARCHITECTURES)
        if number:
            gh("edit", number, "--body-file", "-", body=body)
            print(f"Updated issue {number}.")
        else:
            print(gh("create", "--title", TITLE, "--body-file", "-", body=body))
    elif number:
        gh("close", number, "--comment",
           f"`{image}` has no Debian security fixes pending any more.")
        print(f"Closed issue {number}.")
    else:
        print("No security fix is pending, and no issue is open.")


def main():
    match sys.argv[1:]:
        case ["check", image]:
            print(json.dumps(check(image)))
        case ["issue", image, *arguments]:
            given = dict(argument.split("=", 1) for argument in arguments)
            # Both, or nothing: one that is missing or empty ends the program here.
            update_issue(image, {name: json.loads(given[name]) for name in ARCHITECTURES})
        case _:
            sys.exit(__doc__)


if __name__ == "__main__":
    main()
