import assert from 'node:assert/strict';
import { once } from 'node:events';
import { execFileSync } from 'node:child_process';
import {
    chmodSync, existsSync, mkdtempSync, readFileSync, renameSync, statSync, symlinkSync, writeFileSync,
} from 'node:fs';
import { connect } from 'node:net';
import { join } from 'node:path';
import { test } from 'node:test';

const { connectState, parseSignIn, parseVersion, problem, rulesState, T3 } = await import('/usr/lib/t3-app/page/t3.mjs');
const { closedFiles, parseCode, parseModules, qrCode, readAddress } = await import('/usr/lib/t3-app/page/pair.mjs');
const { createApp, isFromPage, isIngress, mayChange } = await import('/usr/lib/t3-app/page/server.mjs');

const SIGN_IN = `T3 Connect

✓ Relay client ready · cloudflared 2026.12.2
Sign in to T3 Connect. Open on any device:
  https://accounts.t3.codes/device?user_code=ABCD-EFGH
Code: ABCD-EFGH
Waiting for approval. Expires in 10 min. Ctrl+C cancels.
`;
// What T3 0.1.18 prints when it cannot reach its sign-in service.
const FAILURE = `T3 Connect

✓ Relay client ready · cloudflared 2026.12.2
[15:54:33.528] ERROR (#1): CloudCliAuthorizationError: Could not authorize the T3 Connect CLI.
    at file:///opt/t3/connect-CGuckbem.mjs:4:468
    at POST
    at cloud.cli.run_cloud_command (definition) (file:///opt/t3/connect-CGuckbem.mjs:10:1013) {
  [cause]: HttpClientError: Transport error (POST https://clerk.t3.codes/oauth/device_authorization)
      at catch (file:///opt/t3/NodeRuntime-BY5UYz8Q.mjs:230:6728) {
    [cause]: TypeError: fetch failed {
      [cause]: Error: getaddrinfo EAI_AGAIN clerk.t3.codes
    }
  }
}
`;
const REACHABLE = { desired: true, reachability: { status: 'reachable' } };
const UNREACHABLE = { desired: true, reachability: { status: 'unreachable', reason: 'No tunnel.', fix: 'Wait.' } };

const until = async (check) => {
    for (let i = 0; i < 250; i++) {
        if (check()) return;
        await new Promise((resolve) => setTimeout(resolve, 20));
    }
    assert.fail(`did not happen: ${check}`);
};

/** Whether a process is there and not just waiting to be collected. */
const alive = (pid) => {
    try {
        return !/^State:\s+Z/m.test(readFileSync(`/proc/${pid}/status`, 'utf8'));
    } catch {
        return false;
    }
};

/**
 * Put a fake `t3`, `curl` and `s6-svc` first on PATH; `link` is the shell code
 * that links. Each `t3` leaves its process ID in `pids` and its rights in `who`.
 */
function fakeT3(link, status = 'echo \'{"desired": true}\'') {
    const folder = mkdtempSync('/tmp/page-');
    chmodSync(folder, 0o777); // commands run as t3
    writeFileSync(join(folder, 'curl'),
        `#!/bin/bash\n[ -e ${folder}/up ] && id -u >${folder}/user && echo '{"serverVersion":"1.2.3"}'\n`, { mode: 0o755 });
    writeFileSync(join(folder, 's6-svc'), `#!/bin/bash\necho "$*" >${folder}/restarting\nmv ${folder}/restarting ${folder}/restarted\n`, { mode: 0o755 });
    writeFileSync(join(folder, 't3'),
        `#!/bin/bash\necho $$ >>${folder}/pids; { id -u; id -g; id -G; env; } >${folder}/who\ncase "$1 $2" in "connect link") ${link} ;; "connect status") ${status} ;;`
        + ` "auth pairing") echo "$*" >>${folder}/asked; cat ${folder}/code.json ;;`
        + ` "project add") echo "$*" >>${folder}/added; [ ! -e ${folder}/exists ] || { echo "already exists" >&2; exit 1; } ;; esac\n`,
        { mode: 0o755 });
    writeFileSync(join(folder, 'link.txt'), SIGN_IN);
    process.env.PATH = `${folder}:${process.env.PATH}`;
    return folder;
}

