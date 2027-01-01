# Other apps' config folders: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Agents can work in the config folders of all other apps when the user turns that on, and see nothing of them otherwise.

**Architecture:** Home Assistant always mounts the folder at `/app_configs`. The first pass closes its top to the `t3` user before T3 starts. If `app_configs_access` is `full`, a new service goes over everything in it every 60 seconds with the existing rules, and opens the top only after a good pass.

**Tech Stack:** Python (standard library), POSIX ACLs, s6-overlay, Docker for the tests.

**Design:** [More access](../specs/2026-12-30-more-access-design.md), part 1. Issue: #16.

## Rules for whoever does this

- **Ask the user before each push, pull request, merge and release, and before anything on their Home Assistant.** Steps that need this are marked **ASK**.
- Everything here is public. Keep the user's email, names of files and apps from their system, and network details out of it.
- Commits are signed through 1Password. Never commit unsigned.
- Give the app no more rights to make a test pass.

**Tested before this was written**, on arm64 in Docker Desktop, with exactly the code below: 72 container checks, all unit tests and the linters pass, and the 17 new unit tests fail without the program's change. A review of the first version found that it could harm other apps; the decisions below include what came out of that. **Not tested yet:** amd64, `apparmor.txt` (GitHub's machines do both in Task 4), and a real Home Assistant (Task 6).

---

## Decisions

- **Agents may look into `/app_configs`, but not write there.** They could otherwise put a link in the place of an app's folder, and Home Assistant would mount what it leads to into that app. In the apps' folders they can write.
- **Where others have no access, agents get what the group has, and no more.** An ACL makes a folder of mode 750 look like 770, and PostgreSQL refuses to start with that.
- **No default ACLs in these folders.** They replace the umask, so a file that an app wants to be private would come out open. New files get their ACL from the next pass.
- **What agents make or replace goes to the owner of the folder it is in.** Otherwise an app with a user of its own could not write to its own file after an agent edited it. Files that an agent made private stay the agent's, but not a `secrets.yaml`.
- **Only an unprotected `secrets.yaml`, or a folder that cannot be listed, closes the top again.** Other errors are logged. One file that refuses an ACL must not switch the feature off.
- **No watch for changes at the top**, unlike `/config`: only app folders are there, and Home Assistant replaces none of them. New files are handled within 60 seconds.
- **The service closes the top before it starts its rules,** because it may be open if the service ended by itself.
- **T3 gets no project for it.** The user adds `/app_configs`, or a folder in it, in T3.

## Files

| File | Change |
|---|---|
| `t3rminal/rootfs/usr/lib/t3-app/config_access.py` | `--close`, `--other-apps`, and a careful mode of `Pass` |
| `t3rminal/rootfs/usr/lib/t3-app/first-pass` | Closes `/app_configs` before T3 starts |
| `t3rminal/rootfs/usr/lib/t3-app/init` | Reads the option |
| `t3rminal/rootfs/etc/s6-overlay/s6-rc.d/app-configs-access/` | The new service |
| `t3rminal/config.yaml`, `t3rminal/translations/en.yaml` | Folder and option |
| `t3rminal/Dockerfile` | Git works in those folders |
| `tests/` | Class `OtherApps`; a check in `default`; scenarios `other_apps` and `no_app_rules` |
| `README.md`, the first design | What agents can reach, and the clean-up |

---

### Task 0: The design

- [x] **ASK**, then merge the branch `docs/more-access-design`, which holds the design and this plan.

### Task 1: The rules

Branch `feat/app-configs` from `main`.

**Files:**
- Modify: `t3rminal/rootfs/usr/lib/t3-app/config_access.py`
- Test: `tests/test_config_access.py`

- [x] **Step 1: Write the failing tests**

