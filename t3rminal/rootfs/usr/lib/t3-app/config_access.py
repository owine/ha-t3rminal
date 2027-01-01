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

T3_UID = 61000
ACCESS = "system.posix_acl_access"
DEFAULT = "system.posix_acl_default"
# The options that ever closed an entry, and PRIVATE, with commas. t3 can rename
# a closed entry, but not write to it, so this tells what it is when its name does
# not. All must be full to open it, so a false one could only keep it closed.
RECORD = "user.t3-app.closed"
PRIVATE = "private"

# Tags of the kernel's ACL format (linux/posix_acl_xattr.h).
USER_OBJ, USER, GROUP_OBJ, GROUP, MASK, OTHER = 1, 2, 4, 8, 16, 32
NO_ID = 0xFFFFFFFF
VERSION = struct.pack("<I", 2)
ENTRY = struct.Struct("<HHI")

# From sys/inotify.h: what gives an entry new permissions or a new name.
IN_ATTRIB, IN_MOVED_TO, IN_CREATE, IN_Q_OVERFLOW = 0x4, 0x80, 0x100, 0x4000
EVENT = struct.Struct("iIII")
FULL_PASS_SECONDS = 60
# How long to leave a new or changed entry alone before t3 gets access. Programs often make
# a file first and take away the rights of others after that. A chmod between our look at
# the mode and our change would be lost, and a private file open. Full passes do not
# wait, so that files that change all the time get access too. With one pass a minute, and a
# last look right before the change, that leaves some millionths of a second.
SETTLE_SECONDS = 2
# Without a limit, an agent could stop this program with a very deep folder.
MAX_DEPTH = 200
# How many entries may delay a protected one that was just replaced.
ENTRIES_BETWEEN_LOOKS = 100

DB_SUFFIXES = (".db", ".db-wal", ".db-shm", ".db-journal")
# Only at the top: elsewhere they are mostly parts of programs, like cacert.pem.
KEY_FILE_SUFFIXES = (".pem", ".key")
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


def group_perms(acl):
    """What the entry's own group may really do."""
    perms = {tag: entry_perms for tag, entry_perms, _ in acl}
    return perms[GROUP_OBJ] & perms.get(MASK, 7)


def read_record(fd):
    try:
        return set(os.getxattr(fd, RECORD).decode(errors="replace").split(","))
    except OSError as err:
        if err.errno == errno.ENODATA:
            return set()
        raise


def remove_attributes(entry, names):
    for name in names:
        try:
            os.removexattr(entry, name)
        except OSError as err:
            if err.errno != errno.ENODATA:
                raise


def is_denied(acl):
    return any(tag == USER and uid == T3_UID and perms == 0 for tag, perms, uid in acl or ())


def protected_keys(name, top):
    """The option that governs this name, if any, as a set."""
    if name == "secrets.yaml" or (top and name.endswith(KEY_FILE_SUFFIXES)):
        return {"secrets"}
    if top and name == ".storage":
        return {"storage"}
    if top and name.endswith(DB_SUFFIXES):
        return {"database"}
    return set()


def t3_can_read(folder, name):
    """Whether t3 can read what a link leads to, or make itself able to."""
    target = os.stat(name, dir_fd=folder)
    if target.st_uid == T3_UID:
        return True
    if not (stat.S_ISREG(target.st_mode) or stat.S_ISDIR(target.st_mode)):
        return False  # /dev/null, say
    libc, groups = ctypes.CDLL(None), os.getgroups()
    try:  # look at files as t3, and stay root for all else
        os.setgroups([])
        libc.setfsgid(T3_UID)
        libc.setfsuid(T3_UID)
        return os.access(name, os.R_OK, dir_fd=folder, effective_ids=True)
    finally:
        libc.setfsuid(0)
        libc.setfsgid(0)
        os.setgroups(groups)


