import { useMemo, useState } from 'react';
import { Card } from '../components/bits.jsx';
import { runEngine } from '../lib/engine.js';
import { pct, pts, signed, weeksLabel } from '../lib/format.js';

const MAX_RESULTS = 60;

export default function WhatIfView({ data, sims }) {
  const me = data.race.me;
  const names = data.rivals.teams;
  const values = data.whatif.values;
  const rest = data.whatif.rest;
  const pool = data.players;
  const mine = useMemo(() => new Set(data.rosters[String(me)] || []), [data, me]);
  const byId = useMemo(() => new Map(pool.map((p) => [p.pid, p])), [pool]);
  const [drops, setDrops] = useState([]);
  const [adds, setAdds] = useState([]);
  const [query, setQuery] = useState('');
  const [onlyFree, setOnlyFree] = useState(false);
  const [result, setResult] = useState(null);
  const [ranFor, setRanFor] = useState('');
  const [running, setRunning] = useState(false);
  const [err, setErr] = useState(null);

  const key = `${drops.join(',')}|${adds.join(',')}`;
  const toggle = (list, setList, pid) => setList(list.includes(pid) ? list.filter((x) => x !== pid) : [...list, pid]);

  const matches = useMemo(() => {
    const q = query.trim().toLowerCase();
    return pool
      .filter((p) => !mine.has(p.pid) && (!onlyFree || p.owner == null))
      .filter((p) => !q || p.name.toLowerCase().includes(q) || (p.team || '').toLowerCase() === q || p.pos.toLowerCase() === q)
      .slice(0, MAX_RESULTS);
  }, [pool, mine, query, onlyFree]);

  const run = async () => {
    setErr(null);
    setRunning(true);
    try {
      const args = ['whatif', '--sims', String(Math.min(sims, 3000))];
      if (drops.length) args.push('--drop', drops.join(','));
      if (adds.length) args.push('--add', adds.join(','));
      setResult(await runEngine(args, 'whatif'));
      setRanFor(key);
    } catch (e) {
      setErr(String(e));
    } finally {
      setRunning(false);
    }
  };

  const playerName = (pid) => byId.get(pid)?.name || values.find((v) => v.pid === pid)?.name || pid;
  const hasMoves = drops.length + adds.length > 0;

  return (
    <div className="view">
      <Card
        title="Moves"
        sub={`effect on your projected Max PF, ${weeksLabel(rest)}`}
        actions={
          <>
            <button className="btn ghost" onClick={() => { setDrops([]); setAdds([]); }} disabled={!hasMoves || running}>
              Clear
            </button>
            <button className="btn primary" onClick={run} disabled={!hasMoves || running}>
              {running ? 'Running...' : 'Run'}
            </button>
          </>
        }
      >
        <div className="chips">
          {!hasMoves && <span className="muted">Drop players from your roster or add others below, then Run.</span>}
          {drops.map((pid) => (
            <span className="chip" key={`d${pid}`}>
              Drop {playerName(pid)}
              <button onClick={() => toggle(drops, setDrops, pid)} title="Remove">x</button>
            </span>
          ))}
          {adds.map((pid) => (
            <span className="chip" key={`a${pid}`}>
              Add {playerName(pid)}
              {byId.get(pid)?.owner != null ? <span className="muted">(trade with {names[String(byId.get(pid).owner)]})</span> : null}
              <button onClick={() => toggle(adds, setAdds, pid)} title="Remove">x</button>
            </span>
          ))}
        </div>
        {err && <div className="banner" style={{ marginTop: 10 }}>{err}</div>}
        {result && <Result result={result} stale={ranFor !== key} />}
      </Card>

      <div className="row">
        <Card title="Your roster" sub="drop value: projected Max PF lost if you drop only him">
          <div className="tbl-wrap">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Player</th>
                  <th>Pos</th>
                  <th>Team</th>
                  <th className="num">Drop value</th>
                  <th className="num">Rest proj</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {values.map((v) => (
                  <tr key={v.pid}>
                    <td className="nowrap">
                      {v.name}
                      {v.injury ? <span className="muted"> {v.injury}</span> : null}
                    </td>
                    <td>{v.pos}</td>
                    <td>{v.team || 'FA'}</td>
                    <td className="num">{pts(v.value, 1)}</td>
                    <td className="num">{pts(v.ros, 1)}</td>
                    <td className="num">
                      <button className="btn small" onClick={() => toggle(drops, setDrops, v.pid)}>
                        {drops.includes(v.pid) ? 'Undo' : 'Drop'}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="note">
            Values are for one player at a time. Dropping several depth players together can cost more than their values
            add up to, since the next man up runs out: run the combination to see it.
          </p>
        </Card>

        <Card
          title="Add players"
          sub="free agents and other teams' players"
          actions={
            <div className="checks">
              <label>
                <input type="checkbox" checked={onlyFree} onChange={(e) => setOnlyFree(e.target.checked)} />
                Free agents only
              </label>
            </div>
          }
        >
          <div className="search">
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search by name, team (KC) or position (QB)"
              spellCheck={false}
            />
          </div>
          <div className="tbl-wrap">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Player</th>
                  <th>Pos</th>
                  <th>Team</th>
                  <th>On</th>
                  <th className="num">Rest proj</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {matches.map((p) => (
                  <tr key={p.pid}>
                    <td className="nowrap">
                      {p.name}
                      {p.injury ? <span className="muted"> {p.injury}</span> : null}
                    </td>
                    <td>{p.pos}</td>
                    <td>{p.team || 'FA'}</td>
                    <td className="nowrap">{p.owner == null ? 'free agent' : names[String(p.owner)]}</td>
                    <td className="num">{pts(p.ros, 1)}</td>
                    <td className="num">
                      <button className="btn small" onClick={() => toggle(adds, setAdds, p.pid)}>
                        {adds.includes(p.pid) ? 'Undo' : 'Add'}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      </div>
    </div>
  );
}

function Result({ result, stale }) {
  const d = result;
  const mc = d.mc && !d.mc.skipped ? d.mc : null;
  return (
    <div style={{ marginTop: 12, opacity: stale ? 0.55 : 1 }}>
      {stale && <p className="note">The moves changed since this run. Run again to update.</p>}
      {d.warnings.map((w, i) => (
        <div className="banner warn" key={i} style={{ marginBottom: 6 }}>
          {w}
        </div>
      ))}
      <div className="scroll-x">
        <table className="tbl">
          <thead>
            <tr>
              <th />
              {d.rest.map((w) => (
                <th key={w} className="num">
                  W{w}
                </th>
              ))}
              <th className="num">Rest</th>
              <th className="num">Final</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Before</td>
              {d.before.weekly.map((v, i) => (
                <td key={i} className="num">
                  {pts(v, 1)}
                </td>
              ))}
              <td className="num">{pts(d.before.rest, 1)}</td>
              <td className="num">{pts(d.before.final)}</td>
            </tr>
            <tr>
              <td>After</td>
              {d.after.weekly.map((v, i) => (
                <td key={i} className="num">
                  {pts(v, 1)}
                </td>
              ))}
              <td className="num">{pts(d.after.rest, 1)}</td>
              <td className="num">{pts(d.after.final)}</td>
            </tr>
            <tr className="sum">
              <td>Change</td>
              {d.diff.weekly.map((v, i) => (
                <td key={i} className="num">
                  {signed(v, 1)}
                </td>
              ))}
              <td className="num">{signed(d.diff.rest, 1)}</td>
              <td />
            </tr>
          </tbody>
        </table>
      </div>
      {mc && (
        <p className="note">
          Monte Carlo ({mc.n} runs): chance you finish lowest {pct(mc.before.p_lowest)} before, {pct(mc.after.p_lowest)} after.
          Simulated Max PF for the rest: {pts(mc.before.rest_mean, 1)} before, {pts(mc.after.rest_mean, 1)} after.{' '}
          {d.rivals
            .map((r) => `Below ${r.team}: ${pct(mc.before.p_below[String(r.roster_id)])} -> ${pct(mc.after.p_below[String(r.roster_id)])}.`)
            .join(' ')}
        </p>
      )}
    </div>
  );
}
