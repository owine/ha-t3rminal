'use strict';

const CONNECT = {
    'checking': 'Checking…',
    'not-linked': 'Not connected',
    'connecting': 'Connecting… This can take a minute.',
    'connected': 'Connected',
    'offline': 'Offline',
};

const PATIENCE_MS = 10_000;
let refreshing = false;
let pairing = false;

const $ = (id) => document.getElementById(id);

function show(id, text) {
    const shown = Boolean(text);
    if ($(id).textContent !== (text || '')) $(id).textContent = text || '';
    $(id).hidden = !shown;
}

const count = (number, one, many) => `${number} ${number === 1 ? one : many}`;

/** Draw rows of 0 and 1, with the empty border that scanners need. */
function drawCode(rows) {
    const size = (rows?.length ?? 0) + 8;
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    path.setAttribute('d', (rows ?? []).flatMap((row, y) =>
        [...row].map((square, x) => (square === '1' ? `M${x + 4} ${y + 4}h1v1h-1z` : ''))).join(''));
    $('qr').setAttribute('viewBox', `0 0 ${size} ${size}`);
    $('qr').replaceChildren(path);
    $('qr').style.display = rows ? '' : 'none';
    $('scan').hidden = !rows;
    $('no-scan').hidden = Boolean(rows);
}

let codeEnds = null; // performance.now() of that moment

function hideCode() {
    codeEnds = null;
    $('code').hidden = true;
    $('pair-link').textContent = $('pair-code').textContent = '';
    for (const link of document.querySelectorAll('.pair-here, #pair-app')) link.removeAttribute('href');
    drawCode(null);
    $('copy-button').textContent = 'Copy link';
    $('pair-button').textContent = 'Pair a device';
}

function countDown() {
    if (codeEnds === null) return;
    const left = Math.ceil((codeEnds - performance.now()) / 1000);
    if (left <= 0) {
        $('pair-status').textContent = 'The code expired.';
        return hideCode();
    }
    $('left').textContent = left > 60 ? count(Math.ceil(left / 60), 'minute', 'minutes') : count(left, 'second', 'seconds');
}

function renderClosed({ entries, more, others }) {
    const list = entries.map(({ path, command }) => {
        const item = document.createElement('li');
        const name = document.createElement('div');
        name.textContent = path;
        name.className = 'name';
        const code = document.createElement('code');
        code.textContent = command;
        item.append(name, code);
        return item;
    });
    // Only when something changed, or a selected command would lose its selection.
    const text = JSON.stringify(entries);
    if ($('closed-list').dataset.shown !== text) {
        $('closed-list').replaceChildren(...list);
        $('closed-list').dataset.shown = text;
    }
    $('closed-some').hidden = !entries.length;
    show('closed-none', !entries.length && 'No YAML file or folder is closed to them by its permissions.');
    show('closed-more', more && `There are ${more} more.`);
    show('closed-others', others && `${count(others, 'other private file or folder stays', 'other private files and folders stay')}
        closed too, such as keys and caches.`.replace(/\s+/g, ' '));
}

function render({ versions, connect, link, rules, address, closed }) {
    $('pair').hidden = address.state === 'off';
    $('pair-missing').hidden = address.state !== 'missing';
    $('pair-ready').hidden = address.state !== 'ok';
    if (address.state === 'ok') {
        $('open').href = $('open').textContent = address.url;
        $('plain').hidden = address.url.startsWith('https:');
    }
    $('pair-button').disabled = pairing || !versions.t3;
    if (rules.seconds !== null) renderClosed(closed);
    show('closed-old', rules.seconds !== null && !rules.ok && 'File protection has a problem, so this list may be incomplete.');
    $('t3').textContent = versions.t3 ? `Running, version ${versions.t3}` : 'Not running yet';
    $('claude').textContent = versions.claude ?? 'Unknown version';
    $('codex').textContent = versions.codex ?? 'Unknown version';
    $('connect').textContent = CONNECT[connect.state];
    $('rules').textContent = rules.ok ? 'On' : 'Not working. See the app log.';
    show('problem', connect.state === 'offline' && [connect.reason, connect.fix].filter(Boolean).join(' '));

    const busy = link.phase === 'starting' || link.phase === 'waiting';
    $('link').hidden = !busy && link.phase !== 'failed' && !['not-linked', 'offline'].includes(connect.state);
    $('sign-in').hidden = link.phase !== 'waiting';
    if (link.phase === 'waiting') {
        $('sign-in-url').href = link.url;
        $('sign-in-code').textContent = link.code;
    }
    show('link-error', link.phase === 'failed' && `Could not connect. ${link.message}`);
    $('link-button').disabled = link.phase === 'starting';
    $('link-button').textContent =
        link.phase === 'waiting' ? 'Get a new code' : link.phase === 'failed' ? 'Try again' : 'Connect';
}

async function refresh() {
    if (refreshing) return; // or slow answers would pile up
    refreshing = true;
    try {
        const answer = await fetch('api/status', { signal: AbortSignal.timeout(PATIENCE_MS) });
        if (!answer.ok) throw new Error();
        render(await answer.json());
    } catch {
        for (const id of ['t3', 'connect', 'rules']) $(id).textContent = 'Unknown';
        show('problem', 'This page cannot reach the app. Reload it, or check that the app is running.');
    }
    refreshing = false;
}

$('link-button').addEventListener('click', async () => {
    $('link-button').disabled = true;
    const signal = AbortSignal.timeout(PATIENCE_MS);
    await fetch('api/connect', { method: 'POST', headers: { 'X-T3rminal': '1' }, signal }).catch(() => {});
    refresh();
});

$('pair-button').addEventListener('click', async () => {
    pairing = $('pair-button').disabled = true;
    hideCode();
    show('pair-error', '');
    $('pair-status').textContent = 'Making a code…';
    const asked = performance.now();
    try {
        const signal = AbortSignal.timeout(40_000); // T3's command may take 30 s
        const answer = await fetch('api/pair', { method: 'POST', headers: { 'X-T3rminal': '1' }, signal });
        const { error, link, app, code, seconds, qr } = await answer.json();
        if (!answer.ok) throw new Error(error);
        $('pair-link').textContent = link;
        for (const here of document.querySelectorAll('.pair-here')) here.href = link;
        $('pair-app').href = app;
        $('pair-code').textContent = code;
        drawCode(qr);
        codeEnds = asked + seconds * 1000;
        countDown();
        $('code').hidden = false;
        $('code').focus({ preventScroll: true }); // the button lost it when it was disabled
        $('pair-status').textContent = 'The code is ready.';
        $('pair-button').textContent = 'Get a new code';
    } catch (error) {
        $('pair-status').textContent = '';
        show('pair-error', `Could not make a code. ${error.name === 'Error' ? error.message : 'The app did not answer.'}`);
    }
    pairing = $('pair-button').disabled = false;
});

$('copy-button').addEventListener('click', async () => {
    const link = $('pair-link').textContent;
    const current = () => $('pair-link').textContent === link; // or there is a new code by now
    let copied = true;
    try {
        await navigator.clipboard.writeText(link);
    } catch { // over plain HTTP there is none, and a browser can refuse
        if (!current()) return;
        getSelection().selectAllChildren($('pair-link'));
        copied = document.execCommand('copy');
    }
    if (!current()) return;
    $('pair-status').textContent = copied ? 'Link copied.' : 'The link is selected. Copy it from there.';
    $('copy-button').textContent = copied ? 'Copied' : 'Copy the selected link';
});

hideCode();
setInterval(countDown, 1000);
refresh();
setInterval(refresh, 3000);