def open_folder(root, path):
    """Open a folder below the open folder root, following no links."""
    fd = os.dup(root)
    for part in path.split("/") if path else ():
        try:
            below = os.open(part, os.O_PATH | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=fd)
        finally:
            os.close(fd)
        fd = below
    return fd


def path_of(fd):
    """The path of an open folder, or None if it is longer than the system can say."""
    try:
        return os.readlink(f"/proc/self/fd/{fd}")
    except OSError:
        return None


said = set()


def say(text):
    """Log this once, and not without end: agents can cause some of it."""
    if text not in said and len(said) < 100:
        said.add(text)
        print(f"config-access: {text}", file=sys.stderr, flush=True)


class Pass:
    """One full pass over a tree. `full` holds the option keys set to full.

    `look` is called every so many entries, so a long pass can be interrupted.
    `shallow` leaves out what is in folders. `config` says that this is Home
    Assistant's folder, with .storage and databases directly in it. `other_apps`
    says that it holds other apps' folders. Apps can run as users of their own, so:
    - what t3 made goes to the owner of the folder it is in.
    - nothing is inherited, because that would replace the umask of the app.
    - where others have nothing, t3 gets no more than the group. The mode would look
      wider otherwise, and some programs refuse to start then.
    The folder itself is left alone.

    Entries that changed less than `settle` seconds ago get no new access. `early` then has
    the names directly inside the tree that they are, or are in, to look at again.
    """

    def __init__(
        self,
        full=(),
        dry_run=False,
        look=None,
        shallow=False,
        config=True,
        other_apps=False,
        settle=0,
    ):
        self.full = frozenset(full)
        self.dry_run = dry_run
        self.look = look
        self.shallow = shallow
        self.config = config
        self.other_apps = other_apps
        self.settle = settle
        self.early = set()
        self.branch = None  # the entry directly inside the tree that the pass is in
        self.visited = 0
        self.counts = dict.fromkeys(
            ("seen", "changed", "protected", "private", "kept_denied", "skipped")
            + ("errors", "exposed"),
            0,
        )
        self.private_paths = []
        self.closed = []  # for the page, see note_closed
        self.error_paths = []
        self.exposed_paths = []
        self.links = []

    @staticmethod
    def note(paths, fd, name=""):
        """Keep the first few paths for the report, or the ends of long ones."""
        if len(paths) >= 20:
            return
        path = os.path.join(path_of(fd) or "(a very long path)", name).rstrip("/")
        paths.append(path if len(path) <= 300 else f"...{path[-300:]}")

    def note_closed(self, fd, info):
        """Keep private YAML files and folders, because an agent may need those.

        Hidden ones and what is in hidden folders are mostly caches and keys.
        """
        path = os.path.relpath(path_of(fd) or "/.", self.top)
        folder = stat.S_ISDIR(info.st_mode)
        if not (folder or path.lower().endswith((".yaml", ".yml"))):
            return
        if any(part.startswith(".") for part in path.split("/")):
            return
        self.closed.append({"path": path, "folder": folder, "inode": info.st_ino})

    def closed_list(self):
        """Those to show: the ones nearest to the top, because there can be very many."""
        return sorted(self.closed, key=lambda e: (e["path"].count("/"), e["path"]))[:50]

    def run(self, root, names=None):
        """Go over the whole tree, or only over these entries directly inside it."""
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            info = os.fstat(fd)
            self.top = path_of(fd)
            if not self.other_apps:
                self.set_access(fd, info, 7)  # an error on the root itself is the caller's
            self.children(fd, info.st_dev, frozenset(), names=names)
            self.check_links(fd)
        finally:
            os.close(fd)

    def children(self, fd, device, inherited, depth=0, names=None):
        if names is None:
            try:
                names = os.listdir(fd)
            except OSError as err:
                if self.other_apps and err.errno != errno.ENOENT:
                    self.counts["exposed"] += 1  # there may be a secrets.yaml in it
                    self.note(self.exposed_paths, fd)
                raise
        for name in names:
            self.visited += 1
            if depth == 0:
                self.branch = name
            if self.look and self.visited % ENTRIES_BETWEEN_LOOKS == 0:
                self.look()
            try:
                self.visit(fd, name, device, inherited, depth)
            except FileNotFoundError:
                continue  # removed since it was listed
            except OSError as err:
                self.counts["errors"] += 1
                keys = protected_keys(name, self.config and depth == 0)
                # AppArmor refuses paths of over 8 KiB. Only moving folders into each other
                # makes one, and what was closed before stays closed. So it is no reason to
                # stop the app, or an agent could.
                too_long = err.errno == errno.ENAMETOOLONG
                if keys - self.full and not inherited - self.full and not too_long:
                    self.counts["exposed"] += 1
                    self.note(self.exposed_paths, fd, name)
                self.note(self.error_paths, fd, f"{name}: {err.strerror}")

    def take(self, parent, name):
        """Take a protected entry from t3: a deny does not bind its owner.

        t3 can make the entry refuse to be opened, so this uses a handle that
        needs no opening, and closes the mode as well. The ACLs that t3 made go:
        they could be too large to add to, or look like a deny from this program.
        """
        self.counts["changed"] += 1
        if self.dry_run:
            return
        fd = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent)
        try:
            info = os.fstat(fd)
            if not stat.S_ISLNK(info.st_mode):
                entry = f"/proc/self/fd/{fd}"
                uid, gid = 0, 0
                if self.other_apps and (folder := os.fstat(parent)).st_uid != T3_UID:
                    uid, gid = folder.st_uid, folder.st_gid  # so that the app can read it
                os.chown(entry, uid, gid)
                remove_attributes(entry, (ACCESS, DEFAULT, RECORD))
                os.chmod(entry, 0o700 if stat.S_ISDIR(info.st_mode) else 0o600)
        finally:
            os.close(fd)

    def remove(self, parent, name):
        """Remove a link or pipe of t3's, which could remove anything here itself."""
        self.counts["changed"] += 1
        if self.dry_run:
            return
        try:
            what = f"the link {name} -> {os.readlink(name, dir_fd=parent)}"
        except OSError:
            what = name
        os.unlink(name, dir_fd=parent)
        where = path_of(parent) or "a very long path"
        say(f"removed {what} from {where}, because agents could have read what is written there")

    def refuse(self, parent, name, info, top):
        """Handle a link or pipe with a protected name: what is written goes elsewhere."""
        link = stat.S_ISLNK(info.st_mode)
        folder = path_of(parent)
        # At the top not even a good one: t3 can change where it leads at any time,
        # and Home Assistant writes there often.
        if info.st_uid == T3_UID and (top or not link or not folder):
            self.remove(parent, name)
        elif link:
            if folder:
                self.links.append(os.path.join(folder, name))
            else:
                self.problem(f"(a very long path)/{name}", "cannot check where this link leads")

    def check_links(self, root):
        """Handle the links that lead to something t3 can read, now that all is closed."""
        top = path_of(root)
        for count, path in enumerate(self.links):
            if self.look and count % ENTRIES_BETWEEN_LOOKS == 0:
                self.look()
            folder, name = os.path.split(path)
            try:
                parent = open_folder(root, os.path.relpath(folder, top) if folder != top else "")
            except OSError:
                continue  # moved since
            try:
                t3s = os.stat(name, dir_fd=parent, follow_symlinks=False).st_uid == T3_UID
                try:
                    if not t3_can_read(parent, name):
                        continue
                except OSError:  # it leads nowhere yet
                    if not t3s:
                        continue
                if t3s:
                    self.remove(parent, name)
                else:
                    self.problem(path, "agents can read what this link leads to")
            except OSError:
                continue  # removed since
            finally:
                os.close(parent)

    def problem(self, path, text):
        self.counts["errors"] += 1
        if len(self.error_paths) < 20:
            self.error_paths.append(f"{path[-300:]}: {text}")

    def visit(self, parent, name, device, inherited, depth):
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        # Look before opening, so devices and pipes are never opened.
        before = os.stat(name, dir_fd=parent, follow_symlinks=False)
        keys = inherited | protected_keys(name, self.config and depth == 0)
        key_file = depth == 0 and name.endswith(KEY_FILE_SUFFIXES)
        if key_file:
            keys -= self.full  # full makes it like any other file, so private stays private
        if not (stat.S_ISREG(before.st_mode) or stat.S_ISDIR(before.st_mode)):
            self.counts["skipped"] += 1
            if keys - self.full:
                self.refuse(parent, name, before, depth == 0)
            return
        if keys - self.full and before.st_uid == T3_UID:
            self.take(parent, name)
        fd = os.open(name, flags, dir_fd=parent)
        try:
            info = os.fstat(fd)
            is_dir = stat.S_ISDIR(info.st_mode)
            if info.st_dev != device or not (is_dir or stat.S_ISREG(info.st_mode)):
                self.counts["skipped"] += 1
                if keys - self.full and not inherited - self.full:
                    path = os.path.join(path_of(parent) or "(a very long path)", name)
                    self.problem(path, "this is on another disk, which this app leaves alone")
                return
            self.counts["seen"] += 1
            if self.other_apps and info.st_uid == T3_UID and info.st_mode & 0o077:
                owner = os.fstat(parent)
                self.counts["changed"] += 1
                os.fchown(fd, owner.st_uid, owner.st_gid)
                info = os.fstat(fd)
            if key_file and keys and not info.st_mode & 0o077:
                keys |= {PRIVATE}
            if is_dir:  # only .storage is a folder, so these say nothing about others
                keys -= {"secrets", "database"} & self.full
            if self.apply(fd, info, is_dir, keys) and is_dir and not self.shallow:
                if depth < MAX_DEPTH:
                    self.children(fd, device, keys, depth + 1)
                else:
                    self.counts["errors"] += 1
                    self.note(self.error_paths, fd, ": too many folders inside each other")
        finally:
            os.close(fd)

    def apply(self, fd, info, is_dir, keys):
        """Apply the rules to one entry. Returns whether to go into it."""
        if closed := keys - self.full:
            self.counts["protected"] += 1
            self.close(fd, info, closed)
            return True
        if self.stays_closed(fd, info, keys):
            # Its owner gets in whatever the rules say, so they must go in too.
            return info.st_uid == T3_UID
        perms = 7 if is_dir or info.st_mode & 0o111 else 6
        if self.other_apps and not info.st_mode & 0o007:
            perms &= group_perms(read_acl(fd, ACCESS) or acl_from_mode(info.st_mode))
            if not perms:
                return False  # to give nothing would mark it as closed by an option
        try:
            self.set_access(fd, info, perms)
        except OSError as err:
            if not is_dir:
                raise
            self.counts["errors"] += 1
            self.note(self.error_paths, fd, f": {err.strerror}")
        return True

    def close(self, fd, info, closed):
        """Keep t3 out, and then, when it can no longer change it, record why."""
        valid = {*KEYS} if info.st_mode & 0o077 else {*KEYS, PRIVATE}
        try:
            self.set_access(fd, info, 0)
            self.record(fd, closed | read_record(fd) & valid)
        except OSError as err:
            if err.errno != errno.ENOSPC or self.dry_run:
                raise
            # t3 can fill an entry that it may write to.
            reasons = closed | read_record(fd) & valid
            remove_attributes(fd, [n for n in os.listxattr(fd) if n.startswith("user.")])
            self.set_access(fd, info, 0)
            self.record(fd, reasons)

    def record(self, fd, reasons):
        if read_record(fd) != reasons:
            self.counts["changed"] += 1
            if not self.dry_run:
                os.setxattr(fd, RECORD, ",".join(sorted(reasons)).encode())

    def stays_closed(self, fd, info, keys):
        """Whether t3 stays out of an entry although its name does not say so."""
        record = read_record(fd)
        if is_denied(read_acl(fd, ACCESS)):
            closed_by = record & set(KEYS)
            # Without a record, only new files in .storage: they inherit the deny.
            if closed_by - self.full or not (closed_by or "storage" in keys):
                self.counts["kept_denied"] += 1
                return True
        if info.st_mode & 0o077 or (keys and PRIVATE not in record):
            return False
        if info.st_uid != T3_UID:
            self.counts["private"] += 1
            self.note(self.private_paths, fd)
            self.note_closed(fd, info)
            self.record(fd, record | {PRIVATE})
        return True

    def set_access(self, fd, info, perms):
        current = read_acl(fd, ACCESS)
        wanted = with_t3(current or acl_from_mode(info.st_mode), perms)
        names = [ACCESS] if current != wanted else []
        inherit = stat.S_ISDIR(info.st_mode) and not self.other_apps
        if inherit and read_acl(fd, DEFAULT) != wanted:
            names.append(DEFAULT)
        age = time.time() - info.st_ctime
        if names and perms and self.branch is not None and 0 <= age < self.settle:
            self.early.add(self.branch)
            return
        # Its owner changed the mode since we looked. The next pass goes by the new one.
        if names and perms and os.fstat(fd).st_mode != info.st_mode:
            return
        if names:
            self.counts["changed"] += 1
        if not self.dry_run:
            for name in names:
                write_acl(fd, name, wanted)