```diff
diff --git a/tests/test_config_access.py b/tests/test_config_access.py
index 6e69abf..7802cbc 100644
--- a/tests/test_config_access.py
+++ b/tests/test_config_access.py
@@ -635,4 +635,214 @@ class Rules(Tree):
 
 
+class OtherApps(Tree):
+    """The folder with other apps' config folders."""
+
+    def setUp(self):
+        super().setUp()
+        for path in list(self.root.iterdir()):
+            shutil.rmtree(path) if path.is_dir() else path.unlink()
+        self.write("esphome/lamp.yaml", "a: 1\n")
+        self.write("esphome/secrets.yaml", "pw: x\n")
+        self.write("esphome/id", "key\n", 0o600)
+        self.write("esphome/x.db", "db\n")
+        config_access.set_top(self.root, 0)
+
+    def run_once(self, *full):
+        """One round of the program that keeps running."""
+
+        class Stop(BaseException):
+            pass
+
+        with (
+            mock.patch.object(config_access.time, "sleep", side_effect=Stop),
+            self.assertRaises(Stop),
+        ):
+            config_access.watch_other_apps(self.root, full)
+
+    def test_closed_shows_no_names(self):
+        self.assert_t3_cannot(f"ls {self.root}")
+        self.assert_t3_cannot("cat esphome/lamp.yaml")
+
+    def test_closed_leaves_no_mark_on_new_folders(self):
+        self.write("zigbee2mqtt/configuration.yaml", "a: 1\n")
+        self.assertEqual(os.listxattr(self.root / "zigbee2mqtt"), [])
+        self.run_once()
+        self.assert_t3_can("echo b >> zigbee2mqtt/configuration.yaml")
+
+    def test_open_follows_the_rules(self):
+        self.run_once()
+        self.assert_t3_can("ls && echo b >> esphome/lamp.yaml && touch esphome/new.yaml")
+        self.assert_t3_can("cat esphome/x.db")
+        self.assert_t3_cannot("cat esphome/secrets.yaml")
+        self.assert_t3_cannot("cat esphome/id")
+        self.run_once("secrets")
+        self.assert_t3_can("cat esphome/secrets.yaml")
+
+    def test_agents_cannot_replace_an_apps_folder(self):
+        """Home Assistant would mount what a link in its place leads to."""
+        self.run_once()
+        self.assert_t3_cannot("mv esphome moved")
+        self.assert_t3_cannot("mkdir new")
+
+    def test_nothing_is_open_before_the_first_pass_ends(self):
+        seen = []
+        visit = config_access.Pass.visit
+
+        def spy(run, parent, name, *rest):
+            visit(run, parent, name, *rest)
+            seen.append(self.t3(f"ls {self.root}")[0])
+
+        with mock.patch.object(config_access.Pass, "visit", spy):
+            self.run_once()
+        self.assertEqual(set(seen), {False})
+        self.assert_t3_can("ls")
+
+    def test_a_failed_pass_closes_it_until_one_succeeds(self):
+        self.run_once()
+        self.assert_t3_can("ls")
+        visit = config_access.Pass.visit
+
+        def fail(run, parent, name, *rest):
+            if name == "secrets.yaml":
+                raise OSError(5, "broken")
+            visit(run, parent, name, *rest)
+
+        with (
+            mock.patch.object(config_access.Pass, "visit", fail),
+            mock.patch("sys.stderr") as log,
+        ):
+            self.run_once()
+        said = "".join(call.args[0] for call in log.write.call_args_list)
+        self.assertRegex(said, r"is closed to agents: .*/esphome/secrets\.yaml")
+        self.assert_t3_cannot(f"ls {self.root}")
+        self.run_once()
+        self.assert_t3_can("ls")
+
+    def test_a_folder_it_cannot_look_into_closes_it(self):
+        listdir = os.listdir
+
+        def fail(fd):
+            if os.readlink(f"/proc/self/fd/{fd}").endswith("/esphome"):
+                raise OSError(5, "broken")
+            return listdir(fd)
+
+        with mock.patch.object(config_access.os, "listdir", fail):
+            self.run_once()
+        self.assert_t3_cannot(f"ls {self.root}")
+
+    def test_other_problems_are_logged_and_leave_it_open(self):
+        (self.root / "esphome/real.yaml").write_text("pw\n")
+        (self.root / "esphome/secrets.yaml").unlink()
+        (self.root / "esphome/secrets.yaml").symlink_to("real.yaml")
+        with mock.patch("sys.stderr") as log:
+            self.run_once()
+        said = "".join(call.args[0] for call in log.write.call_args_list)
+        self.assertIn("agents can read what this link leads to", said)
+        self.assert_t3_can("ls")
+
+    def test_it_keeps_trying_when_it_can_change_nothing(self):
+        with mock.patch.object(config_access.os, "open", side_effect=OSError(5, "broken")):
+            self.run_once()
+        self.assert_t3_cannot(f"ls {self.root}")
+        self.run_once()
+        self.assert_t3_can("ls")
+
+    def test_folders_closed_to_others_do_not_look_more_open(self):
+        """PostgreSQL, for one, does not start if they do."""
+        self.write("postgres/file", "x\n", 0o640)
+        folder = self.root / "postgres"
+        folder.chmod(0o750)
+        for _ in range(2):
+            self.run_once()
+            self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o750)
+            self.assertEqual(stat.S_IMODE((folder / "file").stat().st_mode), 0o640)
+        self.assert_t3_can("ls postgres && cat postgres/file")
+        self.assert_t3_cannot("touch postgres/new")
+
+    def as_app(self, script):
+        """Run a shell script as an app that has a user of its own."""
+        user = {"user": 1234, "group": 1234, "extra_groups": []}
+        return subprocess.run(["sh", "-c", script], cwd=self.root, **user).returncode == 0
+
+    def app_folder(self, mode):
+        folder = self.root / "app"
+        folder.mkdir()
+        os.chown(folder, 1234, 1234)
+        folder.chmod(mode)
+        return folder
+
+    def test_apps_keep_their_access_to_what_agents_make_or_replace(self):
+        self.app_folder(0o770)
+        self.assertTrue(self.as_app("echo a > app/file && echo a > app/secrets.yaml"))
+        self.run_once()
+        self.assert_t3_can("sed -i s/a/b/ app/file && mkdir app/new && echo c > app/new/file")
+        self.assert_t3_can("rm -f app/secrets.yaml && echo b > app/secrets.yaml")
+        self.run_once()
+        self.assertTrue(self.as_app("echo b >> app/file && echo b >> app/new/file"))
+        self.assertTrue(self.as_app("touch app/new/more && cat app/secrets.yaml"))
+        self.assert_t3_can("echo c >> app/file && echo c >> app/new/file")
+        self.assert_t3_cannot("cat app/secrets.yaml")
+
+    def test_private_files_of_agents_stay_theirs(self):
+        self.run_once()
+        self.assert_t3_can("umask 077 && echo a > esphome/mine")
+        self.run_once()
+        self.assert_t3_can("echo b >> esphome/mine")
+
+    def test_agents_lose_a_secrets_file_in_their_own_folder(self):
+        self.run_once()
+        self.assert_t3_can("umask 077 && mkdir esphome/p && echo a > esphome/p/secrets.yaml")
+        self.run_once()
+        self.assertEqual((self.root / "esphome/p/secrets.yaml").stat().st_uid, 0)
+        self.assert_t3_cannot("cat esphome/p/secrets.yaml")
+
+    def test_nothing_of_an_agent_runs_as_the_apps_user(self):
+        self.app_folder(0o777)
+        self.run_once()
+        self.assert_t3_can("cp /bin/sh app/sh && chmod 6755 app/sh")
+        self.run_once()
+        self.assertEqual((self.root / "app/sh").stat().st_uid, 1234)
+        self.assertEqual((self.root / "app/sh").stat().st_mode & 0o6000, 0)
+
+    def test_what_apps_make_gets_the_mode_they_ask_for(self):
+        """A default ACL would take the place of their umask, and of one they set."""
+        folder = self.app_folder(0o755)
+        self.run_once()
+        self.assertTrue(self.as_app("umask 077 && echo a > app/private && mkdir app/folder"))
+        self.assertEqual(stat.S_IMODE((folder / "private").stat().st_mode), 0o600)
+        self.assertEqual(stat.S_IMODE((folder / "folder").stat().st_mode), 0o700)
+        self.assert_t3_cannot("cat app/private")
+        own = config_access.with_t3(config_access.acl_from_mode(0o755), 7)
+        fd = os.open(folder, os.O_RDONLY)
+        self.addCleanup(os.close, fd)
+        config_access.write_acl(fd, config_access.DEFAULT, own)
+        self.run_once()
+        self.assertEqual(config_access.read_acl(fd, config_access.DEFAULT), own)
+
+    def test_agents_get_what_the_group_has_not_what_the_mask_allows(self):
+        path = self.write("app/file", "x\n", 0o600)
+        fd = os.open(path, os.O_RDONLY)
+        self.addCleanup(os.close, fd)
+        acl = [
+            (config_access.USER_OBJ, 6, config_access.NO_ID),
+            (config_access.USER, 6, 1234),
+            (config_access.GROUP_OBJ, 0, config_access.NO_ID),
+            (config_access.MASK, 6, config_access.NO_ID),
+            (config_access.OTHER, 0, config_access.NO_ID),
+        ]
+        config_access.write_acl(fd, config_access.ACCESS, acl)
+        self.run_once()
+        self.assert_t3_cannot("cat app/file")
+        self.assertEqual(config_access.read_acl(fd, config_access.ACCESS), acl)
+
+    def test_the_command_closes_it_and_says_if_it_could_not(self):
+        self.run_once()
+        program = [sys.executable, config_access.__file__, "--close"]
+        self.assertEqual(subprocess.run([*program, self.root]).returncode, 0)
+        self.assert_t3_cannot(f"ls {self.root}")
+        done = subprocess.run([*program, self.root / "none"], capture_output=True)
+        self.assertEqual(done.returncode, 1)
+
+
 class Watch(Tree):
     """The program that keeps running."""
```