test('the sign-in link and code are found, once both are there and belong together', () => {
    assert.deepEqual(parseSignIn(SIGN_IN),
        { url: 'https://accounts.t3.codes/device?user_code=ABCD-EFGH', code: 'ABCD-EFGH' });
    for (const output of [
        'T3 Connect\n',
        SIGN_IN.slice(0, SIGN_IN.indexOf('Code:')),
        SIGN_IN.replace('accounts.t3.codes', 'accounts.t3.codes.example.com'),
        SIGN_IN.replace('Code: ABCD-EFGH', 'Code: WXYZ-EFGH'),
        SIGN_IN.replace('/device?', '/oauth/authorize?client_id=other&'),
    ]) assert.equal(parseSignIn(output), null, output);
});

test('versions are found, and nothing an agent prints takes long', () => {
    assert.equal(parseVersion('codex-cli 0.180.0\n'), '0.180.0');
    assert.equal(parseVersion('2.1.352 (Claude Code)\n'), '2.1.352');
    const start = Date.now();
    for (const text of ['1'.repeat(1e6), '1.'.repeat(5e5), ' '.repeat(1e6), '[1] ERROR (#1): '.repeat(6e4)]) {
        parseVersion(text);
        problem(text);
        parseSignIn(text);
    }
    assert.ok(Date.now() - start < 1000);
});

test('T3 Connect is offline only after failing for a minute', () => {
    let state = connectState({ state: 'checking' }, UNREACHABLE, 0);
    assert.equal(state.state, 'connecting');
    state = connectState(state, REACHABLE, 25_000);
    assert.equal(state.state, 'connected');
    state = connectState(state, UNREACHABLE, 30_000);
    assert.equal(state.state, 'connected');
    state = connectState(state, null, 89_999);
    assert.equal(state.state, 'connected');
    state = connectState(state, UNREACHABLE, 90_000);
    assert.deepEqual([state.state, state.reason, state.fix], ['offline', 'No tunnel.', 'Wait.']);
    assert.equal(connectState(state, REACHABLE, 95_000).state, 'connected');
});

test('T3 Connect is connecting only if T3 says that it is linked', () => {
    const state = connectState({ state: 'checking' }, null, 0);
    assert.equal(state.state, 'checking');
    assert.equal(connectState(state, { desired: false }, 10_000).state, 'not-linked');
    assert.equal(connectState(state, null, 60_000).state, 'offline');
});

test('what was found long ago is not shown as if it were true now', async (t) => {
    let now = 1e6;
    t.mock.method(performance, 'now', () => now);
    t.mock.timers.enable({ apis: ['Date'], now: 1e12 });
    fakeT3('', 'echo \'{"desired": true, "reachability": {"status": "reachable"}}\'');
    const t3 = new T3();
    t3.link = { phase: 'failed', message: 'It broke.' };
    await t3.checkConnect();
    assert.equal(t3.connect.state, 'connected');
    assert.equal(t3.link.phase, 'idle'); // it works, so that is over
    fakeT3('', 'exit 1');
    t.mock.timers.setTime(1e11); // the clock being set changes nothing
    now += 9000;
    await t3.checkConnect();
    assert.equal(t3.connect.failingSince, undefined);
    now += 2000;
    await t3.checkConnect();
    assert.deepEqual(t3.connect, { state: 'connected', failingSince: now });
    now += 31_000;
    await t3.checkConnect();
    assert.deepEqual(t3.connect, { state: 'checking', failingSince: now });
});

test('a check that began before linking does not undo it', async () => {
    const folder = fakeT3('echo "✓ Authorized"', `until [ -e "\${0%/*}/go" ]; do sleep 0.02; done; echo '{"desired": false}'`);
    const t3 = new T3();
    const check = t3.checkConnect();
    t3.checkConnect(); // one at a time
    t3.startLink();
    await until(() => t3.connect.state === 'connecting');
    writeFileSync(join(folder, 'go'), '');
    await check;
    assert.equal(t3.connect.state, 'connecting');
    assert.equal(readFileSync(join(folder, 'pids'), 'utf8').trim().split('\n').length, 2);
});

test('a failed check does not turn "not linked" into something else', () => {
    const state = connectState({ state: 'checking' }, { desired: false }, 0);
    assert.equal(connectState(state, null, 500_000).state, 'not-linked');
});

test('file protection is reported as off when passes stop or fail', () => {
    assert.equal(rulesState(null, 0).ok, false);
    assert.equal(rulesState({ at: 100, errors: 0 }, 160_000).ok, true);
    assert.equal(rulesState({ at: 100, errors: 0 }, 400_000).ok, false);
    assert.equal(rulesState({ at: 100, errors: 1 }, 160_000).ok, false);
    assert.equal(rulesState({ at: 100, errors: 0 }, 50_000).ok, false); // the clock was set back
});

