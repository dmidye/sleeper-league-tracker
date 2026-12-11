import { useCallback, useEffect, useRef, useState } from 'react';
import ErrorBoundary from './components/ErrorBoundary.jsx';
import TitleBar from './components/TitleBar.jsx';
import { Empty } from './components/bits.jsx';
import AnalysisView from './views/AnalysisView.jsx';
import DraftsView from './views/DraftsView.jsx';
import FillersView from './views/FillersView.jsx';
import LiveView from './views/LiveView.jsx';
import RaceView from './views/RaceView.jsx';
import RivalsView from './views/RivalsView.jsx';
import SettingsView from './views/SettingsView.jsx';
import VerifyView from './views/VerifyView.jsx';
import WaiversView from './views/WaiversView.jsx';
import WhatIfView from './views/WhatIfView.jsx';
import { onProgress, readDashboard, runEngine } from './lib/engine.js';
import { useLocalStorage } from './lib/useLocalStorage.js';

/** Must match DASHBOARD_SCHEMA in sleeper_tool/cli.py; older cached dashboards are ignored. */
const DASHBOARD_SCHEMA = 6;

const VIEWS = [
  { id: 'live', label: 'Live' },
  { id: 'race', label: 'Race' },
  { id: 'rivals', label: 'Rivals' },
  { id: 'waivers', label: 'Waivers' },
  { id: 'fillers', label: 'Fillers' },
  { id: 'whatif', label: 'What-if' },
  { id: 'analysis', label: 'Analysis' },
  { id: 'drafts', label: 'Drafts' },
  { id: 'verify', label: 'Verify' },
  { id: 'settings', label: 'Settings' },
];