- [x] **Step 2: See them fail.** Run: `tests/run.sh`
Expected: `FAIL rules`, with 17 errors in `OtherApps`: `module 'config_access' has no attribute 'set_top'`.

- [x] **Step 3: Change the program**

```diff
diff --git a/t3rminal/rootfs/usr/lib/t3-app/config_access.py b/t3rminal/rootfs/usr/lib/t3-app/config_access.py
index db3d9a5..ce94f77 100644
--- a/t3rminal/rootfs/usr/lib/t3-app/config_access.py
+++ b/t3rminal/rootfs/usr/lib/t3-app/config_access.py
@@ -88,4 +88,10 @@ def with_t3(acl, perms):
 
 
+def group_perms(acl):
+    """What the entry's own group may really do."""
+    perms = {tag: entry_perms for tag, entry_perms, _ in acl}
+    return perms[GROUP_OBJ] & perms.get(MASK, 7)
+
+
 def read_record(fd):
     try:
@@ -175,8 +181,16 @@ class Pass:
     `look` is called every so many entries, so a long pass can be interrupted.
     `shallow` leaves out what is in folders. `config` says that this is Home
-    Assistant's folder, with .storage and databases directly in it.
+    Assistant's folder, with .storage and databases directly in it. `other_apps`
+    says that it holds other apps' folders. Apps can run as users of their own, so:
+    - what t3 made goes to the owner of the folder it is in.
+    - nothing is inherited, because that would replace the umask of the app.
+    - where others have nothing, t3 gets no more than the group. The mode would look
+      wider otherwise, and some programs refuse to start then.
+    The folder itself is left alone.
     """
 
-    def __init__(self, full=(), dry_run=False, look=None, shallow=False, config=True):
+    def __init__(
+        self, full=(), dry_run=False, look=None, shallow=False, config=True, other_apps=False
+    ):
         self.full = frozenset(full)
         self.dry_run = dry_run
@@ -184,4 +198,5 @@ class Pass:
         self.shallow = shallow
         self.config = config
+        self.other_apps = other_apps
         self.visited = 0
         self.counts = dict.fromkeys(
@@ -208,5 +223,6 @@ class Pass:
         try:
             info = os.fstat(fd)
-            self.set_access(fd, info, 7)  # an error on the root itself is the caller's
+            if not self.other_apps:
+                self.set_access(fd, info, 7)  # an error on the root itself is the caller's
             self.children(fd, info.st_dev, frozenset(), names=names)
             self.check_links(fd)
@@ -215,5 +231,13 @@ class Pass:
 
     def children(self, fd, device, inherited, depth=0, names=None):
-        for name in os.listdir(fd) if names is None else names:
+        if names is None:
+            try:
+                names = os.listdir(fd)
+            except OSError as err:
+                if self.other_apps and err.errno != errno.ENOENT:
+                    self.counts["exposed"] += 1  # there may be a secrets.yaml in it
+                    self.note(self.exposed_paths, fd)
+                raise
+        for name in names:
             self.visited += 1
             if self.look and self.visited % ENTRIES_BETWEEN_LOOKS == 0:
@@ -250,5 +274,8 @@ class Pass:
             if not stat.S_ISLNK(info.st_mode):
                 entry = f"/proc/self/fd/{fd}"
-                os.chown(entry, 0, 0)
+                uid, gid = 0, 0
+                if self.other_apps and (folder := os.fstat(parent)).st_uid != T3_UID:
+                    uid, gid = folder.st_uid, folder.st_gid  # so that the app can read it
+                os.chown(entry, uid, gid)
                 remove_attributes(entry, (ACCESS, DEFAULT, RECORD))
                 os.chmod(entry, 0o700 if stat.S_ISDIR(info.st_mode) else 0o600)
@@ -342,4 +369,9 @@ class Pass:
                 return
             self.counts["seen"] += 1
+            if self.other_apps and info.st_uid == T3_UID and info.st_mode & 0o077:
+                owner = os.fstat(parent)
+                self.counts["changed"] += 1
+                os.fchown(fd, owner.st_uid, owner.st_gid)
+                info = os.fstat(fd)
             if key_file and keys and not info.st_mode & 0o077:
                 keys |= {PRIVATE}
@@ -364,6 +396,11 @@ class Pass:
             # Its owner gets in whatever the rules say, so they must go in too.
             return info.st_uid == T3_UID
+        perms = 7 if is_dir or info.st_mode & 0o111 else 6
+        if self.other_apps and not info.st_mode & 0o007:
+            perms &= group_perms(read_acl(fd, ACCESS) or acl_from_mode(info.st_mode))
+            if not perms:
+                return False  # to give nothing would mark it as closed by an option
         try:
-            self.set_access(fd, info, 7 if is_dir or info.st_mode & 0o111 else 6)
+            self.set_access(fd, info, perms)
         except OSError as err:
             if not is_dir:
@@ -415,5 +452,6 @@ class Pass:
         wanted = with_t3(current or acl_from_mode(info.st_mode), perms)
         names = [ACCESS] if current != wanted else []
-        if stat.S_ISDIR(info.st_mode) and read_acl(fd, DEFAULT) != wanted:
+        inherit = stat.S_ISDIR(info.st_mode) and not self.other_apps
+        if inherit and read_acl(fd, DEFAULT) != wanted:
             names.append(DEFAULT)
         if names:
@@ -517,4 +555,47 @@ def watch(root, full, state):
 
 
+def set_top(root, perms):
+    """Set t3's access to this folder itself, which decides on all that is in it.
+
+    Not in its default ACL, or new folders would inherit it.
+    """
+    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
+    try:
+        current = read_acl(fd, ACCESS)
+        wanted = with_t3(current or acl_from_mode(os.fstat(fd).st_mode), perms)
+        if current != wanted:
+            write_acl(fd, ACCESS, wanted)
+    finally:
+        os.close(fd)
+
+
+def watch_other_apps(root, full):
+    """Full passes for ever over other apps' folders, which are open only after a good one."""
+    last_problem = None
+    while True:
+        start = time.monotonic()
+        problem = None
+        run = Pass(full, config=False, other_apps=True)
+        try:
+            run.run(root)
+            if run.exposed_paths:
+                problem = f"agents could read {run.exposed_paths[0]}"
+        except OSError as err:
+            problem = f"cannot set permissions: {err}"
+        try:
+            # Not to write: an agent could put a link in the place of an app's
+            # folder, and Home Assistant would give the app what it leads to.
+            set_top(root, 0 if problem else 5)
+        except OSError as err:
+            problem = f"{problem or 'cannot open it'}, and its own access stays as it was: {err}"
+        if problem != last_problem:
+            text = f"{root} is closed to agents: {problem}" if problem else f"{root} is open again"
+            print(f"config-access: {text}", file=sys.stderr, flush=True)
+        last_problem = problem
+        for text in run.error_paths:
+            say(text)
+        time.sleep(max(0, start + FULL_PASS_SECONDS - time.monotonic()))
+
+
 def main(argv=None):
     parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
@@ -524,5 +605,16 @@ def main(argv=None):
     parser.add_argument("--not-config", action="store_true", help="only protect secrets.yaml")
     parser.add_argument("--watch", metavar="STATE", help="keep running; report to this file")
+    parser.add_argument("--close", action="store_true", help="only keep t3 out of root itself")
+    parser.add_argument("--other-apps", action="store_true", help="keep running, for /app_configs")
     args = parser.parse_args(argv)
+    if args.close:
+        try:
+            set_top(args.root, 0)
+        except OSError as err:
+            print(f"config-access: cannot close {args.root}: {err}", file=sys.stderr)
+            return 1
+        return 0
+    if args.other_apps:
+        watch_other_apps(args.root, args.full)
     if args.watch:
         watch(args.root, args.full, args.watch)
```

