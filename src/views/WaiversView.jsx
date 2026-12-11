import { useState } from 'react';
import { Card } from '../components/bits.jsx';
import { runEngine } from '../lib/engine.js';
import { pts, signed } from '../lib/format.js';
import { useLocalStorage } from '../lib/useLocalStorage.js';

const REASONS = [
  { id: 'all', label: 'All' },
  { id: 'opening', label: 'Openings' },
  { id: 'work', label: 'More work' },
  { id: 'big', label: 'Big games' },
  { id: 'projected', label: 'Projected up' },
  { id: 'rookie', label: 'Rookies' },
];

/** A Max PF rise this size or more is worth a warning: in the race, more Max PF is worse. */
const MAX_PF_WARN = 0.5;

export default function WaiversView({ data, setWaivers }) {
  const w = data.waivers;
  const [reason, setReason] = useLocalStorage('sl.waivers.reason', 'all');
  const [pos, setPos] = useLocalStorage('sl.waivers.pos', 'all');
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState(null);

  const loadWeek = async (week) => {
    setErr(null);
    setLoading(true);
    try {
      setWaivers(await runEngine(['waivers', '--no-sync', '--week', String(week)], 'waivers'));
    } catch (e) {
      setErr(String(e));
    } finally {
      setLoading(false);
    }
  };

  if (!w) return null;
  const positions = ['all', ...['QB', 'RB', 'WR', 'TE'].filter((p) => w.players.some((r) => r.pos === p))];
  const matches = (r) =>
    (pos === 'all' || r.pos === pos) &&
    (reason === 'all' || (reason === 'rookie' ? r.rookie : r.reasons.some((x) => x.kind === reason || (reason === 'work' && x.kind === 'started'))));
  const rows = w.players.filter(matches);
  const g = w.games;
  const weeks = Array.from({ length: Math.max(1, w.leg) }, (_, i) => i + 1);

  return (
    <div className="view">
      <Card
        title="Waiver wire"
        sub={`free agents worth a look after week ${w.week}'s games`}
        actions={
          <select value={w.week} onChange={(e) => loadWeek(Number(e.target.value))} disabled={loading} className="btn">
            {weeks.map((n) => (
              <option key={n} value={n}>
                Week {n}
              </option>
            ))}
          </select>
        }
      >
        {err && <div className="banner">{err}</div>}
        <p className="note" style={{ marginTop: 0 }}>
          {g.finished} of {g.total} games final
          {g.pending_teams.length ? `; still to play: ${g.pending_teams.join(' ')}` : ''}. Each free agent is compared
          with his team's previous three games: openings (a starter at his position got hurt), more carries and
          targets or snaps, a big game against his projection, a jump in next week's projection, a free-agent QB who
          started, and Sleeper's most-added players today.
        </p>
        {!w.snaps_in && (
          <p className="note">
            Snap counts for week {w.week} are not in yet (Sleeper adds them a day or so after the games), so this
            week's work is judged by carries, targets and pass attempts.
          </p>
        )}
        <p className="note">
          Your roster: {w.roster.active} of {w.roster.limit} active spots used
          {w.faab ? `; FAAB left $${w.faab.left} of $${w.faab.budget}` : ''}. Max PF is what adding him does to your
          projected Max PF per week for the rest of the regular season; in the race, more is worse.
        </p>

        <div className="chips" style={{ marginTop: 10 }}>
          <div className="seg">
            {REASONS.map((r) => (
              <button key={r.id} className={reason === r.id ? 'on' : ''} onClick={() => setReason(r.id)}>
                {r.label}
              </button>
            ))}
          </div>
          <div className="seg">
            {positions.map((p) => (
              <button key={p} className={pos === p ? 'on' : ''} onClick={() => setPos(p)}>
                {p === 'all' ? 'All' : p}
              </button>
            ))}
          </div>
        </div>

        {loading && <div className="muted" style={{ marginTop: 10 }}>Loading...</div>}
        {!loading && (
          <div className="tbl-wrap" style={{ marginTop: 10, maxHeight: 640 }}>
            <table className="tbl">
              <thead>
                <tr>
                  <th>Player</th>
                  <th>Why</th>
                  <th>Week {w.week}</th>
                  <th className="num">Next</th>
                  <th className="num">Rest</th>
                  <th className="num">Max PF</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.pid}>
                    <td className="nowrap">
                      <div>
                        {r.name}
                        {r.rookie && (
                          <>
                            {' '}
                            <span className="chip">rookie</span>
                          </>
                        )}
                      </div>
                      <div className="muted">
                        {r.pos} {r.team}
                        {r.age ? `, ${r.age}` : ''}
                        {r.injury ? `, ${r.injury}${r.body_part ? ` (${r.body_part})` : ''}` : ''}
                      </div>
                    </td>
                    <td>
                      {r.reasons
                        .filter((x) => x.kind !== 'rookie')
                        .map((x, i) => (
                          <div key={i}>
                            <span className="dim">{x.label}:</span> {x.text}
                          </div>
                        ))}
                    </td>
                    <td className="nowrap">{weekLine(r)}</td>
                    <td className="num nowrap">
                      {r.next_week ? pts(r.next_proj, 1) : '-'}
                      {r.next_week ? <div className="muted">wk {r.next_week}</div> : null}
                    </td>
                    <td className="num">{pts(r.rest_proj, 1)}</td>
                    <td className="num nowrap">
                      {r.max_pf.per_week >= MAX_PF_WARN ? (
                        <span className="chip bad" title="Adding him raises your Max PF: bad for the race">
                          <span className="dot" />
                          {signed(r.max_pf.per_week, 1)}/wk
                        </span>
                      ) : (
                        <span className="muted">{signed(r.max_pf.per_week, 1)}/wk</span>
                      )}
                    </td>
                  </tr>
                ))}
                {!rows.length && (
                  <tr>
                    <td colSpan={6} className="muted">
                      Nobody stands out{reason !== 'all' || pos !== 'all' ? ' with these filters' : ''}.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card title="Openings" sub={`starters hurt in week ${w.week}, and who is next`}>
        {w.openings.length === 0 ? (
          <div className="muted">No starter got hurt.</div>
        ) : (
          <table className="tbl">
            <thead>
              <tr>
                <th>Team</th>
                <th>Starter</th>
                <th>What happened</th>
                <th>Next up</th>
              </tr>
            </thead>
            <tbody>
              {w.openings.map((o) => (
                <tr key={`${o.team}-${o.pos}-${o.starter.pid}`}>
                  <td className="nowrap">
                    {o.team} {o.pos}
                  </td>
                  <td className="nowrap">
                    {o.starter.name}
                    <div className="muted">{o.starter.owner || 'free agent'}</div>
                  </td>
                  <td>
                    {o.how}
                    {o.starter.body_part ? `, ${o.starter.body_part}` : ''}
                    <div className="muted">
                      work {fmtWork(o.starter.work)} this week, averaged {pts(o.starter.work_before, 1)}
                    </div>
                  </td>
                  <td>
                    {o.next.length === 0 && <span className="muted">nobody clear</span>}
                    {o.next.map((n) => (
                      <div key={n.pid}>
                        {n.name}{' '}
                        <span className={n.owner ? 'muted' : ''}>({n.owner || 'free agent'})</span>
                        <span className="muted">
                          {' '}
                          work {fmtWork(n.work)}, averaged {pts(n.work_before, 1)}
                        </span>
                      </div>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="note">
          A starter averaged at least 45% (RB) to 70% (QB) of his team's snaps in its previous three games, or led his
          position in work. Work is carries and targets; for a QB, pass attempts and carries.
        </p>
      </Card>
    </div>
  );
}

function fmtWork(x) {
  return x == null ? '-' : String(Math.round(x));
}

/** "14.5 pts (proj 4.3), 6 car 2 tgt, 41% snaps" for the week reviewed. */
function weekLine(r) {
  const k = r.week;
  if (!r.played || !k) return <span className="muted">did not play</span>;
  const parts = [];
  if (r.pos === 'QB') parts.push(`${Math.round(k.pass_att)} att`);
  if (k.carries) parts.push(`${Math.round(k.carries)} car`);
  if (k.targets) parts.push(`${Math.round(k.targets)} tgt`);
  return (
    <>
      <div>
        {pts(k.pts, 1)} pts <span className="muted">(proj {pts(k.proj, 1)})</span>
      </div>
      <div className="muted">
        {parts.join(' ') || 'no touches'}
        {k.snap_share != null ? `, ${Math.round(k.snap_share * 100)}% snaps` : ''}
      </div>
    </>
  );
}
