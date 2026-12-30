"""Keep the t3 user's access to a folder tree in line with the app's rules.

Runs as root over files an agent controls, so every entry is opened relative to
its parent with O_NOFOLLOW and changed through that open file, never by path.
"""

import argparse
import ctypes
import errno
import json
import os
import select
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

# From sys/inotify.h: what gives an entry new permissions or a new name.
IN_ATTRIB, IN_MOVED_TO, IN_CREATE, IN_Q_OVERFLOW = 0x4, 0x80, 0x100, 0x4000
EVENT = struct.Struct("iIII")
FULL_PASS_SECONDS = 60
# Without a limit, an agent could stop this program with a very deep folder.
MAX_DEPTH = 200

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
            ("seen", "changed", "protected", "private", "kept_denied", "skipped")
            + ("errors", "exposed"),
            0,
        )
        self.private_paths = []
        self.error_paths = []
        self.exposed_paths = []

    @staticmethod
    def note(paths, fd, name=""):
        """Keep the first few paths for the report, or the ends of long ones."""
        if len(paths) >= 20:
            return
        try:
            path = os.path.join(os.readlink(f"/proc/self/fd/{fd}"), name).rstrip("/")
        except OSError:  # longer than the system can say
            path = f"(a very long path)/{name}"
        paths.append(path if len(path) <= 300 else f"...{path[-300:]}")

    def run(self, root, names=None):
        """Go over the whole tree, or only over these entries directly inside it."""
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            info = os.fstat(fd)
            self.set_access(fd, info, 7)  # an error on the root itself is the caller's
            self.children(fd, info.st_dev, None, names=names)
        finally:
            os.close(fd)

    def children(self, fd, device, inherited, depth=0, names=None):
        for name in os.listdir(fd) if names is None else names:
            try:
                self.visit(fd, name, device, inherited, depth)
            except FileNotFoundError:
                continue  # removed since it was listed
            except OSError as err:
                self.counts["errors"] += 1
                if not inherited and self.is_closed(protected_key(name, depth == 0)):
                    self.counts["exposed"] += 1
                    self.note(self.exposed_paths, fd, name)
                self.note(self.error_paths, fd, f"{name}: {err.strerror}")

    def is_closed(self, key):
        """Whether the option for this key says that t3 stays out."""
        return bool(key) and key not in self.full

    def take(self, parent, name):
        """Take a protected entry from t3: a deny does not bind its owner.

        t3 can make the entry refuse to be opened, or an ACL to fit in it, so
        this uses a handle that needs no opening, and closes the mode as well.
        """
        self.counts["changed"] += 1
        if self.dry_run:
            return
        fd = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent)
        try:
            info = os.fstat(fd)
            if not stat.S_ISLNK(info.st_mode):
                mode = 0o700 if stat.S_ISDIR(info.st_mode) else 0o600
                os.chown(f"/proc/self/fd/{fd}", 0, 0)
                os.chmod(f"/proc/self/fd/{fd}", mode)
        finally:
            os.close(fd)

    def visit(self, parent, name, device, inherited, depth):
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        # Look before opening, so devices and pipes are never opened.
        before = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if not (stat.S_ISREG(before.st_mode) or stat.S_ISDIR(before.st_mode)):
            self.counts["skipped"] += 1
            return
        key = inherited or protected_key(name, depth == 0)
        if self.is_closed(key) and before.st_uid == T3_UID:
            self.take(parent, name)
        fd = os.open(name, flags, dir_fd=parent)
        try:
            info = os.fstat(fd)
            is_dir = stat.S_ISDIR(info.st_mode)
            if info.st_dev != device or not (is_dir or stat.S_ISREG(info.st_mode)):
                self.counts["skipped"] += 1
                return
            self.counts["seen"] += 1
            if self.apply(fd, info, is_dir, key) and is_dir:
                if depth < MAX_DEPTH:
                    self.children(fd, device, key, depth + 1)
                else:
                    self.counts["errors"] += 1
                    self.note(self.error_paths, fd, ": too many folders inside each other")
        finally:
            os.close(fd)

    def apply(self, fd, info, is_dir, key):
        """Apply the rules to one entry. Returns whether to go into it."""
        if self.is_closed(key):
            self.counts["protected"] += 1
            try:
                self.set_access(fd, info, 0)
            except OSError:  # no room for an ACL: only root, then
                mode = 0o700 if is_dir else 0o600
                if stat.S_IMODE(info.st_mode) != mode:  # each change wakes the watcher
                    os.fchmod(fd, mode)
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


class Changes:
    """Names of the entries directly inside a folder that changed."""

    def __init__(self, root):
        libc = ctypes.CDLL(None, use_errno=True)
        self.fd = libc.inotify_init1(os.O_CLOEXEC)
        mask = IN_ATTRIB | IN_MOVED_TO | IN_CREATE
        if self.fd < 0 or libc.inotify_add_watch(self.fd, os.fsencode(root), mask) < 0:
            raise OSError(ctypes.get_errno(), "cannot watch for changes")

    def wait(self, seconds):
        """Changed names, an empty set after `seconds`, or None if some were lost."""
        if not select.select([self.fd], [], [], seconds)[0]:
            return set()
        data, offset, names = os.read(self.fd, 65536), 0, set()
        while offset < len(data):
            _, mask, _, length = EVENT.unpack_from(data, offset)
            offset += EVENT.size
            if mask & IN_Q_OVERFLOW:
                return None
            names.add(os.fsdecode(data[offset : offset + length].rstrip(b"\0")))
            offset += length
        return names - {""}


def report(run, seconds):
    paths = {"private_paths": run.private_paths, "error_paths": run.error_paths}
    return {**run.counts, "seconds": round(seconds, 3), **paths}


def watch(root, full, state):
    """Full passes for ever, and changed entries directly inside root at once.

    After each full pass that worked, its report goes to the file `state`.
    """
    try:
        wait = Changes(root).wait
    except OSError as err:
        print(f"config-access: only looking every minute: {err}", file=sys.stderr, flush=True)
        wait = time.sleep
    last_problem = None
    while True:
        start = time.monotonic()
        problem = None
        try:
            run = Pass(full)
            run.run(root)
            with open(f"{state}.new", "w") as file:
                json.dump({"at": time.time(), **report(run, time.monotonic() - start)}, file)
            os.replace(f"{state}.new", state)
            if run.error_paths:
                problem = f"cannot set permissions on {', '.join(run.error_paths)}"
        except OSError as err:
            problem = f"cannot set permissions on {root}: {err}"
        if problem and problem != last_problem:
            print(f"config-access: {problem}", file=sys.stderr, flush=True)
        last_problem = problem
        while (left := start + FULL_PASS_SECONDS - time.monotonic()) > 0:
            names = wait(left)
            if names is None:  # some were lost, or this was only a pause
                break
            if names:
                try:
                    Pass(full).run(root, names)
                except OSError:
                    break  # the full pass reports it


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("root")
    parser.add_argument("--full", action="append", default=[], choices=KEYS)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--watch", metavar="STATE", help="keep running; report to this file")
    args = parser.parse_args(argv)
    if args.watch:
        watch(args.root, args.full, args.watch)
    run = Pass(args.full, args.dry_run)
    start = time.monotonic()
    try:
        run.run(args.root)
    except OSError as err:
        print(f"config-access: cannot set permissions on {args.root}: {err}", file=sys.stderr)
        return 1
    print(json.dumps(report(run, time.monotonic() - start)))
    if not run.exposed_paths:
        return 0
    print(
        f"config-access: agents could read {run.exposed_paths[0]}, and this app cannot"
        " change that. Move or delete it, then start the app again.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