- [x] **Step 4: See them pass.** Run: `tests/run.sh`
Expected: `PASS rules`, `Ran 77 tests`, and `PASS` for the other suites.

- [x] **Step 5: Commit**

```bash
git add t3rminal/rootfs/usr/lib/t3-app/config_access.py tests/test_config_access.py
git commit -m "feat: add rules for other apps' folders"
```

### Task 2: The option

**Files:**
- Create: `t3rminal/rootfs/etc/s6-overlay/s6-rc.d/app-configs-access/{run,type}`, `t3rminal/rootfs/etc/s6-overlay/s6-rc.d/app-configs-access/dependencies.d/first-pass` (empty), `t3rminal/rootfs/etc/s6-overlay/user-bundles.d/user/contents.d/app-configs-access` (empty)
- Modify: `t3rminal/config.yaml`, `t3rminal/translations/en.yaml`, `t3rminal/Dockerfile`, `t3rminal/rootfs/usr/lib/t3-app/init`, `t3rminal/rootfs/usr/lib/t3-app/first-pass`
- Test: `tests/container.sh`, `tests/stub_supervisor.py`

- [x] **Step 1: Write the failing checks**

```diff
diff --git a/tests/container.sh b/tests/container.sh
index 4af786e..9f4562d 100755
--- a/tests/container.sh
+++ b/tests/container.sh
@@ -57,4 +57,6 @@ start() {
         echo "a: 1" >configuration.yaml; echo db >home-assistant_v2.db
         echo "pw: x" | tee secrets.yaml >packages/secrets.yaml; echo token >.storage/auth'
+    docker run --rm -v "$p-$name-apps:/apps" --entrypoint bash t3rminal:test -c '
+        mkdir /apps/esphome; echo "a: 1" >/apps/esphome/lamp.yaml; echo "pw: x" >/apps/esphome/secrets.yaml'
     docker run -d --name "$p-$name" --network "$p" "${security[@]}" \
         -e SUPERVISOR_TOKEN=stub-token -e HASSIO_TOKEN=stub-token \
@@ -62,5 +64,5 @@ start() {
         --mount "type=volume,src=$p-sockets,dst=/run/supervisor/api,volume-subpath=$name" \
         -v "$p-$name-config:/config:${1:-rw}" -v "$p-$name-data:/data" \
-        -v "$p-$name-share:/share" "${@:2}" t3rminal:test >/dev/null
+        -v "$p-$name-share:/share" -v "$p-$name-apps:/app_configs:${apps:-rw}" "${@:2}" t3rminal:test >/dev/null
 }
 
@@ -92,4 +94,5 @@ default() {
         check "agents cannot read $file" denied "$(as_t3 cat "$file" 2>/dev/null || echo denied)"
     done
+    check "agents cannot see other apps' folders" denied "$(as_t3 ls /app_configs 2>/dev/null || echo denied)"
     check "Git works in repositories below /config" /config/packages "$(root git init -q /config/packages &&
         as_t3 git -C /config/packages rev-parse --show-toplevel)"
@@ -256,4 +259,29 @@ open() {
 }
 
+other_apps() {
+    start
+    until_ok 90 t3_answers
+    until_ok 20 as_t3 ls /app_configs
+    check "agents can change other apps' files" ok "$(as_t3 sh -c 'echo b >>/app_configs/esphome/lamp.yaml && echo ok')"
+    check "but not read their secrets.yaml" denied "$(as_t3 cat /app_configs/esphome/secrets.yaml 2>/dev/null || echo denied)"
+    check "nor replace their folders" denied "$(as_t3 mv /app_configs/esphome /app_configs/x 2>/dev/null || echo denied)"
+    # Watches as t3 for the moment in which the folder is closed again.
+    as_t3 timeout 20 python3 -c 'if True:
+        import os, time
+        try:
+            while os.listdir("/app_configs"):
+                time.sleep(0.001)
+        except PermissionError:
+            print("closed")' >"$logs/closed" &
+    local watching=$!
+    sleep 1
+    root pkill -KILL -f 'config_access.py /app_configs'
+    root sh -c 'rm /app_configs/esphome/secrets.yaml; echo "pw: new" >/app_configs/esphome/secrets.yaml'
+    wait "$watching"
+    check "the folder closes when the rules start again" closed "$(cat "$logs/closed")"
+    check "and opens without the new secrets.yaml" yes "$(until_ok 20 as_t3 sh -c \
+        'ls /app_configs && ! cat /app_configs/esphome/secrets.yaml' && echo yes)"
+}
+
 pip() {
     start
@@ -297,5 +325,5 @@ no_supervisor() {
 
 no_rules() {
-    start ro
+    start "${1:-ro}"
     until_ok 30 stopped
     check "the app stops" false "$(running)"
@@ -303,8 +331,10 @@ no_rules() {
 }
 
+no_app_rules() { apps=ro no_rules rw; }
+
 cleanup
 mkdir -p "$logs"
 docker network create --subnet 172.30.32.0/23 $p >/dev/null || exit 1
-all="default browser restarts slow_share takeover keeps restored open pip bad_package no_supervisor no_rules"
+all="default browser restarts slow_share takeover keeps restored open other_apps pip bad_package no_supervisor no_rules no_app_rules"
 docker run --rm -v $p-sockets:/sockets --entrypoint bash t3rminal:test -c "cd /sockets && mkdir $all" || exit 1
 docker run -d --name $p-supervisor --network $p --network-alias supervisor --ip 172.30.32.2 \
diff --git a/tests/stub_supervisor.py b/tests/stub_supervisor.py
index 6ae1a60..d122c9f 100644
--- a/tests/stub_supervisor.py
+++ b/tests/stub_supervisor.py
@@ -20,4 +20,5 @@ CHANGES = {
     "open": {**dict.fromkeys(FULL, "full"), "enable_ha_mcp": False, "apt_packages": ["tree"]},
     "bad_package": {"apt_packages": ["no-such-package"], "pip_packages": ["six==0.0.0"]},
+    "other_apps": {"app_configs_access": "full"},
     "pip": {"pip_packages": ["cowsay==6.1"]},
 }
```

