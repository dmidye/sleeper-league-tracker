import { spawn } from 'node:child_process';
import { readFile } from 'node:fs/promises';
import { homedir } from 'node:os';
import path from 'node:path';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Tauri expects a fixed dev port; see tauri.conf.json devUrl.
const host = process.env.TAURI_DEV_HOST;

/**
 * Browser preview: `npm run dev` opened in a plain browser sends the app's engine calls here,
 * and this runs the same Python engine the desktop app bundles. Dev server only; the built
 * app talks to the engine through Tauri instead (src-tauri/src/engine.rs).
 */
function engineBridge() {
  const home = process.env.SLEEPER_HOME || path.join(homedir(), 'Library/Application Support/sleeper-league');
  return {
    name: 'engine-bridge',
    configureServer(server) {
      server.middlewares.use('/__engine/dashboard', async (req, res) => {
        res.setHeader('Content-Type', 'application/json');
        try {
          res.end(await readFile(path.join(home, 'dashboard.json')));
        } catch {
          res.end('null');
        }
      });
      server.middlewares.use('/__engine/run', (req, res) => {
        let body = '';
        req.on('data', (chunk) => {
          body += chunk;
        });
        req.on('end', () => {
          const { args = [] } = JSON.parse(body || '{}');
          const child = spawn('python3', ['-I', '-B', path.resolve('sleeper'), ...args, '--json']);
          let out = '';
          let err = '';
          child.stdout.on('data', (c) => {
            out += c;
          });
          child.stderr.on('data', (c) => {
            err += c;
          });
          child.on('close', (code) => {
            res.statusCode = code === 0 ? 200 : 500;
            res.setHeader('Content-Type', code === 0 ? 'application/json' : 'text/plain');
            res.end(code === 0 ? out : err.trim().split('\n').slice(-6).join('\n'));
          });
        });
      });
    },
  };
}

export default defineConfig({
  plugins: [react(), engineBridge()],
  // Tauri prints its own errors; don't let Vite wipe them.
  clearScreen: false,
  server: {
    port: 1430,
    strictPort: true,
    host: host || false,
    hmr: host ? { protocol: 'ws', host, port: 1431 } : undefined,
    watch: { ignored: ['**/src-tauri/**', '**/sleeper_tool/**', '**/tests/**'] },
  },
});
