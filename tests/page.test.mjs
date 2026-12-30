import assert from 'node:assert/strict';
import { once } from 'node:events';
import { chmodSync, existsSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';

const { connectState, lastLine, parseSignIn, rulesState, T3 } = await import('/usr/lib/t3-app/page/t3.mjs');
const { createApp, isFromPage, isIngress } = await import('/usr/lib/t3-app/page/server.mjs');

const SIGN_IN = `T3 Connect

✓ Relay client ready · cloudflared 2026.12.2
Sign in to T3 Connect. Open on any device:
  https://accounts.t3.codes/device?user_code=ABCD-EFGH
Code: ABCD-EFGH
Waiting for approval. Expires in 10 min. Ctrl+C cancels.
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

/** Put a fake `t3`, `curl` and `s6-svc` first on PATH; `link` is the shell code that links. */
function fakeT3(link, status = 'echo \'{"desired": true}\'') {
    const folder = mkdtempSync('/tmp/page-');
    chmodSync(folder, 0o777); // commands run as t3
    writeFileSync(join(folder, 'curl'),
        `#!/bin/bash\n[ -e ${folder}/up ] && id -u >${folder}/user && echo '{"serverVersion":"1.2.3"}'\n`, { mode: 0o755 });
    writeFileSync(join(folder, 's6-svc'), `#!/bin/bash\necho "$*" >${folder}/restarted\n`, { mode: 0o755 });
    writeFileSync(join(folder, 't3'),
        `#!/bin/bash\ncase "$1 $2" in "connect link") ${link} ;; "connect status") ${status} ;;`
        + ` "project add") echo "$*" >>${folder}/added; [ ! -e ${folder}/exists ] || { echo "already exists" >&2; exit 1; } ;; esac\n`,
        { mode: 0o755 });
    writeFileSync(join(folder, 'link.txt'), SIGN_IN);
    process.env.PATH = `${folder}:${process.env.PATH}`;
    return folder;
}

test('the sign-in link and code are found, once both are there', () => {
    assert.deepEqual(parseSignIn(SIGN_IN),
        { url: 'https://accounts.t3.codes/device?user_code=ABCD-EFGH', code: 'ABCD-EFGH' });
    assert.deepEqual(parseSignIn('T3 Connect\n'), { url: null, code: null });
    assert.equal(parseSignIn(SIGN_IN.replace('accounts.t3.codes', 'accounts.t3.codes.example.com')).url, null);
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

test('a failed check does not turn "not linked" into something else', () => {
    const state = connectState({ state: 'checking' }, { desired: false }, 0);
    assert.equal(connectState(state, null, 500_000).state, 'not-linked');
});

test('file protection is reported as off when passes stop or fail', () => {
    assert.equal(rulesState(null, 0).ok, false);
    assert.equal(rulesState({ at: 100, errors: 0 }, 160_000).ok, true);
    assert.equal(rulesState({ at: 100, errors: 0 }, 400_000).ok, false);
    assert.equal(rulesState({ at: 100, errors: 1 }, 160_000).ok, false);
});

test('an error is shown without its stack', () => {
    assert.equal(lastLine('[1] ERROR: It broke.\n    at file:///x.mjs:1\n'), '[1] ERROR: It broke.');
});

test('linking shows the code, then restarts T3', async () => {
    const folder = fakeT3('cat "${0%/*}/link.txt"; while [ ! -e "${0%/*}/approved" ]; do sleep 0.02; done');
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
    fakeT3('cat "${0%/*}/link.txt"; exec sleep 5');
    t3.startLink();
    t3.startLink();
    await until(() => t3.link.phase === 'waiting');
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
        assert.equal(readFileSync(join(folder, 'user'), 'utf8'), '1000\n');
        assert.equal(readFileSync(join(folder, 'added'), 'utf8'), 'project add /config --title Home Assistant\n');
    }
});

test('only the ingress proxy may connect, and only the page may change things', async () => {
    assert.ok(isIngress('172.30.32.2') && isIngress('::ffff:172.30.32.2'));
    assert.ok(!isIngress('172.30.33.4') && !isIngress('127.0.0.1') && !isIngress(undefined));
    assert.ok(isFromPage({ 'x-t3rminal': '1', 'sec-fetch-site': 'same-origin' }));
    assert.ok(isFromPage({ 'x-t3rminal': '1' })); // plain HTTP
    assert.ok(!isFromPage({ 'x-t3rminal': '1', 'sec-fetch-site': 'same-site' }));
    assert.ok(!isFromPage({ 'sec-fetch-site': 'same-origin' }));

    let links = 0;
    const t3 = { startLink: () => links++, status: async () => { throw new Error('broken'); } };
    for (const [allow, path, options, status] of [
        [undefined, '/', {}, 'closed'],
        [() => true, '/', {}, 200],
        [() => true, '/page.js', {}, 200],
        [() => true, '/../server.mjs', {}, 404],
        [() => true, '/api/status', {}, 500],
        [() => true, '/api/connect', { method: 'POST' }, 403],
        [() => true, '/api/connect', { method: 'POST', headers: { 'X-T3rminal': '1' } }, 202],
        [() => true, '/api/connect', { method: 'DELETE' }, 405],
    ]) {
        const app = createApp(t3, allow && { allow }).listen(0, '127.0.0.1');
        await once(app, 'listening');
        const answer = await fetch(`http://127.0.0.1:${app.address().port}${path}`, options).catch(() => null);
        assert.equal(answer?.status ?? 'closed', status, `${options.method ?? 'GET'} ${path}`);
        assert.equal(answer?.headers.get('x-content-type-options') ?? 'nosniff', 'nosniff');
        app.close();
        app.closeAllConnections();
    }
    assert.equal(links, 1);
});