- [x] **Step 2: See them fail.** Run: `tests/container.sh default other_apps no_app_rules`
Expected: `FAIL` for "agents cannot see other apps' folders", in `other_apps`, and for "the app stops".

- [x] **Step 3: Add the folder, the option and its text**

```diff
diff --git a/t3rminal/Dockerfile b/t3rminal/Dockerfile
index 31eb7b6..60d8aad 100644
--- a/t3rminal/Dockerfile
+++ b/t3rminal/Dockerfile
@@ -102,8 +102,9 @@ RUN ln -s /opt/t3/t3 /opt/codex/bin/codex /opt/node/bin/node /opt/node/bin/npm \
 COPY licenses/ /usr/share/licenses/t3rminal/
 COPY rootfs/ /
-# So Git works in /config and below, which belong to root, and T3 has a name for
+# So Git works in these folders, which belong to root, and T3 has a name for
 # this machine other than the container's.
 RUN git config --system --add safe.directory /config; \
     git config --system --add safe.directory '/config/*'; \
+    git config --system --add safe.directory '/app_configs/*'; \
     echo 'PRETTY_HOSTNAME="Home Assistant"' >/etc/machine-info; \
     t3 policy check /etc/t3code/policy.json; rm -rf /root/.cache; \
diff --git a/t3rminal/config.yaml b/t3rminal/config.yaml
index 0706228..138dee0 100644
--- a/t3rminal/config.yaml
+++ b/t3rminal/config.yaml
@@ -29,4 +29,8 @@ map:
   - type: share
     read_only: false
+  # Always there, because no option can change this. The rules keep agents out.
+  - type: all_app_configs
+    read_only: false
+    path: /app_configs
 
 # For ha-mcp. No other process gets the token.
@@ -54,4 +58,5 @@ options:
   storage_access: none
   database_access: none
+  app_configs_access: none
   enable_ha_mcp: true
   apt_packages: []
@@ -61,4 +66,5 @@ schema:
   storage_access: list(none|full)
   database_access: list(none|full)
+  app_configs_access: list(none|full)
   enable_ha_mcp: bool
   apt_packages:
diff --git a/t3rminal/translations/en.yaml b/t3rminal/translations/en.yaml
index 07c91b4..0ad7aec 100644
--- a/t3rminal/translations/en.yaml
+++ b/t3rminal/translations/en.yaml
@@ -17,4 +17,11 @@ configuration:
       Whether agents may read and change the database files (*.db) at the top of
       your configuration folder, such as the recorder's history.
+  app_configs_access:
+    name: Access to other apps' folders
+    description: >-
+      Whether agents may read and change the configuration folders of all your
+      other apps, in /app_configs. These often hold passwords and tokens that
+      the options above do not cover, apart from secrets.yaml. Agents can also
+      change what those apps do.
   enable_ha_mcp:
     name: Home Assistant tools
```

