import { when } from '../lib/format.js';

export default function TitleBar({ views, view, setView, busy, progress, data, error, onRefresh, refreshTitle }) {
  const lg = data?.race?.league;
  const synced = data?.status?.sync?.at;
  let state = '';
  if (busy) state = progress || 'Working';
  else if (error) state = 'Last refresh failed';
  else if (lg) {
    const wk = lg.leg > lg.last_scored ? `week ${lg.leg} in progress` : `week ${lg.leg}`;
    state = `${lg.name} ${lg.season}, ${wk}${synced ? `, synced ${when(synced)}` : ''}`;
  }
  return (
    <div className="titlebar" data-tauri-drag-region>
      <span className="brand" data-tauri-drag-region>
        Sleeper League
      </span>
      <div className="seg">
        {views.map((v, i) => (
          <button key={v.id} className={view === v.id ? 'on' : ''} onClick={() => setView(v.id)} title={`Cmd+${(i + 1) % 10}`}>
            {v.label}
            {v.count ? <span className="count">{v.count}</span> : null}
          </button>
        ))}
      </div>
      <div className="spacer" data-tauri-drag-region />
      <span className="sync-state" data-tauri-drag-region title={state}>
        {busy && <span className="spinner" />}
        {state}
      </span>
      <button className="btn" onClick={onRefresh} disabled={busy} title={refreshTitle}>
        Refresh
      </button>
    </div>
  );
}
