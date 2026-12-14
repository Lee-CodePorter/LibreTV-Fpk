#!/usr/bin/env node
/**
 * LibreTV 飞牛 fnOS 原生入口（开发者：李书涵）
 * 1. 启动 Next.js standalone server.js（支持独立 TCP 端口直连 / Nginx 反代）
 * 2. 绑定飞牛统一网关 Unix Socket（/var/apps/libretv/target/app.sock），
 *    自动适配 /app/libretv 前缀（保留或补齐），并支持流式搜索与 IPTV 长连接转发。
 * 3. 优雅退出时等待子进程 server.js 彻底释放端口后再退出，杜绝重启端口冲突与孤儿进程。
 */
import { createServer as createHttpServer, request as httpRequest } from 'node:http';
import { spawn } from 'node:child_process';
import { existsSync, unlinkSync, chmodSync, mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createConnection } from 'node:net';

const __dirname = dirname(fileURLToPath(import.meta.url));
const GATEWAY_PREFIX = (process.env.GATEWAY_PREFIX || '/app/libretv').replace(/\/+$/, '');
const SOCKET_PATH = process.env.SOCKET_PATH || '';
const BIND_HOST = process.env.HOSTNAME || '0.0.0.0';
const UPSTREAM_HOST = '127.0.0.1';
const PORT = Number(process.env.PORT || 8080);
const SERVER_ENTRY = join(__dirname, 'server.js');

function waitPort(host, port, timeoutMs = 30000) {
  const start = Date.now();
  return new Promise((resolve, reject) => {
    const tryOnce = () => {
      const sock = createConnection({ host, port }, () => {
        sock.end();
        resolve(true);
      });
      sock.on('error', () => {
        sock.destroy();
        if (Date.now() - start > timeoutMs) {
          reject(new Error(`等待 LibreTV 服务端口 ${port} 超时`));
        } else {
          setTimeout(tryOnce, 200);
        }
      });
    };
    tryOnce();
  });
}

function normalizeGatewayPath(rawUrl) {
  const url = rawUrl || '/';
  if (url === '/' || url === '') {
    return GATEWAY_PREFIX;
  }
  if (url.startsWith('/?')) {
    return `${GATEWAY_PREFIX}${url.slice(1)}`;
  }
  if (
    url === GATEWAY_PREFIX ||
    url.startsWith(`${GATEWAY_PREFIX}/`) ||
    url.startsWith(`${GATEWAY_PREFIX}?`)
  ) {
    return url;
  }
  return `${GATEWAY_PREFIX}${url.startsWith('/') ? '' : '/'}${url}`;
}

function unlinkSocket() {
  if (SOCKET_PATH && existsSync(SOCKET_PATH)) {
    try {
      unlinkSync(SOCKET_PATH);
    } catch {
      /* ignore */
    }
  }
}

function startGatewayProxy(socketPath, port) {
  unlinkSocket();
  mkdirSync(dirname(socketPath), { recursive: true });

  const server = createHttpServer((req, res) => {
    req.setTimeout(0);
    res.setTimeout(0);

    const targetPath = normalizeGatewayPath(req.url);
    const headers = { ...req.headers };
    if (req.headers.host && !headers['x-forwarded-host']) {
      headers['x-forwarded-host'] = req.headers.host;
    }
    headers.host = `${UPSTREAM_HOST}:${port}`;

    const upstream = httpRequest(
      {
        host: UPSTREAM_HOST,
        port,
        path: targetPath,
        method: req.method,
        headers,
      },
      (up) => {
        res.writeHead(up.statusCode || 502, up.headers);
        if (typeof res.flushHeaders === 'function') {
          res.flushHeaders();
        }
        up.pipe(res);
      }
    );

    upstream.setTimeout(0);
    upstream.on('error', (err) => {
      if (!res.headersSent) {
        res.statusCode = 502;
        res.setHeader('Content-Type', 'text/plain; charset=utf-8');
        res.end(`LibreTV gateway proxy error: ${err?.message || err}`);
      } else {
        res.end();
      }
    });

    req.on('aborted', () => upstream.destroy());
    res.on('close', () => {
      if (!res.writableEnded) {
        upstream.destroy();
      }
    });

    req.pipe(upstream);
  });

  server.requestTimeout = 0;
  server.headersTimeout = 60000;
  server.keepAliveTimeout = 65000;

  server.listen(socketPath, () => {
    try {
      chmodSync(socketPath, 0o777);
    } catch {
      /* ignore */
    }
    console.log(`[libretv] gateway socket listening: ${socketPath} -> http://${UPSTREAM_HOST}:${port}${GATEWAY_PREFIX}`);
  });

  return server;
}

if (!existsSync(SERVER_ENTRY)) {
  console.error(`[libretv] missing ${SERVER_ENTRY}`);
  process.exit(1);
}

const child = spawn(process.execPath, [SERVER_ENTRY], {
  cwd: __dirname,
  env: {
    ...process.env,
    NODE_ENV: 'production',
    NEXT_TELEMETRY_DISABLED: '1',
    HOSTNAME: BIND_HOST,
    PORT: String(PORT),
  },
  stdio: 'inherit',
});

let proxyServer = null;
let shuttingDown = false;
let childExited = false;

function closeProxy() {
  if (proxyServer) {
    try {
      proxyServer.close();
      if (typeof proxyServer.closeAllConnections === 'function') {
        proxyServer.closeAllConnections();
      }
    } catch {
      /* ignore */
    }
    proxyServer = null;
  }
  unlinkSocket();
}

function shutdown(exitCode) {
  if (shuttingDown) return;
  shuttingDown = true;
  closeProxy();

  if (childExited || child.exitCode !== null || child.signalCode !== null) {
    process.exit(exitCode);
    return;
  }

  try {
    child.kill('SIGTERM');
  } catch {
    process.exit(exitCode);
    return;
  }

  const killTimer = setTimeout(() => {
    try {
      child.kill('SIGKILL');
    } catch {
      /* ignore */
    }
    process.exit(exitCode);
  }, 6000);
  killTimer.unref();

  child.once('exit', () => {
    clearTimeout(killTimer);
    process.exit(exitCode);
  });
}

child.on('exit', (code, signal) => {
  childExited = true;
  if (!shuttingDown) {
    console.error(`[libretv] server.js exited code=${code} signal=${signal}`);
    closeProxy();
    process.exit(code || 1);
  }
});

async function main() {
  await waitPort(UPSTREAM_HOST, PORT);
  console.log(`[libretv] HTTP listening: http://${BIND_HOST}:${PORT}${GATEWAY_PREFIX}`);
  if (SOCKET_PATH && !shuttingDown) {
    proxyServer = startGatewayProxy(SOCKET_PATH, PORT);
  }
}

main().catch((err) => {
  console.error(err);
  shutdown(1);
});

for (const sig of ['SIGINT', 'SIGTERM']) {
  process.on(sig, () => shutdown(0));
}
