import { useMemo, useState } from 'react';
import { Card, Team } from '../components/bits.jsx';
import { teamColors } from '../lib/colors.js';
import { runEngine } from '../lib/engine.js';
import { pts, signed, weeksLabel } from '../lib/format.js';
import { useLocalStorage } from '../lib/useLocalStorage.js';

const POSITIONS = ['QB', 'RB', 'WR', 'TE'];
const COLS = 8;

/* Bars: one per week (one season) or per season (several), on one scale for every player so
   heights compare down the table. Weeks show points over a replacement starter; seasons show
   that season's score. */
const BAR = 9;
const STEP = 12; // a bar and its gap
const H = 30;
const TIP_W = 270;

export default function AnalysisView({ data, setTiers }) {
  const t = data.tiers;
  const me = data.race.me;
  const rivals = data.race.rivals;
  const [pos, setPos] = useLocalStorage('sl.tiers.pos', 'all');
  const [owner, setOwner] = useLocalStorage('sl.tiers.owner', 'all');
  const [tip, setTip] = useState(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState(null);
  // A bar removed by a filter, or scrolled away, never sends pointerleave: drop its tooltip.
  const filterPos = (p) => {
    setTip(null);
    setPos(p);
  };
  const filterOwner = (o) => {
    setTip(null);
    setOwner(o);
  };
  const loadSince = async (since) => {
    setTip(null);
    setErr(null);
    setLoading(true);
    try {
      setTiers(await runEngine(['tiers', '--no-sync', '--since', String(since)], 'tiers'));
    } catch (e) {
      setErr(String(e));
    } finally {
      setLoading(false);
    }
  };

  // Above 0 gets the full range. Below 0 is capped at 60% of it, so one awful week or a one-game
  // season does not flatten every other bar; a capped bar runs to the edge, and its tooltip has
  // the value.
  const scale = useMemo(() => {
    let lo = -5;
    let hi = 10;
    for (const p of t?.players || []) {
      for (const v of t.span ? p.seasons.map((s) => s.score) : p.weeks.map((g) => g.vor)) {
        if (v != null) {
          lo = Math.min(lo, v);
          hi = Math.max(hi, v);
        }
      }
    }
    return { lo: Math.min(-5, Math.max(lo, -0.6 * hi)), hi };
  }, [t]);

  // The table re-renders only when the data or a filter changes, not as the pointer moves.
  const body = useMemo(() => {
    if (!t) return null;
    const colors = teamColors(me, rivals);
    const matches = (r) =>
      (pos === 'all' || r.pos === pos) && (owner === 'all' || (owner === 'fa' ? r.owner == null : String(r.owner) === owner));
    const shown = t.players.filter(matches);
    const groups = [
      ...t.tiers.map((x) => ({
        key: `tier-${x.tier}`,
        title: `Tier ${x.tier}`,
        sub: `scores ${signed(x.lo, 1)} to ${signed(x.hi, 1)}`,
        total: x.count,
        rows: shown.filter((r) => r.tier === x.tier),
      })),
      {
        key: 'few',
        title: 'Too few games for a tier',
        sub: 'rostered players, and free agents who would make the tiers',
        rows: shown.filter((r) => r.group === 'few'),
      },
      {
        key: 'below',
        title: 'Below the tiers',
        sub: `rostered players outside the top ${t.pool}`,
        rows: shown.filter((r) => r.group === 'below'),
      },
    ].filter((g) => g.rows.length);
    if (!groups.length) {
      return (
        <tr>
          <td colSpan={COLS} className="muted">
            No players match these filters.
          </td>
        </tr>
      );
    }
    return groups.map((g) => <TierRows key={g.key} g={g} t={t} scale={scale} colors={colors} onTip={setTip} />);
  }, [t, pos, owner, me, rivals, scale]);

  if (!t) return null;

  const teams = Object.values(data.status.teams).sort((a, b) =>
    a.roster_id === me ? -1 : b.roster_id === me ? 1 : a.team.localeCompare(b.team),
  );
  const st = t.starters;
  const range = t.span ? `${t.since}-${t.season}` : `${t.season}, ${weeksLabel(t.weeks)}`;

  return (
    <div className="view">
      <Card
        title="Consistency tiers"
        sub={`current players who have been good week after week, ${range}`}
        actions={
          <>
            <select
              value={t.since}
              onChange={(e) => loadSince(Number(e.target.value))}
              disabled={loading}
              className="btn"
              title="Seasons to count"
            >
              {t.available.map((s, i) => (
                <option key={s} value={s}>
                  {s === t.season ? `${s} only` : `${s}-${t.season}${i === 0 ? ' (all)' : ''}`}
                </option>
              ))}
            </select>
            <div className="seg">
              {['all', ...POSITIONS].map((p) => (
                <button key={p} className={pos === p ? 'on' : ''} onClick={() => filterPos(p)}>
                  {p === 'all' ? 'All' : p}
                </button>
              ))}
            </div>
            <select value={owner} onChange={(e) => filterOwner(e.target.value)} className="btn">
              <option value="all">All players</option>
              <option value="fa">Free agents</option>
              {teams.map((tm) => (
                <option key={tm.roster_id} value={String(tm.roster_id)}>
                  {tm.team}
                  {tm.roster_id === me ? ' (you)' : ''}
                </option>
              ))}
            </select>
          </>
        }
      >
        {err && <div className="banner">{err}</div>}
        <p className="note" style={{ marginTop: 0 }}>
          Each game is measured against a replacement starter at the player's position that week: the best player there who
          would not have started in this league if every team's lineup were filled with the best players left. About{' '}
          {pts(st.QB, 0)} QBs, {pts(st.RB, 0)} RBs, {pts(st.WR, 0)} WRs and {pts(st.TE, 0)} TEs start each week.
          {t.span ? " Every season is scored with this league's current scoring and lineup." : ''} Current players only: on
          an NFL team now, or played this season.
        </p>
        <p className="note">
          Score: pick two of his games at random; the worse one beat a replacement starter by this many points, on average.
          Only a player who is good almost every week scores high. One big game cannot carry him, and more points in any game
          never lower his score.
        </p>
        <p className="note">
          Tiers split the top {t.pool} players where the scores break naturally. To get a tier, a player needs to have played
          at least half of his team's games, and at least {t.min_games}
          {t.span ? ' (a season of games)' : ''}.
          {t.span && t.since === t.available[0]
            ? ` Seasons start in ${t.since}: Sleeper's stats before then leave out many players who retired early, which would make the replacement starter too low.`
            : ''}
        </p>
        {t.pending && (
          <p className="note">
            Week {t.pending.week} counts once all its games are final (still to play: {t.pending.teams.join(' ')}).
          </p>
        )}

        <div className="legend" style={{ marginTop: 10 }}>
          <span>
            <span className="key bar" style={{ background: 'var(--series-1)' }} />
            {t.span ? 'Season score above 0' : 'Scored like a starter that week'}
          </span>
          <span>
            <span className="key bar" style={{ background: 'var(--text-muted)' }} />
            {t.span ? 'Below 0' : 'Did not'}
          </span>
          {!t.span && (
            <span>
              <span className="key ring" />
              Did not play
            </span>
          )}
          <span>{t.span ? 'Gap: no games that season' : 'Gap: bye'}</span>
          <span className="muted">
            {t.span
              ? "Bars are each season's score; hover for the season."
              : 'Bars are points over a replacement starter; hover for the game.'}
          </span>
        </div>

        {loading && <div className="muted" style={{ marginTop: 10 }}>Loading...</div>}
        {!loading && (
          <div
            className="tbl-wrap"
            style={{ maxHeight: 'max(360px, calc(100vh - 350px))' }}
            onScroll={() => setTip(null)}
            onPointerLeave={() => setTip(null)}
          >
            <table className="tbl">
              <thead>
                <tr>
                  <th className="num">#</th>
                  <th>Player</th>
                  <th>Owner</th>
                  <th className="num" title="Points over a replacement starter in the worse of two of his games, on average">
                    Score
                  </th>
                  <th className="num" title="Points per game he played">
                    PPG
                  </th>
                  <th className="num" title="Games he scored like a starter at his position, out of his games">
                    Starter wks
                  </th>
                  <th className="num" title="Games he played, out of his team's games">
                    Games
                  </th>
                  <th>{t.span ? 'Season by season' : 'Week by week'}</th>
                </tr>
              </thead>
              <tbody>{body}</tbody>
            </table>
          </div>
        )}
      </Card>
      {tip && <Tip tip={tip} />}
    </div>
  );
}

function TierRows({ g, t, scale, colors, onTip }) {
  const n = g.rows.length;
  let count = `${n} player${n === 1 ? '' : 's'}`;
  if (g.total != null && n < g.total) count = `${n} of ${g.total} players`;
  return (
    <>
      <tr className="group">
        <td colSpan={COLS}>
          {g.title}
          <span className="muted" style={{ fontWeight: 400, marginLeft: 8 }}>
            {count}, {g.sub}
          </span>
        </td>
      </tr>
      {g.rows.map((r) => (
        <tr key={r.pid} className={r.mine ? 'me' : ''}>
          <td className="num muted">{r.rank ?? '-'}</td>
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
              {r.pos}
              {r.pos_rank ?? ''} {r.team || 'FA'}
            </div>
          </td>
          <td className="nowrap">
            {r.owner == null ? (
              <span className="muted">free agent</span>
            ) : (
              <Team name={r.owner_name} color={colors[r.owner]} you={r.mine} />
            )}
          </td>
          <td className="num">{signed(r.score, 1)}</td>
          <td className="num">{pts(r.ppg, 1)}</td>
          <td className="num">
            {r.starter_weeks}/{r.games}
          </td>
          <td className="num">
            {r.games}/{r.team_games}
          </td>
          <td>
            {t.span ? (
              <SeasonBars r={r} seasons={t.seasons} scale={scale} onTip={onTip} />
            ) : (
              <WeekBars r={r} weeks={t.weeks} scale={scale} onTip={onTip} />
            )}
          </td>
        </tr>
      ))}
    </>
  );
}

/** One slot per column (week or season); marks come from mark(key) and hovering a slot sends tip(key). */
function Bars({ keys, label, scale, mark, tip, onTip }) {
  const y = (v) => ((scale.hi - Math.max(scale.lo, Math.min(scale.hi, v))) / (scale.hi - scale.lo)) * H;
  const y0 = y(0);
  return (
    <svg width={keys.length * STEP} height={H} role="img" aria-label={label} style={{ display: 'block' }}>
      <line x1="0" x2={keys.length * STEP - (STEP - BAR)} y1={y0} y2={y0} stroke="var(--chart-axis)" strokeWidth="1" />
      {keys.map((k, i) => {
        const x = i * STEP;
        const m = mark(k);
        const show = (e) => onTip({ ...tip(k), x: e.clientX, y: e.clientY });
        return (
          <g key={k}>
            {m?.value != null && <path d={bar(x, BAR, y0, y(m.value))} fill={m.good ? 'var(--series-1)' : 'var(--text-muted)'} />}
            {m?.dnp && <circle cx={x + BAR / 2} cy={y0} r="2.5" fill="var(--bg-secondary)" stroke="var(--text-secondary)" strokeWidth="1.5" />}
            <rect
              x={x - (STEP - BAR) / 2}
              y="0"
              width={STEP}
              height={H}
              fill="transparent"
              onPointerEnter={show}
              onPointerMove={show}
              onPointerLeave={() => onTip(null)}
            />
          </g>
        );
      })}
    </svg>
  );
}

function WeekBars({ r, weeks, scale, onTip }) {
  const byWeek = new Map(r.weeks.map((g) => [g.w, g]));
  const label = r.weeks
    .map((g) => `week ${g.w}: ${g.pts != null ? `${pts(g.pts, 1)} points` : g.bye ? 'bye' : 'did not play'}`)
    .join(', ');
  return (
    <Bars
      keys={weeks}
      label={`${r.name}, ${label}`}
      scale={scale}
      mark={(w) => {
        const g = byWeek.get(w);
        if (!g) return null;
        return g.pts != null ? { value: g.vor, good: g.starter } : { dnp: g.dnp };
      }}
      tip={(w) => ({ kind: 'week', r, w, g: byWeek.get(w) })}
      onTip={onTip}
    />
  );
}

function SeasonBars({ r, seasons, scale, onTip }) {
  const bySeason = new Map(r.seasons.map((s) => [s.season, s]));
  const label = r.seasons.map((s) => `${s.season}: score ${signed(s.score, 1)} in ${s.games} games`).join(', ');
  return (
    <Bars
      keys={seasons}
      label={`${r.name}, ${label}`}
      scale={scale}
      mark={(season) => {
        const s = bySeason.get(season);
        return s ? { value: s.score, good: s.score > 0 } : null;
      }}
      tip={(season) => ({ kind: 'season', r, season, s: bySeason.get(season) })}
      onTip={onTip}
    />
  );
}

/** A bar from the baseline y0 to y1 with its data end rounded; a hairline when it is about 0. */
function bar(x, w, y0, y1) {
  const h = Math.abs(y1 - y0);
  if (h < 1) return `M${x},${y0 - 0.5}h${w}v1h${-w}Z`;
  const r = Math.min(2, h, w / 2);
  const d = y1 < y0 ? r : -r;
  return `M${x},${y0}V${y1 + d}Q${x},${y1} ${x + r},${y1}H${x + w - r}Q${x + w},${y1} ${x + w},${y1 + d}V${y0}Z`;
}

function Tip({ tip }) {
  const left = Math.min(tip.x + 14, window.innerWidth - TIP_W - 8);
  return (
    <div className="tooltip" style={{ position: 'fixed', left, top: tip.y + 14, minWidth: 0, width: TIP_W }}>
      {tip.kind === 'season' ? <SeasonTip {...tip} /> : <WeekTip {...tip} />}
    </div>
  );
}

function WeekTip({ r, w, g }) {
  return (
    <>
      <div className="tt-title">
        {r.name}, week {w}
        {g?.opp ? ` ${g.opp}` : ''}
      </div>
      {g?.pts != null ? (
        <>
          <div className="tt-row">
            <span className="tt-val">{pts(g.pts, 1)}</span>
            <span className="tt-name">
              points, {r.pos}
              {g.rank} that week
            </span>
          </div>
          <div className="tt-row">
            <span className="tt-val">{signed(g.vor, 1)}</span>
            <span className="tt-name">over a replacement starter ({pts(g.pts - g.vor, 1)})</span>
          </div>
          <div className="tt-row">
            <span className="tt-name">{g.starter ? 'Scored like a starter' : 'Did not score like a starter'}</span>
          </div>
        </>
      ) : (
        <div className="tt-row">
          <span className="tt-name">{g?.bye ? 'Bye' : 'Did not play'}</span>
        </div>
      )}
    </>
  );
}

function SeasonTip({ r, season, s }) {
  return (
    <>
      <div className="tt-title">
        {r.name}, {season}
        {s?.team ? ` (${s.team})` : ''}
      </div>
      {s ? (
        <>
          <div className="tt-row">
            <span className="tt-val">{signed(s.score, 1)}</span>
            <span className="tt-name">score that season</span>
          </div>
          <div className="tt-row">
            <span className="tt-val">{pts(s.ppg, 1)}</span>
            <span className="tt-name">
              points a game in {s.games} of {s.team_games} games
            </span>
          </div>
          <div className="tt-row">
            <span className="tt-name">
              Scored like a starter in {s.starter_weeks} of {s.games}
            </span>
          </div>
        </>
      ) : (
        <div className="tt-row">
          <span className="tt-name">No games</span>
        </div>
      )}
    </>
  );
}
