/**
 * One-command local stack: Loop API (:4317 via .env) + Vite UI (:5173).
 * Usage from repo root: npm run dev
 */
import { spawn } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const webDir = path.join(root, "web");
const isWin = process.platform === "win32";
const API_PORT = Number(process.env.LOOP_API_PORT || 4317);
const API_HOST = (process.env.LOOP_HOST || "127.0.0.1").trim() || "127.0.0.1";

const venvPython = path.join(
  root,
  ".venv",
  isWin ? "Scripts/python.exe" : "bin/python",
);
const venvLoopApi = path.join(
  root,
  ".venv",
  isWin ? "Scripts/loop-api.exe" : "bin/loop-api",
);

const kids = [];
let shuttingDown = false;

function killTree(child) {
  if (!child?.pid || child.killed) return;
  if (isWin) {
    spawn("taskkill", ["/pid", String(child.pid), "/T", "/F"], {
      stdio: "ignore",
      windowsHide: true,
      shell: false,
    });
  } else {
    child.kill("SIGTERM");
  }
}

function shutdown(code = 0) {
  if (shuttingDown) return;
  shuttingDown = true;
  for (const child of kids) killTree(child);
  process.exit(code);
}

function run(name, command, args, cwd, { shell = false } = {}) {
  const child = spawn(command, args, {
    cwd,
    env: { ...process.env },
    stdio: "inherit",
    shell,
    windowsHide: false,
  });
  kids.push(child);
  child.on("exit", (code, signal) => {
    if (shuttingDown) return;
    const label = signal ? `signal ${signal}` : `code ${code ?? 0}`;
    console.error(`[dev] ${name} stopped (${label}) — shutting down stack`);
    shutdown(code && code !== 0 ? code : 0);
  });
  child.on("error", (err) => {
    console.error(`[dev] ${name} failed to start:`, err.message);
    shutdown(1);
  });
  return child;
}

function waitForApi(timeoutMs = 60000) {
  const started = Date.now();
  return new Promise((resolve, reject) => {
    const tick = () => {
      const req = http.get(
        { host: API_HOST, port: API_PORT, path: "/api/health", timeout: 1500 },
        (res) => {
          res.resume();
          if (res.statusCode && res.statusCode < 500) {
            resolve();
            return;
          }
          retry();
        },
      );
      req.on("error", retry);
      req.on("timeout", () => {
        req.destroy();
        retry();
      });
    };
    const retry = () => {
      if (Date.now() - started > timeoutMs) {
        reject(
          new Error(
            `API not ready on http://${API_HOST}:${API_PORT}/api/health`,
          ),
        );
        return;
      }
      setTimeout(tick, 400);
    };
    tick();
  });
}

if (!fs.existsSync(webDir)) {
  console.error("[dev] web/ missing — run from Loop repo root");
  process.exit(1);
}

console.log("[dev] starting API + Vite (one stack)");
console.log(`[dev] UI  http://127.0.0.1:5173/`);
console.log(
  `[dev] API http://${API_HOST}:${API_PORT}/api/health  (LOOP_API_PORT from .env)`,
);

if (fs.existsSync(venvLoopApi)) {
  run("api", venvLoopApi, [], root, { shell: false });
} else if (fs.existsSync(venvPython)) {
  run("api", venvPython, ["-m", "pipeline.api"], root, { shell: false });
} else {
  run("api", isWin ? "python" : "python3", ["-m", "pipeline.api"], root, {
    shell: false,
  });
}

try {
  await waitForApi();
  console.log("[dev] API ready — starting Vite");
} catch (err) {
  console.error(`[dev] ${err.message}`);
  shutdown(1);
}

run(
  "web",
  isWin ? "npm.cmd" : "npm",
  ["run", "dev", "--", "--host", "127.0.0.1", "--port", "5173"],
  webDir,
  { shell: true },
);

process.on("SIGINT", () => shutdown(0));
process.on("SIGTERM", () => shutdown(0));
