import { invoke } from '@tauri-apps/api/core';
import { listen } from '@tauri-apps/api/event';

/** In the desktop app; otherwise a browser preview served by `npm run dev` (see vite.config.js). */
const inTauri = typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window;

async function bridge(args) {
  const res = await fetch('/__engine/run', { method: 'POST', body: JSON.stringify({ args }) });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

/** Run one engine command (`sleeper <args> --json`) and get its JSON back. */
export const runEngine = (args, tag = '') => (inTauri ? invoke('engine', { args, tag }) : bridge(args));

/** The last dashboard the engine wrote, or null. */
export const readDashboard = () =>
  inTauri ? invoke('read_dashboard') : fetch('/__engine/dashboard').then((r) => r.json());

export const engineInfo = () =>
  inTauri ? invoke('engine_info') : Promise.resolve({ python: 'python3 (browser preview)', engine: null, home: '' });

export const openHome = () => (inTauri ? invoke('open_home') : Promise.resolve());

/** Progress lines from the engine's stderr: fn({ tag, line }). Resolves to an unlisten function. */
export const onProgress = (fn) =>
  inTauri ? listen('engine-progress', (e) => fn(e.payload)) : Promise.resolve(() => {});