- [x] **Step 4: Close the folder at the start, and open it from a service**

```diff
diff --git a/t3rminal/rootfs/etc/s6-overlay/s6-rc.d/app-configs-access/dependencies.d/first-pass b/t3rminal/rootfs/etc/s6-overlay/s6-rc.d/app-configs-access/dependencies.d/first-pass
new file mode 100644
index 0000000..e69de29
diff --git a/t3rminal/rootfs/etc/s6-overlay/s6-rc.d/app-configs-access/run b/t3rminal/rootfs/etc/s6-overlay/s6-rc.d/app-configs-access/run
new file mode 100755
index 0000000..edbfdfe
--- /dev/null
+++ b/t3rminal/rootfs/etc/s6-overlay/s6-rc.d/app-configs-access/run
@@ -0,0 +1,7 @@
+#!/bin/bash
+if [ "$(</run/t3-app/app-configs-access)" != full ]; then exec sleep infinity; fi
+mapfile -t args </run/t3-app/access-args
+rules=(python3 -I /usr/lib/t3-app/config_access.py /app_configs)
+# It may be open still, if this service ended by itself.
+"${rules[@]}" --close || exit 1
+exec "${rules[@]}" "${args[@]}" --other-apps
diff --git a/t3rminal/rootfs/etc/s6-overlay/s6-rc.d/app-configs-access/type b/t3rminal/rootfs/etc/s6-overlay/s6-rc.d/app-configs-access/type
new file mode 100644
index 0000000..5883cff
--- /dev/null
+++ b/t3rminal/rootfs/etc/s6-overlay/s6-rc.d/app-configs-access/type
@@ -0,0 +1 @@
+longrun
diff --git a/t3rminal/rootfs/etc/s6-overlay/user-bundles.d/user/contents.d/app-configs-access b/t3rminal/rootfs/etc/s6-overlay/user-bundles.d/user/contents.d/app-configs-access
new file mode 100644
index 0000000..e69de29
diff --git a/t3rminal/rootfs/usr/lib/t3-app/first-pass b/t3rminal/rootfs/usr/lib/t3-app/first-pass
index 91494a0..6110add 100755
--- a/t3rminal/rootfs/usr/lib/t3-app/first-pass
+++ b/t3rminal/rootfs/usr/lib/t3-app/first-pass
@@ -7,2 +7,8 @@ if ! python3 -I /usr/lib/t3-app/config_access.py /config "${args[@]}"; then
     exit 1
 fi
+# Other apps' folders start closed, whatever the option says. The service app-configs-access
+# opens them after its first pass.
+if ! python3 -I /usr/lib/t3-app/config_access.py /app_configs --close; then
+    echo "config-access: T3 Code will not start, because /app_configs is not protected" >&2
+    exit 1
+fi
diff --git a/t3rminal/rootfs/usr/lib/t3-app/init b/t3rminal/rootfs/usr/lib/t3-app/init
index 4172824..967bad3 100755
--- a/t3rminal/rootfs/usr/lib/t3-app/init
+++ b/t3rminal/rootfs/usr/lib/t3-app/init
@@ -16,4 +16,9 @@ for key in secrets:secrets_yaml_access storage:storage_access database:database_
     fi
 done
+app_configs=$(bashio::config app_configs_access none)
+echo "$app_configs" >"$run/app-configs-access"
+if [ "$app_configs" = full ]; then
+    bashio::log.warning "Agents can read and change other apps' configuration folders"
+fi
 port=$(bashio::app.port 3773)
 if bashio::var.has_value "$port"; then
```

