#!/usr/bin/env bash
# Start the app as Supervisor would, against tests/stub_supervisor.py, and check
# it from the outside and as the t3 user. Needs the network: apt and T3 Connect.
# Docker Desktop has no AppArmor, so there this says nothing about apparmor.txt.
# Arguments choose scenarios (the functions below `start`); default: all.
# The scenarios are called by name, and code in single quotes is for a container.
# shellcheck disable=SC2329,SC2016
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
docker build -q -t t3rminal:test t3rminal >/dev/null || exit 1

security=(--security-opt seccomp=unconfined)
# On a machine with AppArmor, load t3rminal/apparmor.txt and name it here.
if [ -n "${APPARMOR_PROFILE:-}" ]; then security+=(--security-opt "apparmor=$APPARMOR_PROFILE"); fi

p=t3rminal-test
logs=$(mktemp -d)
cleanup() {
    docker ps -aq --filter "name=^$p-" | xargs docker rm -f >/dev/null 2>&1
    docker volume ls -q --filter "name=^$p-" | xargs docker volume rm >/dev/null 2>&1
    docker network rm $p >/dev/null 2>&1
    rm -rf "$logs"
}
trap cleanup EXIT

# check NAME EXPECTED ACTUAL
check() {
    if [ "$2" = "$3" ]; then echo "PASS  $1"; else echo "FAIL  $1 (expected '$2', got '$3')"; fi
}
# until_ok SECONDS COMMAND...
until_ok() {
    local end=$((SECONDS + $1))
    shift
    until "$@" >/dev/null 2>&1; do
        [ "$SECONDS" -lt "$end" ] || return 1
        sleep 0.3
    done
}
root() { docker exec "$p-$name" "$@"; }
# docker exec passes on the container's first environment, token included, which
# no service of the app does.
as_t3() {
    docker exec -u t3 -w /config -e HOME=/data/home -e T3CODE_HOME=/data/t3 "$p-$name" \
        env -u SUPERVISOR_TOKEN -u HASSIO_TOKEN "$@"
}
ingress() { docker exec "$p-supervisor" curl -sS -m 10 "$@"; }
t3_answers() { root curl -fsS -m 2 http://127.0.0.1:3773/; }
running() { docker inspect -f '{{.State.Running}}' "$p-$name"; }

t3_pid() { root s6-svstat -o pid /run/service/t3; }
stopped() { [ "$(running)" = false ]; }

# start [MOUNT OPTION [DOCKER OPTION...]]: a fresh app named $name
start() {
    docker run --rm -v "$p-$name-config:/config" --entrypoint bash t3rminal:test -c '
        cd /config; mkdir .storage packages
        echo "a: 1" >configuration.yaml; echo db >home-assistant_v2.db
        echo "pw: x" | tee secrets.yaml >packages/secrets.yaml; echo token >.storage/auth'
    docker run --rm -v "$p-$name-apps:/apps" --entrypoint bash t3rminal:test -c '
        mkdir /apps/esphome; echo "a: 1" >/apps/esphome/lamp.yaml; echo "pw: x" >/apps/esphome/secrets.yaml'
    docker run -d --name "$p-$name" --network "$p" "${security[@]}" \
        -e SUPERVISOR_TOKEN=stub-token -e HASSIO_TOKEN=stub-token \
        -e SUPERVISOR_SOCKET=/run/supervisor/api/supervisor.sock \
        --mount "type=volume,src=$p-sockets,dst=/run/supervisor/api,volume-subpath=$name" \
        -v "$p-$name-config:/config:${1:-rw}" -v "$p-$name-data:/data" \
        -v "$p-$name-share:/share" -v "$p-$name-apps:/app_configs:${apps:-rw}" "${@:2}" t3rminal:test >/dev/null
}

default() {
    start
    until_ok 90 t3_answers || { echo "FAIL  T3 does not answer"; return; }
    echo "PASS  T3 answers"
    check "T3 runs as its own user and group" "61000 61000 61000" \
        "$(root ps -o uid=,gid=,supgid= -p "$(t3_pid)" | xargs)"
    check "T3 is closed to other apps" closed \
        "$(ingress "http://$p-$name:3773/" >/dev/null 2>&1 || echo closed)"

    # The token and codes
    # [t] keeps the search from finding itself.
    local search='grep -rsl "stub-[t]oken" /run /etc /tmp /var /data /config
        cat /proc/*/environ /proc/*/cmdline 2>/dev/null | tr "\0" "\n" | grep "stub-[t]oken"'
    check "t3 cannot find the Supervisor token" "" "$(as_t3 bash -c "$search")"
    check "nor use Supervisor's socket" denied "$(as_t3 curl -s --unix-socket \
        /run/supervisor/api/supervisor.sock http://supervisor/addons/self/info || echo denied)"
    check "though root can" /run/t3-app/supervisor-token "$(root bash -c "$search" | head -n 1)"
    check "T3's errors go through the log filter too" yes "$(root bash -c '
        [ "$(readlink /proc/$1/fd/1)" = "$(readlink /proc/$1/fd/2)" ] && echo yes' - "$(t3_pid)")"
    check "no pairing code in the log" "" "$(docker logs "$p-$name" 2>&1 | grep -E '^Token|Pairing URL|token=|█')"

    # Files
    check "agents can edit configuration.yaml" ok "$(as_t3 sh -c 'echo b >>configuration.yaml && echo ok')"
    check "agents can use /share" ok "$(as_t3 sh -c 'echo b >/share/new && echo ok')"
    for file in secrets.yaml packages/secrets.yaml .storage/auth home-assistant_v2.db; do
        check "agents cannot read $file" denied "$(as_t3 cat "$file" 2>/dev/null || echo denied)"
    done
    check "the ha command is off, and says so" "ha: off. 1" \
        "$(as_t3 sh -c 'ha core info 2>&1; echo $?' | sed 's/ The user.*//' | xargs)"
    check "without a gate" "" "$(root sh -c 'ls -d /run/t3-app/ha 2>/dev/null; pgrep -f "[h]a_gate.py"')"
    check "agents cannot see other apps' folders" denied "$(as_t3 ls /app_configs 2>/dev/null || echo denied)"
    check "Git works in repositories below /config" /config/packages "$(root git init -q /config/packages &&
        as_t3 git -C /config/packages rev-parse --show-toplevel)"
    root sh -c 'cd /config && echo "pw: new" >tmp && mv tmp secrets.yaml'
    sleep 1
    check "nor after Home Assistant replaces it" denied "$(as_t3 cat secrets.yaml 2>/dev/null || echo denied)"
    for mode in workspace-write danger-full-access; do
        check "Codex, $mode: writes, no secrets" "ok denied" "$(as_t3 timeout 30 codex sandbox \
            -c "sandbox_mode=\"$mode\"" -- sh -c \
            'echo c >>configuration.yaml && echo ok; cat secrets.yaml || echo denied' 2>/dev/null | xargs)"
    done

    # T3's setup
    until_ok 60 root curl -fsS http://127.0.0.1:7682/healthz
    check "ha-mcp answers" 200 "$(root curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:7682/healthz)"
    check "ha-mcp refuses websites" "421 403" "$(root curl -s -o /dev/null -w '%{http_code} ' \
        -H 'Host: website.example' http://127.0.0.1:7682/mcp)$(root curl -s -o /dev/null -w '%{http_code}' \
        -H 'Origin: https://website.example' http://127.0.0.1:7682/mcp)"
    check "ha-mcp uses its token, not root's socket" SUPERVISOR_TOKEN "$(root s6-setuidgid hamcp bash -c '
        tr "\0" "\n" </proc/$(pgrep -o -u hamcp)/environ' | grep -oE '^SUPERVISOR_(TOKEN|SOCKET)')"
    check "ha-mcp is registered" http://127.0.0.1:7682/mcp \
        "$(as_t3 jq -r '.mcpServers["ha-mcp"] | .url // .transport.url' /data/t3/userdata/settings.json)"
    check "Home Assistant's MCP server is off" "null off" "$(as_t3 jq -c '.mcpServers["home-assistant"]' \
        /data/t3/userdata/settings.json) $(root curl -s http://127.0.0.1:7683/mcp || echo off)"
    check "the policy is in force" approval-required "$(as_t3 t3 policy show | grep -o approval-required)"
    # It would log a warning every few seconds: a container cannot keep the machine awake.
    check "T3 does not try to keep the machine awake" "keepAwakeWhileAgentsWork = false" \
        "$(as_t3 t3 policy show | grep -oE 'keepAwakeWhileAgentsWork = [a-z]+')"
    until_ok 30 root test -e /data/t3-app/first-run-done
    check "/config is a project" "already exists" "$(as_t3 t3 project add /config 2>&1 | grep -o 'already exists')"

    # T3 takes its own variables out of the environment of its terminals.
    check "t3 in a terminal of T3 finds the running server" "1 no" "$(docker exec -u t3 -e HOME=/data/home \
        "$p-$name" bash -c 't3 auth pairing create --label from-terminal >/dev/null
            t3 auth pairing list --base-dir /data/t3 | grep -c from-terminal; ls -d ~/.t3 2>/dev/null || echo no' | xargs)"

    # The page
    local page="http://$p-$name:7680"
    check "the page opens from ingress" 200 "$(ingress -o /dev/null -w '%{http_code}' "$page/")"
    check "and from nowhere else" 000 "$(root curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:7680/)"
    until_ok 20 sh -c "docker exec $p-supervisor curl -s $page/api/status | grep -q not-linked"
    check "it shows the status" "$(as_t3 t3 --version | grep -oE '[0-9.]+$') not-linked true" \
        "$(ingress "$page/api/status" | jq -r '[.versions.t3, .connect.state, .rules.ok] | join(" ")')"
    ingress -o /dev/null -X POST -H 'X-T3rminal: 1' "$page/api/connect"
    until_ok 20 sh -c "docker exec $p-supervisor curl -s $page/api/status | grep -q '\"waiting\"'"
    check "it offers no pairing while T3 is closed" '{"state":"off"} 502' \
        "$(address) $(pair -o /dev/null -w '%{http_code}')"
    # Not with umask, which does not count in a folder with a default access list.
    root python3 -c 'import os; os.open("/config/mine.yaml", os.O_CREAT, 0o600)'
    root /command/s6-svc -r /run/service/config-access # its first pass is a full one
    until_ok 20 sh -c "docker exec $p-supervisor curl -s $page/api/status | grep -q mine.yaml"
    check "it lists a YAML file that agents cannot open" /config/mine.yaml \
        "$(ingress "$page/api/status" | jq -r '.closed.entries[].path')"
    root sh -c "$(ingress "$page/api/status" | jq -r '.closed.entries[0].command')"
    check "and its command opens it" yes "$(until_ok 10 as_t3 cat /config/mine.yaml && echo yes)"
    check "it gets a T3 Connect sign-in link" https://accounts.t3.codes/device \
        "$(ingress "$page/api/status" | jq -r '.link.url // "" | split("?")[0]')"
}

