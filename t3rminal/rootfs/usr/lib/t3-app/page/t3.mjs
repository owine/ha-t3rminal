// Talks to T3 through its own commands. This program is root, so that agents
// cannot replace the page. The commands run as t3, and agents can influence
// what they print: treat it as untrusted, and never follow a path from it.
import { execFile, spawn } from 'node:child_process';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';

const PATHS = {
    rules: '/run/t3-app/rules.json',
    firstRun: '/data/t3-app/first-run-done',
};
const CHECK_EVERY_MS = 10_000;
const OFFLINE_AFTER_MS = 60_000;
const LINK_TIMEOUT_MS = 11 * 60_000; // T3's sign-in codes last 10 minutes

const T3_URL = 'http://127.0.0.1:3773/.well-known/t3/environment';
const MAX_OUTPUT = 1024 * 1024;

/** How to run a command as t3. */
function asT3() {
    const env = { PATH: process.env.PATH, HOME: '/data/home', T3CODE_HOME: '/data/t3' };
    return { uid: 1000, gid: 1000, cwd: '/', env };
}

/** Run a command as t3. Resolves, never rejects. */
export function run(file, args, timeout = 30_000) {
    return new Promise((resolve) => {
        execFile(file, args, { ...asT3(), timeout, maxBuffer: MAX_OUTPUT, killSignal: 'SIGKILL' }, (error, stdout, stderr) =>
            resolve({ ok: !error, stdout, stderr }));
    });
}

/** The last line of a command's output that says something, for the user. */
export function lastLine(text) {
    return text.trim().split('\n').map((line) => line.trim())
        .filter((line) => line && !line.startsWith('at ')).pop() ?? '';
}

/** The sign-in link, only if it is T3's, and code that `t3 connect link --headless` prints. */
export function parseSignIn(output) {
    return {
        url: output.match(/^ *(https:\/\/accounts\.t3\.codes\/\S*)$/m)?.[1] ?? null,
        code: output.match(/^Code: ([A-Z0-9-]+)$/m)?.[1] ?? null,
    };
}

/**
 * T3 Connect's state for the page, from `t3 connect status --json` and the
 * state before. T3 needs about 25 seconds to connect after a restart, and one
 * check can fail by itself, so it is offline only after failing for a minute.
 */
export function connectState(before, status, now) {
    if (!status && before.state === 'not-linked') return before;
    if (status && !status.desired) return { state: 'not-linked' };
    if (status?.reachability?.status === 'reachable') return { state: 'connected' };
    const failingSince = before.failingSince ?? now;
    if (now - failingSince >= OFFLINE_AFTER_MS) {
        const { reason, fix } = status?.reachability ?? {};
        return { state: 'offline', failingSince, reason: reason ?? 'T3 Code did not answer.', fix };
    }
    return { state: before.state === 'connected' ? 'connected' : 'connecting', failingSince };
}

/** How the file rules are doing, from the last full pass. */
export function rulesState(report, now) {
    const seconds = report ? Math.round(now / 1000 - report.at) : null;
    return { ok: seconds !== null && seconds < 180 && report.errors === 0, seconds };
}

export class T3 {
    versions = {};
    connect = { state: 'checking' };
    link = { phase: 'idle' };
    #checking = false;
    #checkedAt = 0;
    #child = null;

    constructor(paths = {}) {
        this.paths = { ...PATHS, ...paths };
    }

    async start() {
        for (const name of ['claude', 'codex']) {
            const { ok, stdout } = await run(name, ['--version']);
            this.versions[name] = ok ? stdout.match(/\d+\.\d+\.\d+\S*/)?.[0] ?? null : null;
        }
    }

    /** T3's version if it answers, else null. */
    async version() {
        const { stdout } = await run('curl', ['-fsS', '--max-time', '2', T3_URL]);
        return stdout.match(/"serverVersion":"([\w.-]{1,40})"/)?.[1] ?? null;
    }

    /** Add /config as a project, once ever, so that removing it in T3 sticks. */
    async firstRun() {
        if (existsSync(this.paths.firstRun)) return true;
        if (!(await this.version())) return false;
        const { ok, stdout, stderr } = await run('t3', ['project', 'add', '/config', '--title', 'Home Assistant']);
        if (!ok && !/already exists/.test(stdout + stderr)) {
            console.error(`page: could not add /config to T3 Code: ${lastLine(stderr || stdout)}`);
            return false;
        }
        try {
            writeFileSync(this.paths.firstRun, '');
        } catch (error) { // a full disk, say: not worth stopping the page for
            console.error(`page: ${error.message}`);
        }
        return true;
    }

    /** Start a check of T3 Connect, unless one is running. It can take half a minute. */
    async checkConnect() {
        if (this.#checking || Date.now() - this.#checkedAt < CHECK_EVERY_MS) return;
        this.#checking = true;
        const { ok, stdout } = await run('t3', ['connect', 'status', '--json'], 90_000);
        let status = null;
        try {
            if (ok) status = JSON.parse(stdout);
        } catch { /* keep the state before */ }
        this.connect = connectState(this.connect, status, Date.now());
        this.#checkedAt = Date.now();
        this.#checking = false;
    }

    /** Start linking T3 Connect. A link already being made starts over. */
    startLink() {
        this.#child?.kill();
        const child = spawn('t3', ['connect', 'link', '--headless'], {
            ...asT3(), stdio: ['ignore', 'pipe', 'pipe'], timeout: LINK_TIMEOUT_MS,
        });
        this.#child = child;
        this.link = { phase: 'starting' };
        let output = '';
        const read = (data) => {
            output = (output + data).slice(0, MAX_OUTPUT);
            const signIn = parseSignIn(output);
            if (this.#child === child && signIn.url && signIn.code) this.link = { phase: 'waiting', ...signIn };
        };
        child.stdout.on('data', read);
        child.stderr.on('data', read);
        child.on('error', (error) => { output += error.message; });
        child.on('close', async (code) => {
            if (this.#child !== child) return;
            this.#child = null;
            const { stdout } = await run('t3', ['connect', 'status', '--json'], 90_000);
            if (this.#child) return; // started over meanwhile
            if (code === 0 && /"desired": true/.test(stdout)) {
                this.link = { phase: 'idle' };
                this.connect = { state: 'connecting', failingSince: Date.now() };
                this.restart();
            } else {
                const expired = parseSignIn(output).code && code === null;
                this.link = { phase: 'failed', message: expired ? 'The code expired.' : lastLine(output) };
            }
        });
    }

    /** Stop T3; s6 starts it again. It reads a new T3 Connect link only then. */
    restart() {
        execFile('s6-svc', ['-t', '/run/service/t3'], (error) => {
            if (error) console.error(`page: could not restart T3 Code: ${error.message}`);
        });
    }

    async status() {
        this.checkConnect();
        let report = null;
        try {
            report = JSON.parse(readFileSync(this.paths.rules, 'utf8'));
        } catch { /* no pass yet */ }
        const { state, reason, fix } = this.connect;
        return {
            versions: { t3: await this.version(), ...this.versions },
            connect: { state, reason, fix },
            link: this.link,
            rules: rulesState(report, Date.now()),
        };
    }
}