test('an error is shown without its stack and causes', () => {
    assert.equal(problem(FAILURE), 'Could not authorize the T3 Connect CLI.');
    assert.equal(problem(FAILURE.replace('CloudCliAuthorizationError', 'CloudCliAuthorizationTimeoutError')), 'The code expired.');
    assert.equal(problem('[1:2] ERROR (#4): It broke. {\n  a: 1\n}\n'), 'It broke.');
    assert.equal(problem('Something\nIt broke.\n'), 'It broke.');
    assert.equal(problem(''), '');
});

test('commands run as t3 and get nothing of what this program has', async () => {
    process.env.SUPERVISOR_TOKEN = 'secret';
    for (const start of [(t3) => t3.startLink(), (t3) => t3.checkConnect()]) {
        const folder = fakeT3('');
        start(new T3());
        await until(() => existsSync(join(folder, 'who')) && /^HOME/m.test(readFileSync(join(folder, 'who'), 'utf8')));
        const [user, group, groups, ...env] = readFileSync(join(folder, 'who'), 'utf8').trim().split('\n');
        assert.deepEqual([user, group, groups], ['61000', '61000', '61000']);
        assert.deepEqual(env.map((line) => line.split('=')[0]).sort(), ['HOME', 'PATH', 'PWD', 'SHLVL', 'T3CODE_HOME', '_']);
    }
    delete process.env.SUPERVISOR_TOKEN;
});

test('linking shows the code, then restarts T3', async () => {
    const folder = fakeT3(
        'cat "${0%/*}/link.txt"; while [ ! -e "${0%/*}/approved" ]; do sleep 0.02; done; echo "✓ Authorized"', 'exit 1');
    const t3 = new T3();
    t3.startLink();
    await until(() => t3.link.phase === 'waiting');
    assert.equal(t3.link.code, 'ABCD-EFGH');
    writeFileSync(join(folder, 'approved'), '');
    await until(() => existsSync(join(folder, 'restarted')));
    assert.equal(readFileSync(join(folder, 'restarted'), 'utf8'), '-t /run/service/t3\n');
    assert.equal(t3.link.phase, 'idle');
    assert.equal(t3.connect.state, 'connecting');
});

test('a failed link shows why, and can be started over', async () => {
    fakeT3('echo "Could not reach T3 Connect." >&2; exit 1');
    const t3 = new T3();
    t3.startLink();
    await until(() => t3.link.phase === 'failed');
    assert.equal(t3.link.message, 'Could not reach T3 Connect.');
});

test('starting over ends the attempt before, even one that an agent stopped', async () => {
    const folder = fakeT3('trap "" TERM; cat "${0%/*}/link.txt"; kill -STOP $$; sleep 5');
    const pids = () => readFileSync(join(folder, 'pids'), 'utf8').trim().split('\n');
    const t3 = new T3();
    t3.startLink();
    await until(() => t3.link.phase === 'waiting');
    t3.startLink();
    assert.equal(t3.link.phase, 'starting');
    await until(() => pids().length === 2 && !alive(pids()[0]));
    await until(() => t3.link.phase === 'waiting');
    await new Promise((resolve) => setTimeout(resolve, 600)); // the end of the first changes nothing
    assert.equal(t3.link.phase, 'waiting');
    process.kill(pids()[1], 'SIGKILL');
});

test('an attempt ends in time, whatever became of its program', async () => {
    for (const [link, message] of [
        ['cat "${0%/*}/link.txt"; kill -STOP $$', 'The code expired.'],
        ['sleep 5 & echo "It broke."; exit 1', 'It broke.'], // which keeps the output open
        ['echo "Not now."; exit 0', 'Not now.'], // and no "Authorized"
        ['echo "All is well."; kill -STOP $$', 'T3 Code gave no sign-in code in time.'],
        ['cat "${0%/*}/link.txt"; kill -KILL $$', 'The sign-in stopped before it finished.'],
        ['exit 1', 'The sign-in stopped before it finished.'],
    ]) {
        const folder = fakeT3(link);
        const t3 = new T3({ codeTimeout: 800, linkTimeout: 1000 });
        const start = Date.now();
        t3.startLink();
        await until(() => t3.link.phase === 'failed');
        assert.ok(Date.now() - start < 3000);
        assert.equal(t3.link.message, message);
        assert.ok(!existsSync(join(folder, 'restarted')));
    }
});

