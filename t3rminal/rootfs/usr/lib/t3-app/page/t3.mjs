// Talks to T3 through its own commands. This program is root, so that agents
// cannot replace the page. The commands run as t3, and agents can influence
// what they print: treat it as untrusted, and never follow a path from it.
import { execFile, spawn } from 'node:child_process';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';

import { closedFiles, parseCode, qrCode, readAddress } from './pair.mjs';

const SETTINGS = {
    rules: '/run/t3-app/rules.json',
    address: '/run/t3-app/address',
    firstRun: '/data/t3-app/first-run-done',
    codeTimeout: 60_000, // until T3 shows a sign-in code
    linkTimeout: 11 * 60_000, // T3's sign-in codes last 10 minutes
};
const CHECK_EVERY_MS = 10_000;
const OFFLINE_AFTER_MS = 60_000;
const STALE_AFTER_MS = 30_000;
// Unlike Date.now(), it does not jump when the clock is set.
const uptime = () => performance.now();

const T3_URL = 'http://127.0.0.1:3773/.well-known/t3/environment';
const MAX_OUTPUT = 1024 * 1024;

/** How to run a command as t3. */
function asT3() {
    const env = { PATH: process.env.PATH, HOME: '/data/home', T3CODE_HOME: '/data/t3' };
    return { uid: 61000, gid: 61000, cwd: '/', env };
}

/** Run a command as t3. Resolves, never rejects. Agents can stop it, so it is killed. */
export function run(file, args, timeout = 30_000, maxBuffer = MAX_OUTPUT) {
    return new Promise((resolve) => {
        execFile(file, args, { ...asT3(), timeout, maxBuffer, killSignal: 'SIGKILL' }, (error, stdout, stderr) =>
            resolve({ ok: !error, stdout, stderr }));
    });
}

/**
 * What went wrong, for the user: the message of T3's last error record, which
 * has a stack and causes below it, or else the last line.
 */
