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

const $ = (id) => document.getElementById(id);

function show(id, text) {
    const shown = Boolean(text);
    if ($(id).textContent !== (text || '')) $(id).textContent = text || '';
    $(id).hidden = !shown;
}

function render({ versions, connect, link, rules }) {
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

refresh();
setInterval(refresh, 3000);