test('a T3 Code that does not answer holds up nobody', async () => {
    const folder = fakeT3('');
    writeFileSync(join(folder, 'curl'), `#!/bin/bash\necho >>${folder}/asked\nkill -STOP $$\n`, { mode: 0o755 });
    const t3 = new T3();
    const start = Date.now();
    const answers = await Promise.all([t3.status(), t3.status(), t3.version()]);
    assert.ok(Date.now() - start < 4000);
    assert.equal(answers[0].versions.t3, null);
    assert.equal(readFileSync(join(folder, 'asked'), 'utf8'), '\n'); // once for all three
    assert.equal(await t3.version(), null); // and again after that
    assert.equal(readFileSync(join(folder, 'asked'), 'utf8'), '\n\n');
});

test('/config is added once, and a project that is already there counts', async () => {
    for (const exists of [false, true]) {
        const folder = fakeT3('');
        if (exists) writeFileSync(join(folder, 'exists'), '');
        const firstRun = join(folder, 'done');
        assert.equal(await new T3({ firstRun }).firstRun(), false); // T3 is not up
        assert.equal(existsSync(firstRun), false);
        writeFileSync(join(folder, 'up'), '');
        assert.equal(await new T3({ firstRun }).firstRun(), true);
        assert.equal(await new T3({ firstRun }).firstRun(), true);
        assert.equal(readFileSync(join(folder, 'user'), 'utf8'), '61000\n');
        assert.equal(readFileSync(join(folder, 'added'), 'utf8'), 'project add /config --title Home Assistant\n');
    }
});

const PAIRING = {
    id: 'x', credential: 'ABCDEFGH1234', label: 'Sidebar page', scopes: ['access:write'],
    pairUrl: 'https://evil.example/pair#token=ABCDEFGH1234',
};

test('the address is taken only if it is one', () => {
    const folder = mkdtempSync('/tmp/address-');
    const read = (text) => {
        writeFileSync(join(folder, 'address'), text);
        return readAddress(join(folder, 'address'));
    };
    assert.deepEqual(read('https://t3.example.ts.net\n'), { state: 'ok', url: 'https://t3.example.ts.net' });
    assert.deepEqual(read('http://192.0.2.7:3773\n'), { state: 'ok', url: 'http://192.0.2.7:3773' });
    assert.deepEqual(read('https://t3.example.com/\n'), { state: 'ok', url: 'https://t3.example.com' });
    assert.deepEqual(read('missing\n'), { state: 'missing' });
    assert.deepEqual(read('\n'), { state: 'off' });
    for (const bad of ['javascript:alert(1)', 'ftp://x', 'https://a:b@x', 'https://x/path', 'https://x/?a', 'x']) {
        assert.deepEqual(read(bad), { state: 'missing' }, bad);
    }
    assert.deepEqual(readAddress(join(folder, 'nothing')), { state: 'off' });
});

test('a code is taken only if it is one', () => {
    assert.equal(parseCode(JSON.stringify(PAIRING)), 'ABCDEFGH1234');
    for (const credential of ['', 'abc', 'A B', 'ABCDEFGH1234#x', 'https://evil', 7, null, ['ABCDEFGH1234']]) {
        assert.equal(parseCode(JSON.stringify({ ...PAIRING, credential })), null);
    }
    for (const output of ['', '{', 'null', '[]']) assert.equal(parseCode(output), null);
});

test('the QR code holds the link', async () => {
    const link = 'https://t3.example.ts.net/pair#token=ABCDEFGH1234';
    const rows = await qrCode(link);
    assert.ok(rows.length >= 21 && rows.every((row) => row.length === rows.length && /^[01]+$/.test(row)));
    // The square in each of three corners, and never in the fourth.
    const corner = (x, y) => rows.slice(y, y + 7).map((row) => row.slice(x, x + 7)).join('\n');
    const square = '1111111\n1000001\n1011101\n1011101\n1011101\n1000001\n1111111';
    const end = rows.length - 7;
    assert.deepEqual([corner(0, 0), corner(end, 0), corner(0, end)], [square, square, square]);
    assert.notEqual(corner(end, end), square);
    assert.notDeepEqual(await qrCode(`${link}5`), rows);
    for (const bad of ['', 'x', '##\n', '##  \n##\n', '## \n## \n']) assert.equal(parseModules(bad), null);
    assert.equal(parseModules(`${'##'.repeat(22)}\n`.repeat(21)), null); // not square
});