# T3 downloads Chrome (130 MB) when it opens the first page. Any thread ID will do.
browser() {
    start
    until_ok 90 t3_answers || { echo "FAIL  T3 does not answer"; return; }
    as_t3 python3 -c 'if True:
        import http.server
        class Page(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                open("/data/home/visits", "a").write(self.path + " " + self.headers["User-Agent"] + "\n")
        http.server.HTTPServer(("127.0.0.1", 8098), Page).serve_forever()' >/dev/null 2>&1 &
    until_ok 10 root curl -fsS http://127.0.0.1:8098/ready
    as_t3 env T3CODE_THREAD_ID=00000000-0000-4000-8000-000000000001 t3 browser open http://127.0.0.1:8098/page
    until_ok 120 as_t3 grep -q '^/page .*Chrome/' /data/home/visits
    check "T3's browser opens a page" yes "$(as_t3 grep -q '^/page .*Chrome/' /data/home/visits && echo yes)"
    # [t] keeps the search from finding itself.
    check "in Chrome's sandbox" "2 own" "$(root bash -c 'for pid in $(pgrep -f "[t]ype=renderer"); do
        echo "$(sed -n "s/^Seccomp:\t//p" "/proc/$pid/status")" \
            "$([ "$(readlink "/proc/$pid/ns/user")" = "$(readlink /proc/1/ns/user)" ] && echo shared || echo own)"
        done | sort -u')"
    check "as the agents' user" t3 "$(root bash -c 'ps -o user= -p "$(pgrep -d , -f "[c]hrome-headless-shell")" | sort -u')"
    check "it has fonts for text and emoji" "DejaVuSans.ttf NotoColorEmoji.ttf" \
        "$(as_t3 sh -c 'fc-match -f "%{file} " sans-serif; fc-match -f "%{file}" emoji' | sed 's#[^ ]*/##g')"
}

new_t3() { [ "$(t3_pid)" -gt 0 ] && [ "$(t3_pid)" != "$1" ]; }
restarts() {
    start
    until_ok 90 t3_answers
    local before
    before=$(t3_pid)
    root bash -c 'PATH=/command:$PATH s6-svc -t /run/service/t3' # as the page does
    until_ok 20 new_t3 "$before"
    until_ok 30 t3_answers
    check "T3 comes back after the page restarts it" "1 yes" \
        "$(root pgrep -cf '^t3 serve') $([ "$(t3_pid)" != "$before" ] && echo yes)"
    stops_in_time
}
# After 20 s the app kills T3 (t3/timeout-kill), which then cannot save its threads, and s6
# always waits 3 s at the end. So from 23 s on, T3 was killed. A shorter limit would only
# measure the machine: all scenarios at once keep it busy.
stops_in_time() {
    local stopping=$SECONDS
    docker stop -t 30 "$p-$name" >/dev/null
    stopping=$((SECONDS - stopping))
    check "the app stops in time" yes "$([ "$stopping" -lt 23 ] && echo yes || echo "$stopping s")"
}

slow_share() {
    printf '#!/bin/bash\nexec sleep 100\n' >"$logs/slow"
    chmod 755 "$logs/slow"
    start rw -v "$logs/slow:/usr/lib/t3-app/share-access:ro"
    until_ok 90 t3_answers
    check "T3 does not wait for the pass over /share" yes "$(root pgrep -f 'sleep 10[0]' >/dev/null && echo yes)"
    stops_in_time
}

takeover() {
    start
    until_ok 90 t3_answers
    local page
    page=$(root /command/s6-svstat -o pid /run/service/page)
    check "agents cannot stop the page" "denied $page" \
        "$(as_t3 bash -c "kill $page 2>/dev/null || echo denied") $(root /command/s6-svstat -o pid /run/service/page)"
    # If the page ever stops by itself, an agent may be the first to take its port.
    root /command/s6-svc -wd -d /run/service/page
    as_t3 python3 -c 'import http.server as h; h.HTTPServer(("", 7680), h.SimpleHTTPRequestHandler).serve_forever()' \
        >/dev/null 2>&1 &
    until_ok 10 sh -c "docker exec $p-supervisor curl -s http://$p-$name:7680/ | grep -q ."
    root /command/s6-svc -u /run/service/page
    until_ok 30 stopped
    check "the app stops when another program holds the page's port" false "$(running)"
}

keeps() {
    start
    until_ok 90 root test -e /data/t3-app/first-run-done
    as_t3 t3 project remove /config >/dev/null 2>&1
    local before
    before=$(as_t3 cat /data/t3/userdata/environment-id)
    docker restart -t 30 "$p-$name" >/dev/null
    until_ok 90 t3_answers
    sleep 6 # the page looks every 5 s
    check "T3 keeps its identity" "$before" "$(as_t3 cat /data/t3/userdata/environment-id)"
    check "a project the user removed stays removed" "Added project" \
        "$(as_t3 t3 project add /config 2>&1 | grep -o 'Added project')"
}

# Supervisor restores a backup by copying it as root, so all files change owner.
restored() {
    start
    until_ok 90 root test -e /data/t3-app/first-run-done
    until_ok 60 root curl -fsS http://127.0.0.1:7682/healthz
    as_t3 sh -c 'ln -s /config/secrets.yaml /config/.storage /data/home/'
    local before
    before=$(as_t3 cat /data/t3/userdata/environment-id)
    docker stop -t 30 "$p-$name" >/dev/null
    docker run --rm -v "$p-$name-data:/data" --entrypoint chown t3rminal:test -hR 0:0 /data
    docker start "$p-$name" >/dev/null
    until_ok 90 t3_answers
    until_ok 60 root curl -fsS http://127.0.0.1:7682/healthz
    check "T3 starts from a restored backup" yes "$(t3_answers >/dev/null && echo yes)"
    check "with its identity" "$before" "$(as_t3 cat /data/t3/userdata/environment-id)"
    check "ha-mcp too" 200 "$(root curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:7682/healthz)"
    # T3 and Codex are running, and find would count a file that goes away as another user's.
    check "each user has its files back" "" "$(root bash -c 'find /data/t3 /data/home -ignore_readdir_race ! -user t3 | head -n 3
        find /data/ha-mcp /data/ha_mcp_backups -ignore_readdir_race ! -user hamcp | head -n 3')"
    check "but not what links lead to" "root root denied" \
        "$(root stat -c %U /config/secrets.yaml /config/.storage | xargs) $(as_t3 cat /data/home/secrets.yaml 2>/dev/null || echo denied)"
}

open() {
    start
    until_ok 120 t3_answers || { echo "FAIL  T3 does not answer"; return; }
    for file in secrets.yaml .storage/auth home-assistant_v2.db; do
        check "agents can read $file" yes "$(as_t3 cat "$file" >/dev/null 2>&1 && echo yes)"
    done
    check "T3 is open to the network" 200 \
        "$(ingress -o /dev/null -w '%{http_code}' "http://$p-$name:3773/")"
    check "the page uses the machine's address" '{"state":"ok","url":"http://192.0.2.7:3773"}' "$(address)"
    check "ha-mcp is off" "null off" "$(as_t3 sh -c 'jq -c .mcpServers /data/t3/userdata/settings.json 2>/dev/null || echo null
        curl -s http://127.0.0.1:7682/healthz || echo off' | xargs)"
    check "the extra package is there" /usr/bin/tree "$(root which tree)"
}

# pair: what the page answers when its button is pressed. The page waits as long: T3's command
# is slow while all scenarios run.
pair() { ingress -m 40 "$@" -X POST -H 'X-T3rminal: 1' "http://$p-$name:7680/api/pair"; }
# redeem CODE: the HTTP status when a device uses it, as T3's own client does
redeem() {
    root curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:3773/oauth/token \
        -d grant_type=urn:ietf:params:oauth:grant-type:token-exchange -d "subject_token=$1" \
        -d subject_token_type=urn:t3:params:oauth:token-type:environment-bootstrap \
        -d requested_token_type=urn:ietf:params:oauth:token-type:access_token
}
address() { ingress "http://$p-$name:7680/api/status" | jq -c .address; }

no_address() {
    start
    until_ok 90 t3_answers
    check "the page asks for an address" '{"state":"missing"} 502' \
        "$(address) $(pair -o /dev/null -w '%{http_code}')"
}

app_network() {
    start
    until_ok 90 t3_answers
    until_ok 60 root curl -fsS http://127.0.0.1:7682/healthz
    check "other apps can reach T3" 200 "$(ingress -o /dev/null -w '%{http_code}' "http://$p-$name:3773/")"
    check "but not ha-mcp, which runs" "200 closed" \
        "$(root curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:7682/healthz) $(ingress \
            "http://$p-$name:7682/healthz" >/dev/null 2>&1 || echo closed)"
    local answer code
    answer=$(pair)
    code=$(jq -r .code <<<"$answer")
    check "the page makes a link to the address in the options" "https://t3.example.ts.net/pair#token=$code" \
        "$(jq -r .link <<<"$answer")"
    check "with a QR code" true "$(jq '.qr | length > 20' <<<"$answer")"
    check "the running server knows the code" "1 200 401" "$(as_t3 t3 auth pairing list --json |
        jq 'map(select(.label == "Sidebar page")) | length') $(redeem "$code") $(redeem "$code")"
    check "the code is not in the log" 0 "$(docker logs "$p-$name" 2>&1 | grep -c "$code")"
    check "other apps cannot ask for one" closed "$(docker run --rm --network "$p" --entrypoint curl t3rminal:test \
        -sS -m 5 -X POST -H 'X-T3rminal: 1' "http://$p-$name:7680/api/pair" 2>/dev/null || echo closed)"
}