class Changes:
    """Names of the entries directly inside a folder that changed."""

    def __init__(self, root):
        self.names = set()
        self.urgent = set()  # the protected ones among them, until someone looks
        self.lost = False  # some changes, so everything needs a look
        libc = ctypes.CDLL(None, use_errno=True)
        self.fd = libc.inotify_init1(os.O_CLOEXEC)
        mask = IN_ATTRIB | IN_MOVED_TO | IN_CREATE
        if self.fd < 0 or libc.inotify_add_watch(self.fd, os.fsencode(root), mask) < 0:
            raise OSError(ctypes.get_errno(), "cannot watch for changes")

    def wait(self, seconds):
        """Add the names that changed, waiting up to `seconds` for the first."""
        if not select.select([self.fd], [], [], seconds)[0]:
            return
        data, offset = os.read(self.fd, 65536), 0
        while offset < len(data):
            _, mask, _, length = EVENT.unpack_from(data, offset)
            offset += EVENT.size
            if mask & IN_Q_OVERFLOW:
                self.lost = True
            if name := os.fsdecode(data[offset : offset + length].rstrip(b"\0")):
                self.names.add(name)
                if protected_keys(name, True):
                    self.urgent.add(name)
            offset += length


def report(run, seconds):
    paths = {"private_paths": run.private_paths, "error_paths": run.error_paths}
    return {**run.counts, "seconds": round(seconds, 3), **paths}


