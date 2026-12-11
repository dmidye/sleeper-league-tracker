import { useState } from 'react';
import { Card } from '../components/bits.jsx';
import { runEngine } from '../lib/engine.js';
import { pct, pts, weeksLabel } from '../lib/format.js';
import { useLocalStorage } from '../lib/useLocalStorage.js';

export default function FillersView({ data, setFillers }) {
  const f = data.fillers;
  const positions = Object.keys(f.positions);
  const [pos, setPos] = useLocalStorage('sl.fillers.pos', positions[0] || 'QB');
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState(null);
  const rows = f.positions[pos] || [];
  const ir = f.ir_slots;

  const loadBye = async (week) => {
    setErr(null);
    setLoading(true);
    try {
      const args = ['fillers', '--no-sync'];
      if (week) args.push('--bye-week', String(week));
      setFillers(await runEngine(args, 'fillers'));
    } catch (e) {
      setErr(String(e));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="view">
      <Card
        title="Zero fillers"
        sub="free agents on NFL teams who will not score"
        actions={
          <div className="seg">
            {positions.map((p) => (
              <button key={p} className={pos === p ? 'on' : ''} onClick={() => setPos(p)}>
                {p} <span className="muted">{f.positions[p].length}</span>
              </button>
            ))}
          </div>
        }
      >
        <p className="note" style={{ marginTop: 0 }}>
          Your IR slots: {ir.used} of {ir.total} used, {ir.open} open. IR-eligible statuses in this league:{' '}
          {ir.eligible_statuses.join(', ')}. Ranked by how sure the zero is, using Sleeper's projections for{' '}
          {weeksLabel(f.rest)}: season-ending first, then out all season, then players with no projection but no
          designation (a healthy scratch can be activated), then later returns.
        </p>
        <div className="tbl-wrap" style={{ marginTop: 10 }}>
          <table className="tbl">
            <thead>
              <tr>
                <th>Player</th>
                <th>Team</th>
                <th>Status</th>
                <th>Zero for</th>
                <th className="num">Rest proj</th>
                <th>IR slot</th>
                <th>Injury</th>
                <th>Since</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.pid}>
                  <td className="nowrap">{r.name}</td>
                  <td>{r.team}</td>
                  <td>{r.injury || r.status}</td>
                  <td className="nowrap">{r.certainty}</td>
                  <td className="num">{pts(r.ros, 1)}</td>
                  <td>{r.ir_eligible ? 'yes' : 'no'}</td>
                  <td>{[r.body_part, r.notes].filter(Boolean).join(' - ')}</td>
                  <td className="nowrap muted">{r.injury_start || ''}</td>
                </tr>
              ))}
              {!rows.length && (
                <tr>
                  <td colSpan={8} className="muted">
                    None.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </Card>

      {pos === 'QB' && f.deep_qbs.length > 0 && (
        <Card title="Healthy deep-backup QBs" sub="QB3 or lower on the depth chart, projected 0">
          {f.qb_rates?.['QB3+'] != null && (
            <p className="note" style={{ marginTop: 0 }}>
              Zero-projected QB3s and deeper scored in {pct(f.qb_rates['QB3+'])} of weeks this season, QB1-2s in{' '}
              {pct(f.qb_rates['QB1-2'])}. A safer QB filler than a QB2 when no injured QB fits.
            </p>
          )}
          <table className="tbl" style={{ maxWidth: 520, marginTop: 8 }}>
            <thead>
              <tr>
                <th>Player</th>
                <th>Team</th>
                <th className="num">Depth</th>
              </tr>
            </thead>
            <tbody>
              {f.deep_qbs.map((r) => (
                <tr key={r.pid}>
                  <td>{r.name}</td>
                  <td>{r.team}</td>
                  <td className="num">QB{r.depth}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      <Card
        title="On bye"
        sub="healthy free agents who score 0 that week only"
        actions={
          <select
            value={f.bye?.week || ''}
            onChange={(e) => loadBye(Number(e.target.value) || null)}
            disabled={loading}
            className="btn"
          >
            <option value="">Pick a week</option>
            {f.rest.map((w) => (
              <option key={w} value={w}>
                Week {w}
              </option>
            ))}
          </select>
        }
      >
        {err && <div className="banner">{err}</div>}
        {loading && <div className="muted">Loading...</div>}
        {!loading && !f.bye && <div className="muted">Pick a week to list them.</div>}
        {!loading && f.bye && (
          <>
            <p className="note" style={{ marginTop: 0 }}>
              Week {f.bye.week} byes: {f.bye.teams.join(' ') || 'none'}. Lowest rest-of-season projection first.
            </p>
            <div className="row" style={{ marginTop: 8 }}>
              {Object.entries(f.bye.players).map(([p, list]) => (
                <div key={p}>
                  <div className="dim" style={{ marginBottom: 4 }}>
                    {p} ({list.length})
                  </div>
                  <table className="tbl">
                    <tbody>
                      {list.slice(0, 10).map((r) => (
                        <tr key={r.pid}>
                          <td>{r.name}</td>
                          <td>{r.team}</td>
                          <td className="num">{pts(r.ros, 1)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ))}
            </div>
          </>
        )}
      </Card>
    </div>
  );
}