other_apps() {
    start
    until_ok 90 t3_answers
    until_ok 20 as_t3 ls /app_configs
    check "agents can change other apps' files" ok "$(as_t3 sh -c 'echo b >>/app_configs/esphome/lamp.yaml && echo ok')"
    check "but not read their secrets.yaml" denied "$(as_t3 cat /app_configs/esphome/secrets.yaml 2>/dev/null || echo denied)"
    check "nor replace their folders" denied "$(as_t3 mv /app_configs/esphome /app_configs/x 2>/dev/null || echo denied)"
    # Watches as t3 for the moment in which the folder is closed again.
    as_t3 timeout 20 python3 -c 'if True:
        import os, time
        try:
            while os.listdir("/app_configs"):
                time.sleep(0.001)
        except PermissionError:
            print("closed")' >"$logs/closed" &
    local watching=$!
    sleep 1
    root pkill -KILL -f 'config_access.py /app_configs'
    root sh -c 'rm /app_configs/esphome/secrets.yaml; echo "pw: new" >/app_configs/esphome/secrets.yaml'
    wait "$watching"
    check "the folder closes when the rules start again" closed "$(cat "$logs/closed")"
    check "and opens without the new secrets.yaml" yes "$(until_ok 20 as_t3 sh -c \
        'ls /app_configs && ! cat /app_configs/esphome/secrets.yaml' && echo yes)"
}