def watch(root, full, state):
    """Full passes for ever, and changed entries directly inside root at once.

    After each full pass that worked, its report goes to the file `state`.
    """
    try:
        changes = Changes(root)
    except OSError as err:
        print(f"config-access: only looking every minute: {err}", file=sys.stderr, flush=True)
        changes = None

    def look(seconds=0):
        """Close changed protected entries, also in the middle of a long pass.

        Only these themselves, which keeps t3 out of what is in them. With more
        to do here, an agent could keep a pass from ever ending.
        """
        changes.wait(seconds)
        names, changes.urgent = changes.urgent, set()
        if names:
            try:
                # Entries that are too new get a second look: their names are in changes.names.
                Pass(full, shallow=True, settle=SETTLE_SECONDS).run(root, names)
            except OSError:
                changes.lost = True  # the next full pass reports it

    last_problem = None
    while True:
        start = time.monotonic()
        problem = None
        early, again = set(), 0  # what to look at again, and when
        try:
            run = Pass(full, look=changes and look)
            run.run(root)
            with open(f"{state}.new", "w") as file:
                closed = {"closed": run.closed_list(), "closed_count": len(run.closed)}
                result = report(run, time.monotonic() - start)
                json.dump({"at": time.time(), **result, **closed}, file)
            os.replace(f"{state}.new", state)
            if run.error_paths:
                problem = f"cannot protect {', '.join(run.error_paths)}"
        except OSError as err:
            problem = f"cannot set permissions on {root}: {err}"
        if problem and problem != last_problem:
            print(f"config-access: {problem}", file=sys.stderr, flush=True)
        last_problem = problem
        while (left := start + FULL_PASS_SECONDS - time.monotonic()) > 0:
            if not changes:
                time.sleep(left)
                break
            if early:
                left = min(left, max(0, again - time.monotonic()))
            look(0 if changes.names else left)
            if early and time.monotonic() >= again:
                changes.names |= early
                early = set()
            if changes.lost:
                changes.lost = False
                break
            names, changes.names = changes.names, set()
            if names:
                try:
                    run = Pass(full, look=look, settle=SETTLE_SECONDS)
                    run.run(root, names)
                except OSError:
                    break  # the full pass reports it
                if run.early:
                    again = again if early else time.monotonic() + SETTLE_SECONDS
                    early |= run.early


