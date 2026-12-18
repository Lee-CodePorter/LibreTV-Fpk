#!/usr/bin/env node
/**
 * LibreTV 飞牛 fnOS 原生入口（开发者：李书涵）
 *
 * 对外只暴露飞牛统一网关 Unix Socket（/var/apps/<app>/target/app.sock），
 * 没有可配置端口、向导里不出现端口、局域网也无法直连 —— 访问只走飞牛原生网关。
 *
 * 实现说明：Next.js standalone 的 server.js 不支持把 PORT 当 Unix Socket 路径绑定，
 * 因此内部用「仅回环地址 + 随机空闲端口」承载 Next.js，再由本进程把网关 Socket
 * 反向代理过去。随机端口只监听 127.0.0.1，外部不可达，属于内部实现细节。
 */

import { createServer as createHttpServer, request as httpRequest } from 'node:http';
import { createServer as createNetServer } from 'node:net';
import { createConnection } from 'node:net';
import { spawn } from 'node:child_process';
import { chmodSync, existsSync, mkdirSync, unlinkSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const SERVER_ENTRY = join(__dirname, 'server.js');
const GATEWAY_PREFIX = (process.env.GATEWAY_PREFIX || '/app/libretv').replace(/\/+$/, '');
const SOCKET_PATH = process.env.SOCKET_PATH || '';
const UPSTREAM_HOST = '127.0.0.1';

if (!SOCKET_PATH) {
  console.error('[libretv] 缺少 SOCKET_PATH 环境变量');
  process.exit(1);
}
if (!existsSync(SERVER_ENTRY)) {
  console.error(`[libretv] missing ${SERVER_ENTRY}`);
  process.exit(1);
}

/** 由内核在 127.0.0.1 上分配一个立即可用的临时空闲端口（不对外暴露） */
function findFreePort() {
  return new Promise((resolve, reject) => {
    const probe = createNetServer();
    probe.once('error', reject);
    probe.listen(0, UPSTREAM_HOST, () => {
      const addr = probe.address();
      const port = addr && typeof addr === 'object' ? addr.port : 0;
      probe.close(() => resolve(port || null));
    });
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

function waitPort(port, timeoutMs = 30000) {
  const start = Date.now();
  return new Promise((resolve, reject) => {
    const tryOnce = () => {
      const sock = createConnection({ host: UPSTREAM_HOST, port }, () => {
        sock.end();
        resolve(true);
      });
      sock.on('error', () => {
        sock.destroy();
        if (Date.now() - start > timeoutMs) reject(new Error(`等待上游端口 ${port} 超时`));
        else setTimeout(tryOnce, 200);
      });
    };
    tryOnce();
  });
}

function startGatewayProxy(socketPath, port) {
  if (existsSync(socketPath)) {
    try {
      unlinkSync(socketPath);
    } catch {
      /* ignore */
    }
  }
  mkdirSync(dirname(socketPath), { recursive: true });

  const server = createHttpServer((req, res) => {
    req.setTimeout(0);
    res.setTimeout(0);

    // 兼容飞牛网关保留或剥离 /app/libretv 两种转发形态，统一补齐给 Next.js（basePath=/app/libretv）
    const targetPath = normalizeGatewayPath(req.url);
    const headers = { ...req.headers };
    if (req.headers.host && !headers['x-forwarded-host']) {
      headers['x-forwarded-host'] = req.headers.host;
    }
    headers.host = `${UPSTREAM_HOST}:${port}`;

    const upstream = httpRequest(
      { host: UPSTREAM_HOST, port, path: targetPath, method: req.method, headers },
      (up) => {
        res.writeHead(up.statusCode || 502, up.headers);
        if (typeof res.flushHeaders === 'function') res.flushHeaders();
        up.pipe(res);
      }
    );
    upstream.setTimeout(0);
    upstream.on('error', () => {
      if (!res.headersSent) {
        res.statusCode = 502;
        res.setHeader('Content-Type', 'text/plain; charset=utf-8');
        res.end('LibreTV 上游暂时不可用');
      } else {
        res.end();
      }
    });
    req.on('aborted', () => upstream.destroy());
    res.on('close', () => {
      if (!res.writableEnded) upstream.destroy();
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
    console.log(`[libretv] 网关 Socket 就绪：${socketPath} → ${UPSTREAM_HOST}:${port}（无对外端口）`);
  });
  return server;
}

let child = null;
let proxyServer = null;
let shuttingDown = false;
let childExited = false;

function cleanupSocket() {
  if (SOCKET_PATH && existsSync(SOCKET_PATH)) {
    try {
      unlinkSync(SOCKET_PATH);
    } catch {
      /* ignore */
    }
  }
}

function shutdown(exitCode) {
  if (shuttingDown) return;
  shuttingDown = true;
  if (proxyServer) {
    try {
      proxyServer.close();
      if (typeof proxyServer.closeAllConnections === 'function') proxyServer.closeAllConnections();
    } catch {
      /* ignore */
    }
    proxyServer = null;
  }
  if (!child || childExited) {
    cleanupSocket();
    process.exit(exitCode);
    return;
  }
  try {
    child.kill('SIGTERM');
  } catch {
    cleanupSocket();
    process.exit(exitCode);
    return;
  }
  const timer = setTimeout(() => {
    try {
      child.kill('SIGKILL');
    } catch {
      /* ignore */
    }
    cleanupSocket();
    process.exit(exitCode);
  }, 6000);
  timer.unref();
  child.once('exit', () => {
    clearTimeout(timer);
    cleanupSocket();
    process.exit(exitCode);
  });
}

async function main() {
  const port = await findFreePort();
  if (!port) {
    console.error('[libretv] 找不到空闲的回环端口');
    process.exit(1);
  }

  child = spawn(process.execPath, [SERVER_ENTRY], {
    cwd: __dirname,
    env: {
      ...process.env,
      NODE_ENV: 'production',
      NEXT_TELEMETRY_DISABLED: '1',
      HOSTNAME: UPSTREAM_HOST,
      PORT: String(port),
    },
    stdio: 'inherit',
  });

  child.on('exit', (code, signal) => {
    childExited = true;
    if (!shuttingDown) {
      console.error(`[libretv] server.js exited code=${code} signal=${signal}`);
      cleanupSocket();
      process.exit(code || 1);
    }
  });

  await waitPort(port);
  proxyServer = startGatewayProxy(SOCKET_PATH, port);
}

main().catch((err) => {
  console.error(err);
  shutdown(1);
});

for (const sig of ['SIGINT', 'SIGTERM']) {
  process.on(sig, () => shutdown(0));
}