ha_cli() {
    start
    until_ok 90 t3_answers
    until_ok 20 as_t3 ha core info
    check "agents can use ha" "version: 2026.12.4" "$(as_t3 ha core info)"
    check "also from T3, whose environment names Supervisor's socket" 2026.12.4 "$(as_t3 env \
        SUPERVISOR_SOCKET=/run/supervisor/api/supervisor.sock ha core info --raw-json | jq -r .data.version)"
    check "a log that is followed arrives line by line" "line 0" \
        "$(as_t3 timeout 2 ha core logs --follow 2>&1 | head -n 1)"
    check "it restarts Home Assistant" 0 "$(as_t3 ha core restart --no-progress >/dev/null; echo $?)"
    for command in "apps stop self" "apps stop 0a1b2c3d_t3rminal" "apps uninstall 0a1b2c3d_t3rminal" \
        "mounts add x --type nfs --server nas --path /backups --usage share" \
        "backups restore 1234abcd" "backups restore 1234abcd --app 0a1b2c3d_t3rminal" \
        "supervisor options --debug=true"; do
        # shellcheck disable=SC2086
        check "but not: ha $command" "1 refused" \
            "$(as_t3 ha $command --no-progress >"$logs/ha" 2>&1; echo $?) $(grep -o 'T3rminal refuses' "$logs/ha" | sed 's/.* //; s/refuses/refused/')"
    done
    check "it restores another app" 0 \
        "$(as_t3 ha backups restore 1234abcd --app core_ssh --no-progress >/dev/null; echo $?)"
    check "it follows a log whose name needs escaping" "line 0" "$(as_t3 timeout 2 \
        ha host logs --identifier "(udev-worker)" --follow 2>&1 | head -n 1)"
    # Docker can be late with the last lines.
    until_ok 10 sh -c "docker logs $p-supervisor 2>&1 | grep -q 'restore/partial.*core_ssh'"
    check "Supervisor got only what the rules allow" \
        'POST /backups/1234abcd/restore/partial {"addons": ["core_ssh"]} POST /core/restart' \
        "$(docker logs "$p-supervisor" 2>&1 | grep -oE '^got POST .*' | grep -v ' /core/api/mcp[ /]' | sed 's/^got //; s/ *$//' | sort -u | paste -sd ' ' -)"
    local gate='curl -s -o /dev/null -w "%{http_code}" --unix-socket /run/t3-app/ha/socket http://x/core/info'
    check "the gate is for agents only" "200 000" "$(as_t3 sh -c "$gate") $(docker exec -u hamcp "$p-$name" sh -c "$gate")"
    check "and runs as its own user" hagate "$(root bash -c 'ps -o user= -p "$(pgrep -f "[h]a_gate.py")"')"
    local search='grep -rsl "stub-[t]oken" /run /etc /tmp /var /data /config
        cat /proc/*/environ /proc/*/cmdline 2>/dev/null | tr "\0" "\n" | grep "stub-[t]oken"'
    check "t3 cannot find the token" "" "$(as_t3 bash -c "$search")"
    check "the log names what was changed and refused" "POST /core/restart refused: POST /addons/self/stop" \
        "$(docker logs "$p-$name" 2>&1 | grep -oE '^\[ha\] (POST /core/restart|refused: POST /addons/self/stop)$' | sed 's/^.ha. //' | sort -u | xargs)"
    # In workspace-write, Codex's own sandbox lets no program open a socket.
    check "Codex with full access can use ha" "version: 2026.12.4" "$(as_t3 timeout 30 codex sandbox \
        -c 'sandbox_mode="danger-full-access"' -- ha core info 2>/dev/null)"
    stops_in_time
}

