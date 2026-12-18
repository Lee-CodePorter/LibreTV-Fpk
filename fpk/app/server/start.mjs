#!/usr/bin/env node
/**
 * LibreTV 飞牛 fnOS 原生入口（开发者：李书涵）
 * Next.js standalone 直接监听飞牛统一网关 Unix Socket（/var/apps/<app>/target/app.sock），
 * 全程不监听任何 TCP 端口：访问只走飞牛原生网关（如 http://NAS_IP:5666/app/libretv/）。
 *
 * - server.js 以 PORT=<socket 路径> 启动，Node 会把首个字符串参数当作 Unix Socket 路径；
 * - 等待 Socket 文件出现后 chmod 0777，让 fnOS 网关进程可以连入；
 * - 退出时清理 Socket 文件，避免下次启动 EADDRINUSE。
 */
import { spawn } from 'node:child_process';
import { chmodSync, existsSync, mkdirSync, unlinkSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const SOCKET_PATH = process.env.SOCKET_PATH || '';
const SERVER_ENTRY = join(__dirname, 'server.js');

if (!SOCKET_PATH) {
  console.error('[libretv] 缺少 SOCKET_PATH 环境变量');
  process.exit(1);
}
if (!existsSync(SERVER_ENTRY)) {
  console.error(`[libretv] missing ${SERVER_ENTRY}`);
  process.exit(1);
}

mkdirSync(dirname(SOCKET_PATH), { recursive: true });
if (existsSync(SOCKET_PATH)) {
  try {
    unlinkSync(SOCKET_PATH);
  } catch {
    /* ignore */
  }
}

const child = spawn(process.execPath, [SERVER_ENTRY], {
  cwd: __dirname,
  env: {
    ...process.env,
    NODE_ENV: 'production',
    NEXT_TELEMETRY_DISABLED: '1',
    // Next.js standalone 的 server.js 执行 app.listen(port, hostname)：
    // port 为字符串路径时，Node 直接绑定该 Unix Socket，不开 TCP 端口
    HOSTNAME: '0.0.0.0',
    PORT: SOCKET_PATH,
  },
  stdio: 'inherit',
});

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
  if (childExited) {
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

child.on('exit', (code, signal) => {
  childExited = true;
  if (!shuttingDown) {
    console.error(`[libretv] server.js exited code=${code} signal=${signal}`);
    cleanupSocket();
    process.exit(code || 1);
  }
});

const startedAt = Date.now();
function waitSocket() {
  if (existsSync(SOCKET_PATH)) {
    try {
      chmodSync(SOCKET_PATH, 0o777);
    } catch {
      /* ignore */
    }
    console.log(`[libretv] 网关 Socket 就绪：${SOCKET_PATH}（无 TCP 端口）`);
    return;
  }
  if (Date.now() - startedAt > 30000) {
    console.error('[libretv] 等待网关 Socket 超时（30s）');
    shutdown(1);
    return;
  }
  setTimeout(waitSocket, 200);
}
waitSocket();

for (const sig of ['SIGINT', 'SIGTERM']) {
  process.on(sig, () => shutdown(0));
}
