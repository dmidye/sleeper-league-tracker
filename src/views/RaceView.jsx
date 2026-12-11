import { useState } from 'react';
import GapChart, { GapTable } from '../components/GapChart.jsx';
import { Card, Stat, Team } from '../components/bits.jsx';
import { teamColors } from '../lib/colors.js';
import { pct, pts, signed, weeksLabel } from '../lib/format.js';

const ORDINAL = ['lowest', '2nd lowest', '3rd lowest', '4th lowest', '5th lowest'];

export default function RaceView({ data }) {
  const r = data.race;
  const lg = r.league;
  const me = r.me;
  const colors = teamColors(me, r.rivals);
  const team = (rid) => r.teams[String(rid)];
  const mc = r.mc && !r.mc.skipped ? r.mc : null;
  const rest = lg.rest;
  const teamCell = (rid) => <Team name={team(rid).team} color={colors[rid]} you={rid === me} />;

  return (
    <div className="view">
      <div className="kpis">
        <Stat
          hero
          label="Chance you finish with the lowest Max PF"
          value={mc ? pct(mc.p_lowest) : '-'}
          sub={mc ? `of the ${r.race.length} race teams, ${mc.n} simulated seasons` : r.mc?.skipped || 'No weeks left'}
        />
        <Stat label="Your Max PF" value={pts(team(me).ppts)} sub={`${team(me).record}, after week ${lg.last_scored}`} />
        {r.needs.map((n) => (
          <Stat
            key={n.roster_id}
            label={
              <span className="team">
                <span className="key" style={{ background: colors[n.roster_id] }} />
                {team(n.roster_id).team}
              </span>
            }
            value={n.gap > 0 ? `${pts(n.gap)} above` : `${pts(-n.gap)} below`}
            sub={
              rest.length
                ? `${n.gap > 0 ? `Average ${pts(n.per_week)} a week less` : 'Already below them'}` +
                  (mc ? `; finish below: ${pct(mc.margins[n.roster_id].p_below)}` : '')
                : ''
            }
          />
        ))}
      </div>

      {r.check.n_ok !== r.check.n && (
        <div className="banner">
          Recomputed Max PF matches Sleeper for only {r.check.n_ok} of {r.check.n} teams. Check the Verify tab before
          trusting these numbers.
        </div>
      )}

      {mc && r.gaps && mc.gaps && <GapCard r={r} mc={mc} colors={colors} team={team} />}

      {r.projection && <ProjectionCard r={r} teamCell={teamCell} team={team} />}
      {mc && <MonteCarloCard r={r} mc={mc} teamCell={teamCell} team={team} />}
      <div className="row">
        <WeeklyCard r={r} teamCell={teamCell} team={team} />
        {r.model_check && <ModelCheckCard r={r} teamCell={teamCell} />}
      </div>
      <DriversCard r={r} />
    </div>
  );
}

function GapCard({ r, mc, colors, team }) {
  const [asTable, setAsTable] = useState(false);
  const lg = r.league;
  const series = r.rivals.map((rid) => ({
    id: rid,
    name: team(rid).team,
    color: colors[rid],
    actual: r.gaps.actual[String(rid)],
    band: mc.gaps[String(rid)],
  }));
  return (
    <Card
      title="Race gap"
      sub="each rival's Max PF minus yours"
      actions={
        <div className="seg">
          <button className={asTable ? '' : 'on'} onClick={() => setAsTable(false)}>
            Chart
          </button>
          <button className={asTable ? 'on' : ''} onClick={() => setAsTable(true)}>
            Table
          </button>
        </div>
      }
    >
      <div className="legend">
        {series.map((s) => (
          <span key={s.id}>
            <span className="key line" style={{ background: s.color }} />
            {s.name}
          </span>
        ))}
        <span>Solid: scored weeks. Dashed: simulated median. Band: middle 80% of runs.</span>
      </div>
      {asTable ? (
        <GapTable series={series} end={lg.regular_season_end} last={lg.last_scored} />
      ) : (
        <GapChart series={series} end={lg.regular_season_end} last={lg.last_scored} />
      )}
      <p className="note">
        A line above 0 means that rival has more Max PF than you, which is where you want every rival by week{' '}
        {lg.regular_season_end}. Rosters are held as they are today.
      </p>
    </Card>
  );
}