export function problem(output) {
    if (output.includes('CloudCliAuthorizationTimeoutError')) return 'The code expired.';
    const error = [...output.matchAll(/^\[[\d:.]+\] (?:ERROR|FATAL) \(#\d+\): (?:\w+: )?(.*?)(?: \{)?$/gm)].pop()?.[1];
    return (error ?? output.trim().split('\n').pop().trim()).slice(0, 300);
}

/** The code that `t3 connect link --headless` prints, if its link is T3's and for this code. */
export function parseSignIn(output) {
    const code = output.match(/^Code: ([A-Z0-9-]{4,20})$/m)?.[1];
    const url = `https://accounts.t3.codes/device?user_code=${code}`;
    return code && output.split('\n').some((line) => line.trim() === url) ? { url, code } : null;
}

/** The version in what `--version` printed. */
export function parseVersion(output) {
    return output.match(/^\D{0,40}(\d{1,5}\.\d{1,5}\.\d{1,5}[\w.-]{0,30})/)?.[1] ?? null;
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
    // Only T3's own answer says that there is a link to wait for.
    const state = status && before.state !== 'connected' ? 'connecting' : before.state;
    return { state, failingSince };
}

/** How the file rules are doing, from the last full pass. */
export function rulesState(report, now) {
    const seconds = report ? Math.round(now / 1000 - report.at) : null;
    // A report from the future says nothing: the clock was set back since.
    return { ok: seconds !== null && seconds > -5 && seconds < 180 && report.errors === 0, seconds };
}

/** Why pairing did not work, for the user. */
export class PairError extends Error {}

export class T3 {
    versions = {};
    connect = { state: 'checking' };
    link = { phase: 'idle' };
    #checking = false;
    #checkedAt = -Infinity;
    #child = null;
    #version = null;

    constructor(settings = {}) {
        this.settings = { ...SETTINGS, ...settings };
    }

    async start() {
        for (const name of ['claude', 'codex']) {
            const { ok, stdout } = await run(name, ['--version'], 30_000, 1000);
            this.versions[name] = ok ? parseVersion(stdout) : null;
        }
    }

    /** T3's version if it answers, else null. Who asks meanwhile gets the same answer. */
    version() {
        this.#version ??= run('curl', ['-fsS', '--max-time', '2', T3_URL], 3000).then(({ stdout }) => {
            this.#version = null;
            return stdout.match(/"serverVersion":"([\w.-]{1,40})"/)?.[1] ?? null;
        });
        return this.#version;
    }

    /** Add /config as a project, once ever, so that removing it in T3 sticks. */
    async firstRun() {
        if (existsSync(this.settings.firstRun)) return true;
        if (!(await this.version())) return false;
        const { ok, stdout, stderr } = await run('t3', ['project', 'add', '/config', '--title', 'Home Assistant']);
        if (!ok && !/already exists/.test(stdout + stderr)) {
            console.error(`page: could not add /config to T3 Code: ${problem(stderr || stdout)}`);
            return false;
        }
        try {
            writeFileSync(this.settings.firstRun, '', { flag: 'wx' }); // follows no link
        } catch (error) { // a full disk, say: not worth stopping the page for
            console.error(`page: ${error.message}`);
        }
        return true;
    }

    /**
     * Try until it worked. Each attempt waits for the one before: a slow machine would
     * otherwise run more and more of them at once, and a late one could add the project
     * again after the user removed it.
     */
    addConfig(every) {
        setTimeout(async () => {
            if (!(await this.firstRun())) this.addConfig(every);
        }, every);
    }

    /** Start a check of T3 Connect, unless one is running. It can take half a minute. */
    async checkConnect() {
        if (this.#checking || uptime() - this.#checkedAt < CHECK_EVERY_MS) return;
        this.#checking = true;
        // Nobody looked for a while, so nothing was checked.
        if (uptime() - this.#checkedAt > STALE_AFTER_MS) this.connect = { state: 'checking' };
        const before = this.connect;
        const { ok, stdout } = await run('t3', ['connect', 'status', '--json'], 90_000);
        let status = null;
        try {
            if (ok) status = JSON.parse(stdout);
        } catch { /* keep the state before */ }
        // Unless linking finished meanwhile: then this answer is an old one.
        if (this.connect === before) this.connect = connectState(before, status, uptime());
        // It works, so an attempt to link that failed is of no interest now.
        if (this.connect.state === 'connected' && this.link.phase === 'failed') this.link = { phase: 'idle' };
        this.#checkedAt = uptime();
        this.#checking = false;
    }

    /** Start linking T3 Connect. A link already being made starts over. */
    startLink() {
        this.#child?.kill('SIGKILL'); // an agent can stop it, and then it ignores the others
        const child = spawn('t3', ['connect', 'link', '--headless'], {
            ...asT3(), stdio: ['ignore', 'pipe', 'pipe'],
        });
        let late = null;
        const limit = (ms, message) => setTimeout(() => {
            late = message;
            child.kill('SIGKILL');
        }, ms);
        let timer = limit(this.settings.codeTimeout, 'T3 Code gave no sign-in code in time.');
        this.#child = child;
        this.link = { phase: 'starting' };
        let output = '';
        const read = (data) => {
            output = (output + data).slice(0, MAX_OUTPUT);
            const signIn = parseSignIn(output);
            if (this.#child !== child || !signIn || this.link.phase === 'waiting') return;
            this.link = { phase: 'waiting', ...signIn };
            clearTimeout(timer);
            timer = limit(this.settings.linkTimeout, 'The code expired.');
        };
        child.stdout.on('data', read);
        child.stderr.on('data', read);
        const done = (code) => {
            clearTimeout(timer);
            child.stdout.destroy();
            child.stderr.destroy();
            if (this.#child !== child) return; // started over, or done already
            this.#child = null;
            if (code === 0 && /^✓ Authorized/m.test(output)) {
                this.link = { phase: 'idle' };
                this.connect = { state: 'connecting', failingSince: uptime() };
                this.restart();
            } else {
                const reason = code === null ? '' : problem(output); // null: it was killed
                this.link = { phase: 'failed', message: late ?? (reason || 'The sign-in stopped before it finished.') };
            }
        };
        child.on('error', (error) => { late = error.message; done(null); });
        child.on('close', done);
        // Something it started can keep its output open for ever.
        child.on('exit', (code) => setTimeout(done, 500, code));
    }

    /**
     * A link with a code that gives a device full control for as long as it is paired.
     * It is only in this answer: not in the status, and not in the log.
     */
    async pair() {
        const { state, url } = readAddress(this.settings.address);
        if (state !== 'ok') throw new PairError('The address of T3 Code is not set.');
        const { ok, stdout, stderr } = await run('t3',
            ['auth', 'pairing', 'create', '--ttl', '5m', '--label', 'Sidebar page', '--json']);
        const code = ok && parseCode(stdout);
        if (!code) throw new PairError(`T3 Code gave no code. ${ok ? '' : problem(stderr)}`.trim());
        const link = `${url}/pair#token=${code}`;
        // As `t3 pair` prints it, for T3's desktop app. The one for phones does not open it.
        const app = `t3code://pair?${new URLSearchParams([['pairingUrl', link]])}`;
        return { link, app, code, seconds: 300, qr: await qrCode(link) };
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
            report = JSON.parse(readFileSync(this.settings.rules, 'utf8'));
        } catch { /* no pass yet */ }
        const { state, reason, fix } = this.connect;
        return {
            versions: { t3: await this.version(), ...this.versions },
            connect: { state, reason, fix },
            link: this.link,
            rules: rulesState(report, Date.now()),
            address: readAddress(this.settings.address),
            closed: closedFiles(report),
        };
    }
}