core_mcp() {
    # Slower than T3, which must wait for it all the same.
    { echo 'import time; time.sleep(20)'; cat t3rminal/rootfs/usr/lib/t3-app/mcp_gate.py; } >"$logs/slow-gate"
    start rw -v "$logs/slow-gate:/usr/lib/t3-app/mcp_gate.py:ro"
    until_ok 90 t3_answers
    local url=http://127.0.0.1:7683/mcp
    check "agents do not start before the gate" 405 "$(root curl -s -o /dev/null -w '%{http_code}' "$url")"
    until_ok 30 root curl -s -o /dev/null "$url"
    check "T3 knows Home Assistant's MCP server" "$url" \
        "$(as_t3 jq -r '.mcpServers["home-assistant"] | .url // .transport.url' /data/t3/userdata/settings.json)"
    check "agents can call a tool" "did esphome__compile private.yaml" "$(as_t3 curl -s -H 'Content-Type: application/json' -d '{"jsonrpc": "2.0",
        "id": 1, "method": "tools/call", "params": {"name": "esphome__compile", "arguments": {"configuration": "private.yaml"}}}' \
        "$url" | jq -r '.result.content[0].text')"
    check "Claude Code connects" Connected "$(as_t3 sh -c "cd /tmp && claude mcp add -s user -t http test $url >/dev/null &&
        claude mcp list 2>&1 | grep '^test' | grep -o 'Connected'; claude mcp remove -s user test >/dev/null")"
    check "the log names the tool, but not what for" "1 0" "$(docker logs "$p-$name" 2>&1 |
        grep -cx '\[home-assistant\] tool: esphome__compile') $(docker logs "$p-$name" 2>&1 | grep -c private.yaml)"
    check "websites cannot use it" 403 "$(root curl -s -o /dev/null -w '%{http_code}' -H 'Origin: https://website.example' \
        -H 'Content-Type: application/json' -d '{}' "$url")"
    check "nor other apps" closed "$(ingress "http://$p-$name:7683/mcp" >/dev/null 2>&1 || echo closed)"
    local search='grep -rsl "stub-[t]oken" /run /etc /tmp /var /data /config
        cat /proc/*/environ /proc/*/cmdline 2>/dev/null | tr "\0" "\n" | grep "stub-[t]oken"'
    check "t3 cannot find the token" "" "$(as_t3 bash -c "$search")"
}