- [x] **Step 5: See everything pass.** Run side by side: `tests/container.sh`, `tests/run.sh`, `tests/lint.sh`
Expected: 72 `PASS`, no `FAIL`; all suites pass; the linters print nothing.

- [x] **Step 6: Commit**

```bash
git add -A t3rminal tests
git commit -m "feat: add an option for other apps' config folders"
```

### Task 3: Documentation

**Files:**
- Modify: `README.md`, `docs/superpowers/specs/2026-12-29-t3-code-app-design.md`

- [x] **Step 1: Describe it.** The clean-up commands were run in Home Assistant's Alpine image: no entry of T3rminal's user is left, other users' entries stay, and all modes are as before, also of files that were made private in between.

`````diff
diff --git a/README.md b/README.md
index d7eeb23..fc05561 100644
--- a/README.md
+++ b/README.md
@@ -33,4 +33,14 @@ You need Home Assistant OS on a 64-bit ARM or Intel/AMD machine, and Home Assist
   whatever the options say. That goes for a private `.claude` folder too: Claude Code then
   says that its settings did not load.
+- "Access to other apps' folders" is off by default. When on, agents can read and change the
+  configuration folders of all your other apps, in `/app_configs`. Many hold passwords under
+  names the app does not know; only `secrets.yaml` and files with access for their owner alone
+  stay closed. Agents can also change what those apps do. T3 opens the folder a moment after the
+  start, when everything in it has been checked. To work in it, add `/app_configs` or a folder
+  below it as a project in T3 Code.
+- For that access, files in those folders get an access list, and look writable for their group
+  (`rw-rw-r--` instead of `rw-r--r--`). No other user gains anything by that, but a program that
+  insists on strict permissions may complain. If an app has trouble after you turned this on,
+  turn it off and use the clean-up commands below.
 - The protection stops agents from reading secrets by themselves. It does not contain a
   hostile one: it could add code to `/config` that Home Assistant runs after a restart.
@@ -43,5 +53,6 @@ You need Home Assistant OS on a 64-bit ARM or Intel/AMD machine, and Home Assist
   administrator. These tools ([ha-mcp](https://github.com/homeassistant-ai/ha-mcp)) trust
   whoever uses them, so while they are on, the file options are no firm barrier. Turn them
-  off if you do not trust what your agents work on.
+  off if you do not trust what your agents work on. They can also restore an old backup of this
+  app, which brings back the options it had then.
 - Backups of the app contain its sign-ins to T3 Connect, Claude Code and Codex. Encrypt those
   you store elsewhere.
@@ -64,4 +75,15 @@ You need Home Assistant OS on a 64-bit ARM or Intel/AMD machine, and Home Assist
   The first command after `apk` removes all access lists. Home Assistant itself uses none.
 
+  Then the other apps' folders. These commands remove only this app's entries, because other apps
+  may have access lists of their own. If this app is still installed, stop it first, because they
+  also open the folder that it keeps closed. It closes the folder again when it starts:
+
+  ```sh
+  find /addon_configs ! -type l ! -perm /077 -exec setfacl -n -x u:61000 {} +
+  find /addon_configs ! -type l -perm /077 -exec setfacl -x u:61000 {} +
+  find /addon_configs ! -type l -exec setfattr -x user.t3-app.closed {} + 2>/dev/null
+  find /addon_configs -user 61000 -exec chown -h root:root {} +
+  ```
+
 To try a change on Home Assistant, copy the `t3rminal` folder into its folder for local apps
 (`local_apps`, or `addons` in some file-sharing apps) and remove the `image` line from
diff --git a/docs/superpowers/specs/2026-12-29-t3-code-app-design.md b/docs/superpowers/specs/2026-12-29-t3-code-app-design.md
index cc00edd..dbaa4ed 100644
--- a/docs/superpowers/specs/2026-12-29-t3-code-app-design.md
+++ b/docs/superpowers/specs/2026-12-29-t3-code-app-design.md
@@ -269,4 +269,5 @@ command has a timeout, and a failure shows T3's message with a retry button.
 | `storage_access` | `none` | same |
 | `database_access` | `none` | same |
+| `app_configs_access` | `none` | Other apps' folders in `/app_configs`, see [More access](2026-12-30-more-access-design.md) |
 | `enable_ha_mcp` | `true` | Offer Home Assistant tools to agents |
 | `apt_packages` | `[]` | Extra Debian packages installed at each start |
@@ -279,5 +280,5 @@ Manifest values that matter for security:
 | Key | Value | Why |
 |---|---|---|
-| `map` | `homeassistant_config` at `/config`, and `share`, both writable | Nothing else is needed |
+| `map` | `homeassistant_config` at `/config`, `share`, and `all_app_configs` at `/app_configs`, all writable | The last one is closed to agents unless `app_configs_access` is `full` |
 | `hassio_api`, `hassio_role` | `true`, `manager` | `ha-mcp`'s app tools, as in the Claude app |
 | `homeassistant_api` | `true` | `ha-mcp` |
`````

