"""Keep the t3 user's access to a folder tree in line with the app's rules.

Runs as root over files an agent controls, so every entry is opened relative to
its parent with O_NOFOLLOW and changed through that open file, never by path.
"""

import argparse
import errno
import json
import os
import stat
import struct
import sys
import time

T3_UID = 1000
ACCESS = "system.posix_acl_access"
DEFAULT = "system.posix_acl_default"

# Tags of the kernel's ACL format (linux/posix_acl_xattr.h).
USER_OBJ, USER, GROUP_OBJ, GROUP, MASK, OTHER = 1, 2, 4, 8, 16, 32
NO_ID = 0xFFFFFFFF
VERSION = struct.pack("<I", 2)
ENTRY = struct.Struct("<HHI")

DB_SUFFIXES = (".db", ".db-wal", ".db-shm")
KEYS = ("secrets", "storage", "database")


def read_acl(fd, name):
    try:
        raw = os.getxattr(fd, name)
    except OSError as err:
        if err.errno == errno.ENODATA:
            return None
        raise
    return [ENTRY.unpack_from(raw, i) for i in range(len(VERSION), len(raw), ENTRY.size)]


def write_acl(fd, name, acl):
    os.setxattr(fd, name, VERSION + b"".join(ENTRY.pack(*entry) for entry in acl))


def acl_from_mode(mode):
    return [
        (USER_OBJ, mode >> 6 & 7, NO_ID),
        (GROUP_OBJ, mode >> 3 & 7, NO_ID),
        (OTHER, mode & 7, NO_ID),
    ]


def with_t3(acl, perms):
    """The ACL with the t3 user's entry set to perms, and a mask to match.

    The old mask limits what other entries really grant. Folding it into them
    keeps a new mask from widening their access.
    """
    limit = next((entry_perms for tag, entry_perms, _ in acl if tag == MASK), 7)
    kept = [
        (tag, entry_perms & limit if tag in (USER, GROUP_OBJ, GROUP) else entry_perms, uid)
        for tag, entry_perms, uid in acl
        if tag != MASK and not (tag == USER and uid == T3_UID)
    ]
    kept.append((USER, perms, T3_UID))
    mask = 0
    for tag, entry_perms, _ in kept:
        if tag in (USER, GROUP_OBJ, GROUP):
            mask |= entry_perms
    return sorted([*kept, (MASK, mask, NO_ID)], key=lambda e: (e[0], e[2]))


def is_denied(acl):
    return any(tag == USER and uid == T3_UID and perms == 0 for tag, perms, uid in acl or ())


def protected_key(name, top):
    """Which option governs this name, if any."""
    if name == "secrets.yaml":
        return "secrets"
    if top and name == ".storage":
        return "storage"
    if top and name.endswith(DB_SUFFIXES):
        return "database"
    return None


class Pass:
    """One full pass over a tree. `full` holds the option keys set to full."""

    def __init__(self, full=(), dry_run=False):
        self.full = frozenset(full)
        self.dry_run = dry_run
        self.counts = dict.fromkeys(
            ("seen", "changed", "protected", "private", "kept_denied", "skipped", "errors"), 0
        )
        self.private_paths = []
        self.error_paths = []

    @staticmethod
    def note(paths, fd, name=""):
        """Keep the first few paths for the report."""
        if len(paths) < 20:
            paths.append(os.path.join(os.readlink(f"/proc/self/fd/{fd}"), name).rstrip("/"))

    def run(self, root):
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            info = os.fstat(fd)
            self.set_access(fd, info, 7)  # an error on the root itself is the caller's
            self.children(fd, info.st_dev, None, top=True)
        finally:
            os.close(fd)

    def children(self, fd, device, inherited, top=False):
        for name in os.listdir(fd):
            try:
                self.visit(fd, name, device, inherited, top)
            except FileNotFoundError:
                continue  # removed since it was listed
            except OSError as err:
                self.counts["errors"] += 1
                self.note(self.error_paths, fd, f"{name}: {err.strerror}")

    def visit(self, parent, name, device, inherited, top):
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        # Look before opening, so devices and pipes are never opened.
        before = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if not (stat.S_ISREG(before.st_mode) or stat.S_ISDIR(before.st_mode)):
            self.counts["skipped"] += 1
            return
        fd = os.open(name, flags, dir_fd=parent)
        try:
            info = os.fstat(fd)
            is_dir = stat.S_ISDIR(info.st_mode)
            if info.st_dev != device or not (is_dir or stat.S_ISREG(info.st_mode)):
                self.counts["skipped"] += 1
                return
            self.counts["seen"] += 1
            key = inherited or protected_key(name, top)
            if self.apply(fd, info, is_dir, key) and is_dir:
                self.children(fd, device, key)
        finally:
            os.close(fd)

    def apply(self, fd, info, is_dir, key):
        """Apply the rules to one entry. Returns whether to go into it."""
        if key and key not in self.full:
            self.counts["protected"] += 1
            if info.st_uid == T3_UID:  # a deny does not bind the owner
                self.counts["changed"] += 1
                if not self.dry_run:
                    os.fchown(fd, 0, 0)
            self.set_access(fd, info, 0)
            return True
        if not key:
            if is_denied(read_acl(fd, ACCESS)):  # protected before, under another name
                self.counts["kept_denied"] += 1
                return False
            if not info.st_mode & 0o077:
                self.counts["private"] += 1
                self.note(self.private_paths, fd)
                return False
        self.set_access(fd, info, 7 if is_dir or info.st_mode & 0o111 else 6)
        return True

    def set_access(self, fd, info, perms):
        current = read_acl(fd, ACCESS)
        wanted = with_t3(current or acl_from_mode(info.st_mode), perms)
        names = [ACCESS] if current != wanted else []
        if stat.S_ISDIR(info.st_mode) and read_acl(fd, DEFAULT) != wanted:
            names.append(DEFAULT)
        if names:
            self.counts["changed"] += 1
        if not self.dry_run:
            for name in names:
                write_acl(fd, name, wanted)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("root")
    parser.add_argument("--full", action="append", default=[], choices=KEYS)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    run = Pass(args.full, args.dry_run)
    start = time.monotonic()
    try:
        run.run(args.root)
    except OSError as err:
        print(f"config-access: cannot set permissions on {args.root}: {err}", file=sys.stderr)
        return 1
    seconds = round(time.monotonic() - start, 3)
    paths = {"private_paths": run.private_paths, "error_paths": run.error_paths}
    print(json.dumps({**run.counts, "seconds": seconds, **paths}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