single_mcp() {
    start
    until_ok 90 t3_answers
    local url=http://127.0.0.1:7683/mcp/esphome-device-builder
    local call='{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "esphome__compile", "arguments": {"configuration": "a.yaml"}}}'
    check "each app is a server in T3, the shared tools are not" \
        "app app-3d-printer esphome-device-builder esphome-device-builder-2 ha-mcp ha-mcp-2 nobody-s t3-code-2 $(printf 'x%.0s' {1..44})" \
        "$(as_t3 jq -r '.mcpServers | keys | join(" ")' /data/t3/userdata/settings.json)"
    check "under its address" "$url" \
        "$(as_t3 jq -r '.mcpServers["esphome-device-builder"] | .url // .transport.url' /data/t3/userdata/settings.json)"
    check "T3 accepts these names" 0 "$(docker logs "$p-$name" 2>&1 | grep -c 'failed to parse settings.json')"
    check "agents can call an app's tool" "did esphome__compile a.yaml" \
        "$(as_t3 curl -s -H 'Content-Type: application/json' -d "$call" "$url" | jq -r '.result.content[0].text')"
    check "but not the shared tools" 404 "$(as_t3 curl -s -o /dev/null -w '%{http_code}' \
        -H 'Content-Type: application/json' -d "$call" http://127.0.0.1:7683/mcp)"
    check "the log helps with a wrong name" 1 "$(docker logs "$p-$name" 2>&1 |
        grep -c 'no AI tools called "Nobody.s". It has: "Device control", "ESPHome Device Builder"')"
    check "t3 cannot find the token" "" "$(as_t3 bash -c 'cat /proc/*/environ /proc/*/cmdline 2>/dev/null |
        tr "\0" "\n" | grep "stub-[t]oken"; grep -rsl "stub-[t]oken" /run /data')"
}