test('pairing gives a link to the own address, whatever the command says', async () => {
    const folder = fakeT3(':');
    writeFileSync(join(folder, 'address'), 'https://t3.example.ts.net');
    writeFileSync(join(folder, 'code.json'), JSON.stringify(PAIRING));
    const t3 = new T3({ address: join(folder, 'address') });
    const logged = [];
    const { log, error } = console;
    console.log = console.error = (...text) => logged.push(text.join(' '));
    try {
        const { qr, ...rest } = await t3.pair();
        assert.deepEqual(rest, {
            link: 'https://t3.example.ts.net/pair#token=ABCDEFGH1234', code: 'ABCDEFGH1234', seconds: 300,
            app: 't3code://pair?pairingUrl=https%3A%2F%2Ft3.example.ts.net%2Fpair%23token%3DABCDEFGH1234',
        });
        assert.ok(qr.length >= 21);
        assert.match(readFileSync(join(folder, 'asked'), 'utf8'), /^auth pairing create --ttl 5m --label Sidebar page --json\n$/);
        assert.doesNotMatch(JSON.stringify(await t3.status()), /ABCDEFGH1234/);
        writeFileSync(join(folder, 'code.json'), 'no');
        await assert.rejects(t3.pair(), /gave no code/);
        writeFileSync(join(folder, 'address'), 'missing');
        await assert.rejects(t3.pair(), /address/);
    } finally {
        Object.assign(console, { log, error });
    }
    assert.deepEqual(logged, []);
});

test('each closed file comes with a command that finds it by its number', () => {
    const report = {
        closed: [
            { path: 'lights.yaml', folder: false, inode: 12 },
            { path: 'my folder', folder: true, inode: 13 },
            { path: "it's; rm -rf $(x) `y`.yaml", folder: false, inode: 14 },
            { path: 'two\nlines.yaml', folder: false, inode: 15 },
            { path: 'not text \udcff, \u202eturned, \u00a0wide.yaml', folder: false, inode: 16 },
            { path: 'packages/a*[b]?\\.yaml', folder: false, inode: 17 },
            { path: 'x.yaml', folder: false, inode: '1; rm -rf /' },
        ],
        closed_count: 9, private: 80,
    };
    const command = (inode, name, type = 'f', rights = 'g+r') =>
        `find /config/ -xdev -type ${type} -inum ${inode} -name '${name}' -exec chmod ${rights} {} \\;`;
    assert.deepEqual(closedFiles(report), {
        entries: [
            { path: '/config/lights.yaml', command: command(12, 'lights.yaml') },
            { path: '/config/my folder', command: command(13, 'my folder', 'd', 'g+rx') },
            { path: "/config/it's; rm -rf $(x) `y`.yaml", command: command(14, "it'\\''s; rm -rf $(x) `y`.yaml") },
            { path: '/config/two?lines.yaml', command: command(15, 'two*lines.yaml') },
            { path: '/config/not text ?, ?turned, ?wide.yaml', command: command(16, 'not text *, *turned, *wide.yaml') },
            { path: '/config/packages/a*[b]?\\.yaml', command: command(17, 'a\\*\\[b\\]\\?\\\\.yaml') },
        ],
        more: 3, others: 71,
    });
    assert.deepEqual(closedFiles(null), { entries: [], more: 0, others: 0 });
    assert.deepEqual(closedFiles({ private: 2 }), { entries: [], more: 0, others: 2 });
});

test('the command opens the file that was listed, and nothing that took its place', () => {
    const folder = mkdtempSync('/tmp/swap-');
    for (const name of ['heating.yaml', "it's a*[b]?\\ $(x)\n\u202e.yaml"]) {
        const [listed, key, moved] = [name, 'key', 'moved.yaml'].map((part) => join(folder, part));
        for (const path of [listed, key]) writeFileSync(path, 'x', { mode: 0o600 });
        const report = { closed: [{ path: name, folder: false, inode: statSync(listed).ino }] };
        const { command } = closedFiles(report).entries[0];
        const open = () => execFileSync('sh', ['-c', command.replace('/config/', `${folder}/`)]);
        const modes = (...paths) => paths.map((path) => (statSync(path).mode & 0o777).toString(8));
        renameSync(listed, moved);
        symlinkSync(key, listed);
        open();
        assert.deepEqual(modes(key, moved), ['600', '600'], name);
        renameSync(moved, listed);
        open();
        assert.deepEqual(modes(key, listed), ['600', '640'], name);
    }
});