export default function App() {
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState('');
  const [error, setError] = useState(null);
  const [loaded, setLoaded] = useState(false);
  const [marking, setMarking] = useState(false);
  const [view, setView] = useLocalStorage('sl.view', 'live');
  const [sims, setSims] = useLocalStorage('sl.sims', 5000);
  const busyRef = useRef(false);
  const simsRef = useRef(sims);
  simsRef.current = sims;
  const dataRef = useRef(data);
  dataRef.current = data;

  /** Sync with Sleeper and recompute everything. The current view stays up, dimmed. */
  const refresh = useCallback(async ({ force = false } = {}) => {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    setError(null);
    setProgress(force ? 'Refetching every season (about 4 minutes)' : 'Starting');
    try {
      if (force) await runEngine(['sync', '--force'], 'dashboard');
      setData(await runEngine(['dashboard', '--sims', String(simsRef.current)], 'dashboard'));
    } catch (e) {
      setError(String(e));
    } finally {
      busyRef.current = false;
      setBusy(false);
      setProgress('');
    }
  }, []);

  /**
   * The Live view's refresh: sync only this week's games and rosters, then recompute the race
   * (which carries the Live view's data). Falls back to a full refresh before the first one.
   */
  const refreshLive = useCallback(async () => {
    if (busyRef.current) return;
    if (!dataRef.current) {
      refresh();
      return;
    }
    busyRef.current = true;
    setBusy(true);
    setError(null);
    setProgress('Starting');
    try {
      const r = await runEngine(['race', '--live', '--sims', String(simsRef.current)], 'dashboard');
      setData((d) => ({
        ...d,
        race: r,
        generated_at: r.generated_at,
        generated_at_text: r.generated_at_text,
        sync_error: r.sync_error,
        status: { ...d.status, sync: r.sync || d.status?.sync },
      }));
    } catch (e) {
      setError(String(e));
    } finally {
      busyRef.current = false;
      setBusy(false);
      setProgress('');
    }
  }, [refresh]);

  const refreshView = useCallback(() => (view === 'live' ? refreshLive() : refresh()), [view, refresh, refreshLive]);

  useEffect(() => {
    let unlisten = null;
    let cancelled = false;
    onProgress((p) => {
      if (p.tag === 'dashboard') setProgress(p.line);
    }).then((fn) => {
      if (cancelled) fn();
      else unlisten = fn;
    });
    readDashboard()
      .then((d) => {
        if (d && d.schema === DASHBOARD_SCHEMA) setData((cur) => cur || d);
      })
      .catch(() => {})
      .finally(() => {
        setLoaded(true);
        refresh();
      });
    return () => {
      cancelled = true;
      if (unlisten) unlisten();
    };
  }, [refresh]);

  useEffect(() => {
    const onKey = (e) => {
      if (!e.metaKey) return;
      const n = e.key === '0' ? 10 : Number(e.key); // Cmd+1 to Cmd+9, then Cmd+0
      if (n >= 1 && n <= VIEWS.length) {
        e.preventDefault();
        setView(VIEWS[n - 1].id);
      } else if (e.key === 'r') {
        e.preventDefault();
        refreshView();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [refreshView, setView]);

  const markSeen = async () => {
    setMarking(true);
    try {
      await runEngine(['rivals', '--mark-seen'], 'rivals');
      setData((d) => ({
        ...d,
        rivals: {
          ...d.rivals,
          rivals: d.rivals.rivals.map((r) => ({
            ...r,
            moves: r.moves.map((m) => ({ ...m, new: false })),
            new: { count: 0, adds: 0, drops: 0, trades: 0, effect: 0 },
          })),
        },
      }));
    } catch (e) {
      setError(String(e));
    } finally {
      setMarking(false);
    }
  };

  const newMoves = data?.rivals?.rivals?.reduce((n, r) => n + r.new.count, 0) || 0;
  const views = VIEWS.map((v) => (v.id === 'rivals' ? { ...v, count: newMoves } : v));

  let body;
  if (!data) {
    body = loaded ? (
      <Empty>
        {error
          ? 'Could not load the league.'
          : 'Syncing with Sleeper and computing. This takes about 20 seconds (about 4 minutes the very first time).'}
      </Empty>
    ) : null;
  } else if (view === 'live') {
    body = <LiveView data={data} />;
  } else if (view === 'rivals') {
    body = <RivalsView data={data} onMarkSeen={markSeen} marking={marking} />;
  } else if (view === 'waivers') {
    body = <WaiversView data={data} setWaivers={(w) => setData((d) => ({ ...d, waivers: w }))} />;
  } else if (view === 'fillers') {
    body = <FillersView data={data} setFillers={(f) => setData((d) => ({ ...d, fillers: f }))} />;
  } else if (view === 'whatif') {
    body = <WhatIfView data={data} sims={sims} />;
  } else if (view === 'analysis') {
    body = <AnalysisView data={data} setTiers={(x) => setData((d) => ({ ...d, tiers: x }))} />;
  } else if (view === 'drafts') {
    body = <DraftsView data={data} />;
  } else if (view === 'verify') {
    body = <VerifyView data={data} />;
  } else if (view === 'settings') {
    body = (
      <SettingsView
        data={data}
        sims={sims}
        setSims={setSims}
        busy={busy}
        onSaved={() => refresh()}
        onForceSync={() => refresh({ force: true })}
      />
    );
  } else {
    body = <RaceView data={data} />;
  }

  return (
    <div className="app">
      <TitleBar
        views={views}
        view={view}
        setView={setView}
        busy={busy}
        progress={progress}
        data={data}
        error={error}
        onRefresh={refreshView}
        refreshTitle={
          view === 'live'
            ? "Pull this week's points, game clocks and rosters, then recompute (Cmd+R)"
            : 'Sync with Sleeper and recompute (Cmd+R)'
        }
      />
      <main className={`main${busy && data ? ' refreshing' : ''}`}>
        {(error || data?.sync_error) && (
          <div className="view" style={{ paddingBottom: 0 }}>
            {error && <div className="banner">{error}</div>}
            {!error && data?.sync_error && (
              <div className="banner warn">Sync failed ({data.sync_error}); showing cached data.</div>
            )}
          </div>
        )}
        <ErrorBoundary resetKey={`${view}|${data?.generated_at || ''}`}>{body}</ErrorBoundary>
      </main>
    </div>
  );
}