no_name() {
    start
    until_ok 90 t3_answers
    check "ha stays off if the app cannot learn its own name" "1 yes" \
        "$(as_t3 ha core info >/dev/null 2>&1; echo $?) $(t3_answers >/dev/null && echo yes)"
}

pip() {
    start
    until_ok 120 t3_answers || { echo "FAIL  T3 does not answer"; return; }
    check "agents can import a package from the options" 6.1 \
        "$(as_t3 python3 -c 'from importlib.metadata import version; import cowsay; print(version("cowsay"))')"
    check "and run its program, from T3 and in a terminal" "yes /data/home/.local/bin/cowsay" \
        "$(as_t3 bash -c 'tr "\0" "\n" </proc/$1/environ | grep -q "^PATH=.*:/data/home/.local/bin$" && echo yes' \
            - "$(t3_pid)") $(as_t3 bash -lc 'command -v cowsay')"
    check "without a warning that it is not on PATH" 0 "$(docker logs "$p-$name" 2>&1 | grep -c 'not on PATH')"
    check "root did not install it" t3 "$(root stat -c %U /data/home/.local/bin/cowsay)"
    check "root does not look there" "" "$(root bash -lc 'command -v cowsay')"
    as_t3 python3 -m pip install -q six
    as_t3 sh -c 'printf "#!/bin/sh\necho fake\n" >/data/home/.local/bin/git && chmod +x /data/home/.local/bin/git'
    # Python runs this whenever t3 starts it. If that is before the page has its port, an
    # agent could take the port, and Home Assistant would show the agent's page.
    as_t3 sh -c '
        echo "import socket; page = socket.socket().connect_ex((\"127.0.0.1\", 7680))" >"$(python3 -m site --user-site)/usercustomize.py"
        echo "open(\"/data/home/page\", \"a\").write(f\"{page} \")" >>"$(python3 -m site --user-site)/usercustomize.py"
        rm -f /data/home/page'
    docker network disconnect "$p" "$p-$name" # a start without network keeps them
    docker restart -t 30 "$p-$name" >/dev/null
    until_ok 90 t3_answers
    check "what agents left there runs only after the page has its port" 0 "$(as_t3 cut -d " " -f 1 /data/home/page)"
    check "packages stay after a restart, without network" yes \
        "$(t3_answers >/dev/null && as_t3 python3 -c 'import cowsay, six; print("yes")')"
    check "and cannot stand in for the app's programs" /usr/bin/git "$(as_t3 bash -lc 'command -v git')"
}

