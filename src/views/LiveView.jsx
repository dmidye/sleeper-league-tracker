import { useState } from 'react';
import { Card, Empty, Team } from '../components/bits.jsx';
import { teamColors } from '../lib/colors.js';
import { pct1, pts, signed, when } from '../lib/format.js';

/** Draft slot for a 0-based place among the race teams: 0 -> "1.01". */
const pick = (k) => `1.${String(k + 1).padStart(2, '0')}`;

export default function LiveView({ data }) {
  const r = data.race;
  const wk = r.week;
  if (!wk) {
    return (
      <div className="view">
        <Empty>No regular-season weeks left.</Empty>
      </div>
    );
  }
  const colors = teamColors(r.me, r.rivals);
  const name = (rid) => r.teams[String(rid)].team;
  const teamCell = (rid) => <Team name={name(rid)} color={colors[rid]} you={rid === r.me} />;
  const now = wk.checkpoints.length ? wk.checkpoints[wk.checkpoints.length - 1] : null;
  const last = wk.order_now[wk.order_now.length - 1];

  return (
    <div className="view">
      <GamesCard r={r} wk={wk} />
      <div className="row3">
        {wk.order.map((rid, k) => (
          <PickCard key={rid} r={r} wk={wk} rid={rid} place={k} now={now} name={name} teamCell={teamCell} />
        ))}
      </div>
      <p className="note" style={{ marginTop: 0 }}>
        Non-playoff teams draft by lowest Max PF. Picks 1.01-{pick(wk.order.length - 1)} assume all {wk.order.length} miss
        the playoffs ({wk.draft.playoff_teams} of {wk.draft.teams} make them) and finish below every other non-playoff
        team.
        {wk.next_up &&
          ` Lowest Max PF outside them now: ${name(wk.next_up.roster_id)} ${pts(wk.next_up.now)}, ${pts(wk.next_up.above)} above ${name(last)}.`}
      </p>
      {wk.lineups?.weeks.length > 0 && <LineupsCard r={r} wk={wk} teamCell={teamCell} />}
      {wk.checkpoints.length > 0 && <TimelineCard r={r} wk={wk} teamCell={teamCell} />}
      <div className="row3">
        {wk.order.map((rid) => (
          <PlayersCard key={rid} r={r} wk={wk} rid={rid} teamCell={teamCell} name={name} />
        ))}
      </div>
      <p className="note" style={{ marginTop: 0 }}>
        Dimmed players are not in their team's best lineup if the rest of the week goes to projection. +/- is points
        against projection; for a game under way, the points so far plus the projection for the time left.
      </p>
    </div>
  );
}

function GamesCard({ r, wk }) {
  const c = wk.counts;
  const byLabel = Object.fromEntries(wk.games.map((g) => [g.label, g]));
  return (
    <Card
      title={`Week ${wk.week}`}
      sub={`as of ${when(r.generated_at)}`}
      actions={
        <span className="dim">
          {c.final} final, {c.live} under way, {c.pre} to play
        </span>
      }
    >
      <div className="windows">
        {wk.windows.map((w) => (
          <div className="window" key={w.label}>
            <span className="dim nowrap">{w.label}</span>
            <div className="chips">
              {w.games.map((label) => {
                const g = byLabel[label];
                const status = g.state === 'final' ? 'Final' : g.state === 'live' ? g.clock || 'Under way' : '';
                return (
                  <span key={label} className={`chip${g.state === 'live' ? ' new' : ''}`}>
                    {label}
                    {status && <span className={g.state === 'final' ? 'muted' : ''}>{status}</span>}
                  </span>
                );
              })}
            </div>
          </div>
        ))}
      </div>
      <p className="note">
        Max PF now is Sleeper's total through week {wk.last_scored} plus each team's best lineup from the points scored so
        far this week, games under way included. The odds count a game under way as the points so far plus the projection
        for the time left, and games not started at their projections.
        {c.live > 0 && !wk.clock && ' No game clock from ESPN right now, so games under way count at their projections.'}
      </p>
    </Card>
  );
}

