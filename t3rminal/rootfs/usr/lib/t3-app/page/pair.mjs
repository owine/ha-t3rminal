// What the sidebar page needs to pair a device, and its list of closed files. The link
// and its QR code are made here, from the user's own address, because agents can influence
// what T3's commands print.
import { execFile } from 'node:child_process';
import { readFileSync } from 'node:fs';

/** Where T3 can be reached, as `init` left it: an address, "missing", or nothing if T3 is closed. */
export function readAddress(file) {
    let text = '';
    try {
        text = readFileSync(file, 'utf8').trim();
    } catch { /* not written */ }
    if (!text) return { state: 'off' };
    const url = URL.canParse(text) ? new URL(text) : null;
    const plain = url && /^https?:$/.test(url.protocol) && url.href === `${url.origin}/`;
    return plain ? { state: 'ok', url: url.origin } : { state: 'missing' };
}

/** The code in what `t3 auth pairing create --json` printed. */
export function parseCode(output) {
    try {
        const { credential } = JSON.parse(output);
        return typeof credential === 'string' && /^[A-Z0-9]{8,32}$/.test(credential) ? credential : null;
    } catch {
        return null;
    }
}

/** Rows of 0 and 1 from qrencode's ASCII, in which each square is two characters wide. */
export function parseModules(output) {
    const lines = output.replace(/\n$/, '').split('\n');
    const rows = lines.map((line) => line.replace(/##/g, '1').replace(/ {2}/g, '0'));
    const square = rows.length >= 21 && rows.every((row) => row.length === rows.length && /^[01]+$/.test(row));
    return square ? rows : null;
}

/**
 * The QR code for a text, or null. Not run as t3, or an agent could change it on the way.
 * The text goes in through a pipe, because every user can read a command line.
 */
export function qrCode(text) {
    return new Promise((resolve) => {
        const child = execFile('/usr/bin/qrencode', ['-t', 'ASCII', '-m', '0', '-l', 'M', '-o', '-'], {
            uid: 65534, gid: 65534, cwd: '/', env: {}, timeout: 5000, killSignal: 'SIGKILL',
        }, (error, stdout) => resolve(error ? null : parseModules(stdout)));
        child.stdin.on('error', () => {}); // it ended early
        child.stdin.end(text);
    });
}

// Characters that could hide what a name is: controls, marks that change the direction of
// text, spaces that look like the normal one, and bytes that are no text.
const ODD = /[\p{Cc}\p{Cf}\p{Zl}\p{Zp}\p{Cs}]|(?! )\p{Zs}/gu;

/** A pattern for find's -name that matches this name, in quotes for a shell. */
function pattern(name) {
    const escaped = name.replace(/[*?[\]\\]/g, '\\$&').replace(ODD, '*');
    return `'${escaped.replaceAll("'", "'\\''")}'`;
}

/**
 * The YAML files and folders that only their owner can read, with the command that opens each
 * to agents. It looks for the inode number, type and name. Agents can rename files, and put a
 * link to a private key in the place of a listed one: then it finds nothing. To read for the
 * group is enough, because the rules then give agents access.
 */
export function closedFiles(report) {
    const { closed = [], closed_count: count = closed.length, private: all = count } = report ?? {};
    const entries = closed.filter(({ inode }) => Number.isSafeInteger(inode)).map(({ path, folder, inode }) => ({
        path: `/config/${path.replace(ODD, '?')}`,
        command: `find /config/ -xdev -type ${folder ? 'd' : 'f'} -inum ${inode}`
            + ` -name ${pattern(path.split('/').pop())} -exec chmod g+r${folder ? 'x' : ''} {} \\;`,
    }));
    return { entries, more: count - entries.length, others: all - count };
}