test('on a slow machine, each attempt to add /config waits for the one before', async () => {
    const folder = fakeT3(':');
    writeFileSync(join(folder, 'up'), '');
    const slow = readFileSync(join(folder, 't3'), 'utf8').replace('"project add") ', '"project add") sleep 0.4; ');
    writeFileSync(join(folder, 't3'), slow);
    const t3 = new T3({ firstRun: join(folder, 'done') });
    t3.addConfig(30);
    await until(() => existsSync(join(folder, 'done')));
    await new Promise((resolve) => setTimeout(resolve, 600));
    assert.equal(readFileSync(join(folder, 'added'), 'utf8').trim().split('\n').length, 1);
});

test('only the ingress proxy may connect, and only the page may change things', async () => {
    assert.ok(isIngress('172.30.32.2') && isIngress('::ffff:172.30.32.2'));
    assert.ok(!isIngress('172.30.33.4') && !isIngress('127.0.0.1') && !isIngress(undefined));
    assert.ok(isFromPage({ 'x-t3rminal': '1', 'sec-fetch-site': 'same-origin' }));
    assert.ok(isFromPage({ 'x-t3rminal': '1' })); // plain HTTP
    assert.ok(!isFromPage({ 'x-t3rminal': '1', 'sec-fetch-site': 'same-site' }));
    assert.ok(!isFromPage({ 'sec-fetch-site': 'same-origin' }));

    // Supervisor lets only administrators in. Older versions do not say who it is.
    assert.ok(mayChange({}) && mayChange({ 'x-remote-user-groups': 'system-users,system-admin' }));
    assert.ok(!mayChange({ 'x-remote-user-groups': 'system-users' }) && !mayChange({ 'x-remote-user-groups': '' }));
    assert.ok(!mayChange({ 'x-remote-user-groups': 'not-system-admin' }));

    let links = 0;
    let codes = 0;
    const t3 = { startLink: () => links++, pair: async () => ({ code: ++codes }), status: async () => { throw new Error('broken'); } };
    for (const [allow, path, options, status] of [
        [undefined, '/', {}, 'closed'],
        [undefined, '/api/connect', { method: 'POST', headers: { 'X-T3rminal': '1' } }, 'closed'],
        [() => true, '/', {}, 200],
        [() => true, '/page.js', {}, 200],
        [() => true, '/../server.mjs', {}, 404],
        [() => true, '/api/status', {}, 500],
        [() => true, '/api/connect', { method: 'POST' }, 403],
        [() => true, '/api/connect', { method: 'POST', headers: { 'X-T3rminal': '1' } }, 202],
        [() => true, '/api/connect', { method: 'DELETE' }, 405],
        [undefined, '/api/pair', { method: 'POST', headers: { 'X-T3rminal': '1' } }, 'closed'],
        [() => true, '/api/pair', { method: 'POST' }, 403],
        [() => true, '/api/pair', {}, 404],
        [() => true, '/api/pair', { method: 'POST',
            headers: { 'X-T3rminal': '1', 'X-Remote-User-Groups': 'system-users' } }, 403],
        [() => true, '/api/pair', { method: 'POST', headers: { 'X-T3rminal': '1' } }, 200],
    ]) {
        const app = createApp(t3, allow && { allow }).listen(0, '127.0.0.1');
        await once(app, 'listening');
        const answer = await fetch(`http://127.0.0.1:${app.address().port}${path}`, options).catch(() => null);
        assert.equal(answer?.status ?? 'closed', status, `${options.method ?? 'GET'} ${path}`);
        if (answer) {
            assert.equal(answer.headers.get('x-content-type-options'), 'nosniff');
            assert.equal(answer.headers.get('content-security-policy'),
                "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'self'");
        }
        app.close();
        app.closeAllConnections();
    }
    assert.equal(links, 1);
    assert.equal(codes, 1);

    // Nothing that others send may be read, however fast it comes.
    const app = createApp(t3).listen(0, '127.0.0.1');
    await once(app, 'listening');
    await Promise.all(Array.from({ length: 50 }, async () => {
        const socket = connect(app.address().port, '127.0.0.1');
        socket.on('error', () => {});
        socket.write('POST /api/connect HTTP/1.1\r\nHost: x\r\nX-T3rminal: 1\r\nContent-Length: 0\r\n\r\n');
        await new Promise((resolve) => socket.on('close', resolve));
    }));
    app.close();
    assert.equal(links, 1);
});