function PickCard({ r, wk, rid, place, now, name, teamCell }) {
  const t = wk.teams[String(rid)];
  const chances = now ? now.picks[String(rid)] : null;
  const k = t.place_now;
  const order = wk.order_now;
  const neighbor =
    k > 0
      ? `${pts(t.now - wk.teams[String(order[k - 1])].now)} above ${name(order[k - 1])}`
      : order.length > 1
        ? `${pts(wk.teams[String(order[1])].now - t.now)} below ${name(order[1])}`
        : '';
  return (
    <section className="card">
      <div className="pick-head">
        <span className="pick-no">{pick(place)}</span>
        <span className="dim">{chances ? `${pct1(chances[place])} chance at season end` : 'projected'}</span>
      </div>
      <div className="pick-team">{teamCell(rid)}</div>
      <div className="stat-label" style={{ marginTop: 10 }}>
        Max PF now
      </div>
      <div className="stat-value">{pts(t.now)}</div>
      <div className="stat-sub">
        {pts(t.official)} through week {wk.last_scored} + {pts(t.so_far)} so far in week {wk.week}
      </div>
      <div className="kv pick-kv">
        <div>If it ended now</div>
        <div>
          {pick(k)}
          {neighbor && <span className="dim">, {neighbor}</span>}
        </div>
        <div>Season-end pick</div>
        <div>{chances ? chances.map((p, i) => `${pick(i)} ${pct1(p)}`).join(', ') : '-'}</div>
        <div>Week {wk.week}</div>
        <div>
          {pts(t.so_far)} so far{now ? `, about ${pts(now.week_mean[String(rid)], 1)} expected` : ''}
        </div>
        {t.owner !== rid && (
          <>
            <div>Pick owner</div>
            <div>{name(t.owner)} holds this team's {wk.draft.season} 1st</div>
          </>
        )}
      </div>
    </section>
  );
}

function LineupsCard({ r, wk, teamCell }) {
  const L = wk.lineups;
  const [picked, setPicked] = useState(null);
  const week = L.weeks.includes(picked) ? picked : L.weeks[L.weeks.length - 1];
  const live = week === L.live_week;
  const status = (p) => {
    if (p.state === 'final') return 'Final';
    if (p.state === 'live') return p.clock || 'Under way';
    if (p.state === 'pre') return 'To play';
    return 'Bye';
  };
  return (
    <Card
      title="Who counted toward Max PF"
      sub={live ? `week ${week} so far, from the points scored up to now` : `week ${week}, final`}
      actions={
        <div className="seg">
          {L.weeks.map((w) => (
            <button key={w} className={w === week ? 'on' : ''} onClick={() => setPicked(w)}>
              W{w}
              {w === L.live_week ? ' so far' : ''}
            </button>
          ))}
        </div>
      }
    >
      <div className="row3">
        {wk.order.map((rid) => {
          const lu = L.teams[String(rid)][String(week)];
          return (
            <div key={rid}>
              <div className="lineup-head">
                {teamCell(rid)}
                <span className="num">{pts(lu.total)}</span>
              </div>
              <table className="tbl">
                <tbody>
                  {lu.slots.map((s, i) => (
                    <tr key={i}>
                      <td className="muted slot">{s.slot}</td>
                      {s.pid ? (
                        <>
                          <td className="nowrap">
                            {s.short} <span className="muted">{s.pos}</span>
                          </td>
                          {live && <td className="dim nowrap">{status(s)}</td>}
                          <td className="num">{pts(s.points)}</td>
                        </>
                      ) : (
                        <>
                          <td className="muted">empty</td>
                          {live && <td />}
                          <td className="num">{pts(0)}</td>
                        </>
                      )}
                    </tr>
                  ))}
                  <tr className="sum">
                    <td colSpan={live ? 3 : 2}>Max PF{live ? ' so far' : ''}</td>
                    <td className="num">{pts(lu.total)}</td>
                  </tr>
                </tbody>
              </table>
              <p className="note">
                {lu.bench.length
                  ? `Did not count: ${lu.bench.map((b) => `${b.short} ${pts(b.points, 1)}`).join(', ')}`
                  : 'Nobody else scored'}
                {lu.bench_zero ? `; ${lu.bench_zero} more at 0${live ? ' so far' : ''}.` : '.'}
              </p>
            </div>
          );
        })}
      </div>
      <p className="note">
        Max PF is each week's best possible lineup from the whole roster (bench, IR and taxi included), picked after the
        games. These players' points are the week's Max PF.{' '}
        {live
          ? 'This week it is the best lineup from the points so far, so it changes as games are played: refresh to update it.'
          : r.check.n_ok === r.check.n
            ? "Scored weeks match Sleeper's Max PF to the cent."
            : 'Some teams do not match Sleeper; see Verify.'}
      </p>
    </Card>
  );
}

