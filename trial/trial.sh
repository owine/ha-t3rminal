#!/command/with-contenv bash
# shellcheck shell=bash
# Answer the design's open questions on a real Home Assistant.
# Writes only to /data and /config/t3-trial. The rest of /config is a dry run.
set -uo pipefail

report=/data/report.txt
work=/config/t3-trial
base=/data/t3
access=(python3 -B /usr/lib/t3-app/config_access.py)

# Nothing here needs the Supervisor, so keep its token away from agents.
unset SUPERVISOR_TOKEN HASSIO_TOKEN
rm -f /run/s6/container_environment/{SUPERVISOR,HASSIO}_TOKEN

say() { echo "$*" | tee -a "$report"; }
as_t3() { HOME=/data/home setpriv --reuid 1000 --regid 1000 --clear-groups "$@"; }

# check NAME EXPECTED ACTUAL
check() {
    if [ "$2" = "$3" ]; then say "PASS  $1"; else say "FAIL  $1 (expected '$2', got '$3')"; fi
}

# codex_run MODE SCRIPT: the last line Codex's sandbox prints
codex_run() {
    as_t3 timeout 30 codex sandbox -c "sandbox_mode=\"$1\"" -- sh -c "$2" 2>&1 | tail -n 1
}

start_t3() {
    # exec, so that t3_pid is T3 itself and not a shell around it
    (
        export HOME=/data/home
        exec setpriv --reuid 1000 --regid 1000 --clear-groups \
            t3 serve --host 127.0.0.1 --port 3773 --base-dir "$base" "$work"
    ) >>/data/t3.log 2>&1 &
    t3_pid=$!
    for _ in $(seq 60); do
        curl -fsS -o /dev/null http://127.0.0.1:3773/ 2>/dev/null && return 0
        sleep 1
    done
    return 1
}

: >"$report"
# Start with a fresh folder, but never delete one that this app did not make.
# Reusing it would let links left by an agent redirect the root writes below.
if [ -e "$work" ] && [ ! -e /data/made-work-folder ]; then
    say "FAIL  $work already exists. Move it away and start the app again."
    exit 1
fi
touch /data/made-work-folder
rm -rf "$work"
mkdir -p /data/home "$base" "$work/.storage"
chown t3:t3 /data/home "$base"
python3 -B /opt/trial/report_server.py &

say "== System"
say "arch: $(uname -m), kernel: $(uname -r)"
say "file system of /config: $(stat -f -c %T /config), mode $(stat -c '%a %U' /config)"
say "AppArmor: $(tr -d '\0' </proc/self/attr/current 2>/dev/null || echo none)"

say "== File rules, in $work only"
echo "a: 1" >"$work/configuration.yaml"
echo "pw: x" >"$work/secrets.yaml"
echo "token" >"$work/.storage/auth"
chmod 644 "$work/configuration.yaml" "$work/secrets.yaml" "$work/.storage/auth"
say "apply: $("${access[@]}" "$work" 2>&1)"
cd "$work" || exit 1
check "t3 can edit configuration.yaml" ok "$(as_t3 sh -c 'echo b >>configuration.yaml && echo ok' 2>&1)"
check "t3 cannot read secrets.yaml" denied "$(as_t3 cat secrets.yaml 2>/dev/null || echo denied)"
check "t3 cannot read .storage" denied "$(as_t3 cat .storage/auth 2>/dev/null || echo denied)"

say "== Dry run over all of /config (changes nothing)"
say "first pass:  $("${access[@]}" --dry-run /config 2>&1)"
say "second pass: $("${access[@]}" --dry-run /config 2>&1)"

say "== Codex sandbox"
check "read-only: can read" "a: 1" "$(codex_run read-only 'head -n 1 configuration.yaml')"
check "read-only: cannot write" blocked "$(codex_run read-only 'echo x >>configuration.yaml || echo blocked')"
check "workspace-write: can write" ok "$(codex_run workspace-write 'echo c >>configuration.yaml && echo ok')"
check "workspace-write: no secrets" blocked "$(codex_run workspace-write 'cat secrets.yaml || echo blocked')"
check "full access: no secrets" blocked "$(codex_run danger-full-access 'cat secrets.yaml || echo blocked')"

say "== T3"
if start_t3; then say "PASS  T3 answers"; else say "FAIL  T3 did not start: $(tail -n 3 /data/t3.log)"; fi
check "T3 is not root" 1000 "$(stat -c %u "/proc/$t3_pid")"

say "== T3 Connect"
if [ "${TRIAL_CONNECT:-1}" = 1 ]; then
    echo "Open the sign-in link below within 15 minutes."
    if as_t3 timeout 900 t3 connect link --headless --base-dir "$base"; then
        kill "$t3_pid"
        wait "$t3_pid"
        if start_t3; then say "PASS  T3 restarted after linking"; else say "FAIL  T3 did not restart"; fi
        sleep 20
        say "status: $(as_t3 t3 connect status --base-dir "$base" --json 2>&1)"
    else
        say "FAIL  linking did not finish"
    fi
fi
say "== Done. Leave the app running while you test T3 Connect and the sidebar page."
wait