- [x] **Step 2: Check and commit**

```bash
tests/lint.sh
git commit -am "docs: describe access to other apps' folders"
```

### Task 4: Pull request

- [x] **Step 1: ASK.** Then push and open the pull request "feat: add an option for other apps' config folders" with `Closes #16`.
- [x] **Step 2:** Both "Test" jobs run the checks with `apparmor.txt`. Expected: the four required checks pass.
- [x] **Step 3: ASK**, then merge, and wait for the tests on `main`.

### Task 5: Release 0.5.0

- [x] **Step 1:** Check that `ha-mcp` on `main` has the version of the user's `ha_mcp_tools` component and of Claude Terminal (10.0.0 on 2026-12-30). If not, stop and ask.
- [x] **Step 2: ASK.** Then publish the draft `v0.5.0` and wait for the Publish workflow.

### Task 6: On the real Home Assistant

- [x] **Step 1: ASK.** Note the modes, owners and ACLs in the apps' config folders, without file contents: `getfacl -R -P -p /addon_configs` as root, kept in a file on the user's machine. Make a backup of T3rminal, which stops it for some seconds, and update it. Agents must be idle for both. (The SSH app has no `getfacl`, so a Python script saved and could restore the same.)
- [x] **Step 2:** With the option at `none`: only the top folder has an entry for user 61000, and nothing below it changed.
- [x] **Step 3: ASK.** Set the option to `full` and restart T3rminal. In the log: no line that starts with `config-access:` and names `/app_configs`. Show the user any that appears.
- [x] **Step 4:** All other apps still run and log no new errors about permissions. **ASK**, then restart the apps that have files in these folders, one after the other, and see that each starts.
- [x] **Step 5:** The user adds an app's folder as a project in T3 and lets an agent change a harmless file in it.
- [x] **Step 6:** Record the results in `docs/superpowers/specs/2026-12-29-trial-results.md`, without names of apps or files, and tick this plan.

If an app does not start in Step 4: set the option to `none`, stop T3rminal, and bring back the saved list with `setfacl --restore=<file>`. This was tried in Alpine and restores modes, owners and ACLs exactly. It reports an error for each listed file that is gone by then, and still restores the rest. Start T3rminal, which closes the top again, restart the app, and tell the user.

## Not in this plan

- A list of single apps. The user chose one switch.
- The `ha` command (#15), which comes next.