function TimelineCard({ r, wk, teamCell }) {
  const marks = wk.checkpoints;
  const first = marks[0];
  const lastMark = marks[marks.length - 1];
  const live = new Set(wk.games.filter((g) => g.state === 'live').map((g) => g.label));
  const gamesCell = (m) => {
    const lv = m.games.filter((g) => live.has(g)).length;
    return lv ? `${m.games.length - lv} + ${lv} under way` : String(m.games.length);
  };
  return (
    <Card
      title={`How week ${wk.week} has moved things`}
      sub={`season-end odds from ${wk.n} simulated seasons per row, today's rosters`}
    >
      <div className="scroll-x">
        <table className="tbl">
          <thead>
            <tr className="th-group">
              <th colSpan={3} />
              <th colSpan={r.rivals.length} className="num">
                Their lead over you at season end
              </th>
              <th colSpan={wk.order.length} className="num">
                Expected week {wk.week} Max PF
              </th>
            </tr>
            <tr>
              <th>Point in the week</th>
              <th className="num">Games</th>
              <th className="num">Your 1.01 chance</th>
              {r.rivals.map((rid) => (
                <th key={rid} className="num">
                  {teamCell(rid)}
                </th>
              ))}
              {wk.order.map((rid) => (
                <th key={rid} className="num">
                  {teamCell(rid)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {marks.map((m) => (
              <tr key={m.key}>
                <td className="nowrap">{m.label}</td>
                <td className="num">{gamesCell(m)}</td>
                <td className="num">{pct1(m.p_lowest)}</td>
                {r.rivals.map((rid) => (
                  <td key={rid} className="num">
                    {pts(m.lead[String(rid)], 1)}
                  </td>
                ))}
                {wk.order.map((rid) => (
                  <td key={rid} className="num">
                    {pts(m.week_mean[String(rid)], 1)}
                  </td>
                ))}
              </tr>
            ))}
            {marks.length > 1 && (
              <tr className="sum">
                <td>Change so far</td>
                <td />
                <td className="num">{signed((lastMark.p_lowest - first.p_lowest) * 100, 1)}%</td>
                {r.rivals.map((rid) => (
                  <td key={rid} className="num">
                    {signed(lastMark.lead[String(rid)] - first.lead[String(rid)], 1)}
                  </td>
                ))}
                {wk.order.map((rid) => (
                  <td key={rid} className="num">
                    {signed(lastMark.week_mean[String(rid)] - first.week_mean[String(rid)], 1)}
                  </td>
                ))}
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <p className="note">
        Each row simulates the rest of the season from the week as it stood at that point. All rows use today's rosters,
        so only the games differ between them. Their lead over you is the median of their season-end Max PF minus yours:
        the bigger, the safer your 1.01. Expected week {wk.week} Max PF is the average of the simulated weeks.
      </p>
    </Card>
  );
}

const GROUPS = [
  ['final', 'Final'],
  ['live', 'Under way'],
  ['pre', 'To play'],
  ['bye', 'Bye or no game'],
];

function PlayersCard({ r, wk, rid, teamCell, name }) {
  const t = wk.teams[String(rid)];
  const [allMoves, setAllMoves] = useState(false);
  const moves = allMoves ? t.moves : t.moves.slice(-4);
  const status = (p) => {
    if (p.state === 'final') return 'Final';
    if (p.state === 'live') return p.out ? 'Out' : p.clock || 'Under way';
    if (p.state === 'pre') return p.when || '';
    return 'Bye';
  };
  return (
    <Card title={teamCell(rid)} sub={`week ${wk.week}: ${pts(t.so_far)} so far`}>
      <table className="tbl">
        <thead>
          <tr>
            <th>Player</th>
            <th>Status</th>
            <th className="num">Pts</th>
            <th className="num">Proj</th>
            <th className="num">+/-</th>
          </tr>
        </thead>
        <tbody>
          {GROUPS.map(([state, label]) => {
            const rows = t.players.filter((p) => p.state === state);
            if (!rows.length) return null;
            return [
              <tr key={state} className="group">
                <td colSpan={5}>{label}</td>
              </tr>,
              ...rows.map((p) => (
                <tr key={p.pid} className={p.lineup ? '' : 'bench'}>
                  <td className="nowrap">
                    {p.short} <span className="muted">{p.pos}</span>
                  </td>
                  <td className="nowrap">{status(p)}</td>
                  <td className="num">{p.points == null ? '' : pts(p.points, 1)}</td>
                  <td className="num">{pts(p.proj, 1)}</td>
                  <td className="num">{p.state === 'final' || (p.state === 'live' && p.clock) ? signed(p.delta, 1) : ''}</td>
                </tr>
              )),
            ];
          })}
        </tbody>
      </table>
      {t.hidden > 0 && <p className="note">{t.hidden} more players with no projection and no points.</p>}
      {t.moves.length === 0 && <p className="note">No moves this week.</p>}
      {t.moves.length > 0 && (
        <div className="moves">
          <div className="stat-label">Moves this week ({t.moves.length})</div>
          {moves.map((m, i) => (
            <div key={i}>
              <span className="dim">{when(m.at)}</span> {describe(m, name)}
            </div>
          ))}
          {t.moves.length > 4 && (
            <button className="btn ghost small" onClick={() => setAllMoves(!allMoves)}>
              {allMoves ? 'Show the last 4' : `Show all ${t.moves.length}`}
            </button>
          )}
        </div>
      )}
    </Card>
  );
}

function describe(m, name) {
  const parts = [];
  if (m.adds.length) parts.push(`added ${m.adds.join(', ')}`);
  if (m.drops.length) parts.push(`dropped ${m.drops.join(', ')}`);
  if (m.picks_in.length) parts.push(`got ${m.picks_in.join(', ')}`);
  if (m.picks_out.length) parts.push(`gave ${m.picks_out.join(', ')}`);
  const trade = m.type === 'trade' ? `Trade with ${m.with.map(name).join(', ')}: ` : '';
  return `${trade}${parts.join('; ')}`;
}