function ProjectionCard({ r, teamCell, team }) {
  const p = r.projection;
  const lg = r.league;
  const live = lg.live_week;
  const byes = Object.entries(p.byes).filter(([, t]) => t.length);
  return (
    <Card title="Projection" sub="best lineup from Sleeper's projected points, today's rosters">
      <div className="scroll-x">
        <table className="tbl">
          <thead>
            <tr>
              <th>Team</th>
              {p.weeks.map((w) => (
                <th key={w} className="num">
                  W{w}
                  {w === live ? '*' : ''}
                </th>
              ))}
              <th className="num">Rest</th>
              <th className="num">Final</th>
            </tr>
          </thead>
          <tbody>
            {r.race.map((rid) => (
              <tr key={rid} className={rid === r.me ? 'me' : ''}>
                <td>{teamCell(rid)}</td>
                {p.rows[String(rid)].map((v, i) => (
                  <td key={i} className="num">
                    {pts(v, 1)}
                  </td>
                ))}
                <td className="num">{pts(p.rest[String(rid)], 1)}</td>
                <td className="num">{pts(p.final[String(rid)])}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {live && (
        <p className="note">
          * W{live} counts finished games at their points, games under way at the points so far plus the projection for
          the time left, and the rest at projection.
        </p>
      )}
      {p.breakeven.map((b) => (
        <p className="note" key={b.roster_id}>
          vs {team(b.roster_id).team}: projected to finish {pts(Math.abs(b.margin))} {b.margin < 0 ? 'below' : 'above'} them.
          That holds while they average more than {pts(b.need_per_week)} a week from here, if you score your projection.
          They averaged {pts(b.past_avg)} in weeks 1-{lg.last_scored} and project {pts(b.proj_avg)}.
        </p>
      ))}
      {byes.length > 0 && (
        <p className="note">
          Byes: {byes.map(([w, t]) => `W${w} ${t.join(' ')}`).join('; ')}.
        </p>
      )}
    </Card>
  );
}

function WeeklyCard({ r, teamCell }) {
  const wk = r.weekly;
  const live = r.league.live_week;
  const dc = wk.delta_check;
  return (
    <Card title="Weekly Max PF" sub="recomputed from matchups">
      <div className="scroll-x">
        <table className="tbl">
          <thead>
            <tr>
              <th>Team</th>
              {wk.weeks.map((w) => (
                <th key={w} className="num">
                  W{w}
                </th>
              ))}
              <th className="num">Avg</th>
              {live && <th className="num">W{live} so far</th>}
            </tr>
          </thead>
          <tbody>
            {r.race.map((rid) => {
              const vals = wk.rows[String(rid)];
              return (
                <tr key={rid} className={rid === r.me ? 'me' : ''}>
                  <td>{teamCell(rid)}</td>
                  {vals.map((v, i) => (
                    <td key={i} className="num">
                      {pts(v)}
                    </td>
                  ))}
                  <td className="num">{vals.length ? pts(vals.reduce((a, b) => a + b, 0) / vals.length) : '-'}</td>
                  {live && <td className="num">{pts(wk.live[String(rid)])}</td>}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {live && (
        <p className="note">
          W{live} so far is the best lineup from the points scored so far, games under way included. It is not final.
        </p>
      )}
      <p className="note">
        Weeks 1-{r.league.last_scored} sum to each team's Sleeper Max PF {dc.totals_ok ? 'exactly' : 'with gaps (see Verify)'}.{' '}
        {dc.checked
          ? `Per-week check against Sleeper's ppts changes: ${dc.checked - dc.mismatches.length} of ${dc.checked} match.`
          : `The per-week check against Sleeper's ppts changes starts with week ${(dc.first_snapshot ?? r.league.last_scored) + 1}.`}
      </p>
    </Card>
  );
}

function MonteCarloCard({ r, mc, teamCell, team }) {
  const m = mc.model;
  const n = r.league.rest.length;
  return (
    <Card title="Monte Carlo" sub={`${mc.n} simulated seasons`}>
      <div className="scroll-x">
        <table className="tbl">
          <thead>
            <tr>
              <th>Team</th>
              <th className="num">Final median</th>
              <th className="num">10th pct</th>
              <th className="num">90th pct</th>
              <th className="num">Sim / wk</th>
              <th className="num">Proj / wk</th>
              <th className="num">Diff</th>
            </tr>
          </thead>
          <tbody>
            {r.race.map((rid) => {
              const f = mc.finals[String(rid)];
              const sim = mc.weekly_mean[String(rid)].reduce((a, b) => a + b, 0) / n;
              const proj = mc.proj_week[String(rid)];
              return (
                <tr key={rid} className={rid === r.me ? 'me' : ''}>
                  <td>{teamCell(rid)}</td>
                  <td className="num">{pts(f.p50)}</td>
                  <td className="num">{pts(f.p10)}</td>
                  <td className="num">{pts(f.p90)}</td>
                  <td className="num">{pts(sim, 1)}</td>
                  <td className="num">{pts(proj, 1)}</td>
                  <td className="num">{signed(sim - proj, 1)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="note">
        Your finish among them:{' '}
        {mc.rank_dist.map((p, k) => `${ORDINAL[k] || k + 1} ${pct(p)}`).join(', ')}. Sim / wk is the simulated weekly Max
        PF and Proj / wk the best lineup from projected points; the difference is what picking the lineup after the games
        adds.
      </p>
      {r.rivals.map((rid) => {
        const mg = mc.margins[String(rid)];
        const nd = mc.need[String(rid)];
        return (
          <p className="note" key={rid}>
            vs {team(rid).team}: your final minus theirs has median {signed(mg.p50)} (80% of runs {signed(mg.p10)} to{' '}
            {signed(mg.p90)}). At your simulated {pts(mc.my_week, 1)} a week they must average more than{' '}
            {pts(nd.need_per_week, 1)} a week for you to finish below them; simulated, they average {pts(nd.sim_per_week, 1)}.
          </p>
        );
      })}
      <details className="note">
        <summary>How the simulation works</summary>
        Each player-week is drawn from what players with a similar Sleeper projection actually scored in{' '}
        {weeksLabel(m.weeks)} ({m.n_pairs} player-weeks, {m.bins} bins), scaled to his projection. A player projected to
        play misses with probability {pct(m.miss_next)} next week, rising to {pct(m.miss_far)} far out (none this week:
        Sleeper's projections already reflect known injuries). A player projected at 0 who has a game and is not ruled
        out draws from what such players scored:{' '}
        {m.zero.map((z) => `${z.group} scored in ${pct(z.scored)} of weeks (avg ${pts(z.avg)})`).join('; ')}. The best
        lineup is then taken from the draws. Rosters stay as they are; players are independent.
      </details>
    </Card>
  );
}

function ModelCheckCard({ r, teamCell }) {
  const c = r.model_check;
  return (
    <Card title="Model check" sub={`${weeksLabel(c.weeks)}, ${c.team_weeks} team-weeks, in-sample`}>
      <table className="tbl" style={{ maxWidth: 720 }}>
        <thead>
          <tr>
            <th>Average weekly Max PF</th>
            <th className="num">Projected lineup</th>
            <th className="num">Model mean</th>
            <th className="num">Actual</th>
          </tr>
        </thead>
        <tbody>
          {c.rows.map((row, i) => (
            <tr key={i} className={row.roster_id === r.me ? 'me' : ''}>
              <td>{row.label || teamCell(row.roster_id)}</td>
              <td className="num">{pts(row.projected, 1)}</td>
              <td className="num">{pts(row.model, 1)}</td>
              <td className="num">{pts(row.actual, 1)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="note">
        Across all teams the projected lineup came in {pts(c.under, 1)} a week below actual Max PF; the model mean is off by{' '}
        {signed(c.off, 1)}. A single week misses the model mean by {pts(c.sd, 1)} (one standard deviation), so one team's{' '}
        {c.weeks.length}-week average can miss by about {pts(c.se, 0)} by chance alone.
      </p>
    </Card>
  );
}

function DriversCard({ r }) {
  const dr = r.drivers;
  return (
    <Card title="Your Max PF drivers" sub="players in your best lineup">
      <div className="lineups">
        {dr.weeks.map((w) => (
          <div key={w.week}>
            <b>
              W{w.week}
              {w.live ? ' so far' : ''}
            </b>{' '}
            <span className="muted">({pts(w.total)})</span>:{' '}
            {w.players.length ? w.players.map((p) => `${p.short} ${p.slot} ${pts(p.points)}`).join(', ') : 'nothing'}
          </div>
        ))}
      </div>
      {dr.season.length > 0 && (
        <p className="note">
          Weeks 1-{r.league.last_scored} total by player (* still on your roster):{' '}
          {dr.season
            .slice(0, 12)
            .map((p) => `${p.short}${p.on_roster ? '*' : ''} ${pts(p.points)}`)
            .join(', ')}
        </p>
      )}
      {dr.projected.length > 0 && (
        <>
          <p className="note">
            Projected, {weeksLabel(dr.rest)}, points each player scores in your projected best lineups:{' '}
            {dr.projected.map((p) => `${p.short} ${p.pos} ${pts(p.points, 1)}`).join(', ')}.
          </p>
          <p className="note">
            By slot: {dr.by_slot.map((s) => `${s.slot} ${pts(s.points, 1)}`).join(', ')}. Dropping a player cuts less than
            his number, because the next player up takes his slot: see What-if for each player's drop value.
          </p>
        </>
      )}
    </Card>
  );
}