bad_package() {
    start
    until_ok 120 t3_answers
    check "T3 starts without a package that does not exist" yes "$(t3_answers >/dev/null && echo yes)"
}

# The commands under "Uninstall" in the documentation, run as in Home Assistant's SSH app,
# where /config is a link and the other apps' folder has one of two names.
clean_up() {
    start
    local volumes=(-v "$p-$name-config:/homeassistant" -v "$p-$name-share:/share")
    for folder in /app_configs /addon_configs; do
        docker start "$p-$name" >/dev/null
        until_ok 90 t3_answers
        until_ok 20 as_t3 ls /app_configs
        as_t3 sh -c 'echo x >/config/made; echo x >/app_configs/esphome/made; echo x >/share/made'
        docker stop -t 30 "$p-$name" >/dev/null
        sed -n '/^## Uninstall/,$p' t3rminal/DOCS.md | sed -n '/^```sh/,/^```$/p' | grep -v '^```' |
            docker run --rm -i "${volumes[@]}" -v "$p-$name-apps:$folder" alpine:3 sh -c "
                ln -s /homeassistant /config; cat >/clean; apk add -q acl attr >/dev/null
                setfacl -m u:1234:r $folder/esphome/lamp.yaml # another app's own entry
                sh /clean >/dev/null 2>&1
                getfacl -R -p /homeassistant /share $folder 2>/dev/null | grep -c 61000
                find /homeassistant /share $folder -user 61000 | wc -l
                getfattr -R -P -d -m - /homeassistant /share $folder 2>/dev/null | grep -c closed
                stat -c %a /homeassistant/configuration.yaml /homeassistant/.storage
                getfacl -c $folder/esphome/lamp.yaml | grep 1234" | xargs >"$logs/clean${folder#/}"
        check "the clean-up commands leave nothing, with the other apps in $folder" \
            "0 0 0 644 755 user:1234:r--" "$(cat "$logs/clean${folder#/}")"
    done
}

no_supervisor() {
    start
    until_ok 30 stopped
    check "the app stops" false "$(running)"
    check "and T3 never ran" 0 "$(docker logs "$p-$name" 2>&1 | grep -c 'service t3: starting')"
}

no_rules() {
    start "${1:-ro}"
    until_ok 30 stopped
    check "the app stops" false "$(running)"
    check "and T3 never ran" 0 "$(docker logs "$p-$name" 2>&1 | grep -c 'service t3: starting')"
}

no_app_rules() { apps=ro no_rules rw; }

cleanup
mkdir -p "$logs"
docker network create --subnet 172.30.32.0/23 $p >/dev/null || exit 1
all="default browser restarts slow_share takeover keeps restored open app_network no_address other_apps ha_cli core_mcp single_mcp no_name pip bad_package clean_up no_supervisor no_rules no_app_rules"
docker run --rm -v $p-sockets:/sockets --entrypoint bash t3rminal:test -c "cd /sockets && mkdir $all" || exit 1
docker run -d --name $p-supervisor --network $p --network-alias supervisor --ip 172.30.32.2 \
    -v $p-sockets:/sockets -v "$PWD:/repo:ro" --entrypoint /opt/ha-mcp/.venv/bin/python \
    t3rminal:test /repo/tests/stub_supervisor.py >/dev/null || exit 1
until_ok 60 sh -c "docker logs $p-supervisor | grep -q ready"

scenarios=${*:-$all}
for name in $scenarios; do $name >"$logs/$name" 2>&1 & done
wait
for name in $scenarios; do
    echo "== $name"
    cat "$logs/$name"
    if grep -q '^FAIL' "$logs/$name" || ! grep -q '^PASS' "$logs/$name"; then
        failed=1
        docker logs -t "$p-$name" 2>&1 | tail -n 40
    fi
done
exit "${failed:-0}"
