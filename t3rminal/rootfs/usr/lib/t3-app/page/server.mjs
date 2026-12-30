// The sidebar page. Home Assistant shows it to administrators as a part of
// itself, so an agent that could replace it could act as them. That is why it
// runs as root, listens before T3 starts, and stops the app if it cannot.
import { closeSync, readFileSync, writeSync } from 'node:fs';
import { createServer } from 'node:http';

import { T3 } from './t3.mjs';

// Supervisor's ingress proxy. Other apps can reach this port too: their
// connections are closed before anything they send is read.
const INGRESS = '172.30.32.2';

const PORT_TAKEN = 98; // see the service's finish script

const FILES = {
    '/': ['index.html', 'text/html; charset=utf-8'],
    '/page.js': ['page.js', 'text/javascript; charset=utf-8'],
    '/page.css': ['page.css', 'text/css; charset=utf-8'],
};

const HEADERS = {
    'Cache-Control': 'no-store',
    'Content-Security-Policy':
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'self'",
    'Referrer-Policy': 'no-referrer',
    'X-Content-Type-Options': 'nosniff',
};

export function isIngress(address) {
    return String(address).replace(/^::ffff:/, '') === INGRESS;
}

/**
 * Whether a request that changes something comes from this page. Another site
 * cannot send the custom header without permission, which this server never
 * gives. Browsers send Sec-Fetch-Site only over HTTPS, so it may be missing.
 */
export function isFromPage(headers) {
    return headers['x-t3rminal'] === '1' && ['same-origin', undefined].includes(headers['sec-fetch-site']);
}

export function createApp(t3, { allow = isIngress } = {}) {
    const files = Object.fromEntries(Object.entries(FILES).map(([path, [name, type]]) =>
        [path, { type, body: readFileSync(new URL(name, import.meta.url)) }]));

    const server = createServer(async (req, res) => {
        const send = (status, body, type = 'application/json') => {
            res.writeHead(status, { ...HEADERS, 'Content-Type': type });
            res.end(type === 'application/json' ? JSON.stringify(body) : body);
        };
        try {
            const path = req.url.split('?')[0];
            if (req.method === 'POST') {
                if (!isFromPage(req.headers)) return send(403, { error: 'Open this page from Home Assistant.' });
                if (path !== '/api/connect') return send(404, { error: 'Not found' });
                t3.startLink();
                return send(202, {});
            }
            if (req.method !== 'GET') return send(405, { error: 'Not allowed' });
            if (path === '/api/status') return send(200, await t3.status());
            const file = files[path];
            return file ? send(200, file.body, file.type) : send(404, { error: 'Not found' });
        } catch (error) {
            console.error(`page: ${error.stack}`);
            if (!res.headersSent) send(500, { error: 'Something went wrong. See the app log.' });
        }
    });
    server.on('connection', (socket) => {
        if (!allow(socket.remoteAddress)) socket.destroy();
    });
    return server;
}

if (import.meta.main) {
    const t3 = new T3();
    const server = createApp(t3).listen(7680, '0.0.0.0', () => {
        console.log('page: ready');
        writeSync(3, '\n'); // tells s6, which then starts T3
        closeSync(3);
        t3.start();
    });
    server.on('error', (error) => {
        console.error(`page: ${error.message}`);
        process.exit(PORT_TAKEN);
    });
    const timer = setInterval(async () => {
        if (await t3.firstRun()) clearInterval(timer);
    }, 5000);
}