def set_top(root, perms):
    """Set t3's access to this folder itself, which decides on all that is in it.

    Not in its default ACL, or new folders would inherit it.
    """
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        current = read_acl(fd, ACCESS)
        wanted = with_t3(current or acl_from_mode(os.fstat(fd).st_mode), perms)
        if current != wanted:
            write_acl(fd, ACCESS, wanted)
    finally:
        os.close(fd)


def watch_other_apps(root, full):
    """Full passes for ever over other apps' folders, which are open only after a good one."""
    last_problem = None
    while True:
        start = time.monotonic()
        problem = None
        run = Pass(full, config=False, other_apps=True)
        try:
            run.run(root)
            if run.exposed_paths:
                problem = f"agents could read {run.exposed_paths[0]}"
        except OSError as err:
            problem = f"cannot set permissions: {err}"
        try:
            # Not to write: an agent could put a link in the place of an app's
            # folder, and Home Assistant would give the app what it leads to.
            set_top(root, 0 if problem else 5)
        except OSError as err:
            problem = f"{problem or 'cannot open it'}, and its own access stays as it was: {err}"
        if problem != last_problem:
            text = f"{root} is closed to agents: {problem}" if problem else f"{root} is open again"
            print(f"config-access: {text}", file=sys.stderr, flush=True)
        last_problem = problem
        for text in run.error_paths:
            say(text)
        time.sleep(max(0, start + FULL_PASS_SECONDS - time.monotonic()))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("root")
    parser.add_argument("--full", action="append", default=[], choices=KEYS)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--not-config", action="store_true", help="only protect secrets.yaml")
    parser.add_argument("--watch", metavar="STATE", help="keep running; report to this file")
    parser.add_argument("--close", action="store_true", help="only keep t3 out of root itself")
    parser.add_argument("--other-apps", action="store_true", help="keep running, for /app_configs")
    args = parser.parse_args(argv)
    if args.close:
        try:
            set_top(args.root, 0)
        except OSError as err:
            print(f"config-access: cannot close {args.root}: {err}", file=sys.stderr)
            return 1
        return 0
    if args.other_apps:
        watch_other_apps(args.root, args.full)
    if args.watch:
        watch(args.root, args.full, args.watch)
    run = Pass(args.full, args.dry_run, config=not args.not_config)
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
