import { Fragment, useEffect, useMemo, useState } from 'react';
import { Card, Team } from '../components/bits.jsx';
import { teamColors } from '../lib/colors.js';
import { pts, signed } from '../lib/format.js';
import { useLocalStorage } from '../lib/useLocalStorage.js';

const EVERY = 'every';
const KIND = { rookie: 'rookie drafts', startup: 'startup draft', open: 'drafts' };
const GRADE_TIP = 'On a curve within the draft: A is a standard deviation or more above the average manager, F one or more below';

/* +/- bars: one scale per table (the whole draft, so a filter never rescales them), zero in
   the middle, the data end rounded. */
const DW = 120;
const DH = 16;
const TIP_W = 290;

export default function DraftsView({ data }) {
  const dr = data.drafts;
  const me = data.race.me;
  const rivals = data.race.rivals;
  const [choice, setChoice] = useLocalStorage('sl.drafts.draft', '');
  const [team, setTeam] = useState(null);
  const [tip, setTip] = useState(null);
  const colors = useMemo(() => teamColors(me, rivals), [me, rivals]);
  // The page scrolls under a still pointer without a pointerleave: drop the tooltip on any scroll.
  useEffect(() => {
    const clear = () => setTip(null);
    window.addEventListener('scroll', clear, true);
    return () => window.removeEventListener('scroll', clear, true);
  }, []);

  const drafts = dr?.drafts || [];
  const draft = choice === EVERY ? null : drafts.find((d) => d.id === choice) || drafts[0];
  const open = (id) => {
    setTip(null);
    setTeam(null);
    setChoice(id);
  };

  if (!dr) return null;
  if (!drafts.length) {
    return (
      <div className="view">
        <Card title="Draft grades">
          <p className="muted">No completed drafts yet.</p>
        </Card>
      </div>
    );
  }

  const picker = (
    <select value={draft ? draft.id : EVERY} onChange={(e) => open(e.target.value)} className="btn" title="Draft">
      <option value={EVERY}>Every draft</option>
      {drafts.map((d) => (
        <option key={d.id} value={d.id}>
          {d.label}
        </option>
      ))}
    </select>
  );

  return (
    <div className="view">
      {draft ? (
        <OneDraft
          key={draft.id}
          dr={dr}
          d={draft}
          picker={picker}
          colors={colors}
          team={team}
          setTeam={(t) => {
            setTip(null);
            setTeam(t);
          }}
          onTip={setTip}
          teams={data.status.teams}
        />
      ) : (
        <EveryDraft dr={dr} picker={picker} colors={colors} open={open} />
      )}
      {tip && <Tip tip={tip} />}
    </div>
  );
}

function Notes({ dr, d }) {
  const rate = dr.decay?.[d.kind];
  const current = d.season === dr.season;
  return (
    <>
      <p className="note" style={{ marginTop: 0 }}>
        Value: the points a pick's player has scored above a replacement starter at his position, summed over every game
        since the draft (a game below that adds nothing). The replacement starter is the one the consistency tiers use.
        Each season is scored with the league's settings that season.
      </p>
      <p className="note">
        Expected: what picks at that spot return in this league's {KIND[d.kind]}
        {rate != null ? `: each pick later returns about ${(rate * 100).toFixed(1)}% less` : ''}. The curve is scaled to
        this draft's class, so the managers' +/- add up to zero. Grades are on a curve within the draft: A is a standard
        deviation or more above the average manager, B a third of one above, C within a third, D below, F a standard
        deviation or more below.
      </p>
      {current && (
        <p className="note">
          {dr.weeks.length ? `${dr.season} through week ${dr.weeks[dr.weeks.length - 1]}. ` : 'No games yet. '}
          Rookies seldom beat a replacement starter early, so this draft's grades will move a lot.
          {dr.pending ? ` Week ${dr.pending.week} counts once all its games are final.` : ''}
        </p>
      )}
    </>
  );
}

function OneDraft({ dr, d, picker, colors, team, setTeam, onTip, teams }) {
  const byRoster = useMemo(() => new Map(d.managers.map((m) => [m.roster_id, m])), [d]);
  const teamName = (rid) => byRoster.get(rid)?.team || teams[String(rid)]?.team || `Roster ${rid}`;
  const mMax = Math.max(1, ...d.managers.map((m) => Math.abs(m.diff)));
  const pMax = Math.max(1, ...d.picks.map((p) => Math.abs(p.diff)));
  const shown = team == null ? d.picks : d.picks.filter((p) => p.roster_id === team);
  const rounds = [...new Set(shown.map((p) => p.round))];
  const seasons = d.seasons.length > 1 ? `${d.seasons[0]}-${d.seasons[d.seasons.length - 1]}` : `${d.seasons[0]}`;

  return (
    <>
      <Card title="Draft grades" sub={`${d.label}: how each manager's picks have played since the draft`} actions={picker}>
        <Notes dr={dr} d={d} />
        {!d.graded ? (
          <p className="muted" style={{ marginTop: 10 }}>
            Not graded yet: no pick has scored above a replacement starter.
          </p>
        ) : (
          <div className="scroll-x" style={{ marginTop: 10 }}>
            <table className="tbl">
              <thead>
                <tr>
                  <th title={GRADE_TIP}>Grade</th>
                  <th>Team</th>
                  <th className="num">Picks</th>
                  <th className="num" title="Points above a replacement starter since the draft, all of the team's picks">
                    Value
                  </th>
                  <th className="num" title="What picks at those spots usually return">
                    Expected
                  </th>
                  <th className="num">+/-</th>
                  <th />
                  <th>Best pick</th>
                  <th>Worst pick</th>
                </tr>
              </thead>
              <tbody>
                {d.managers.map((m) => (
                  <tr
                    key={m.roster_id}
                    className={`click${m.mine ? ' me' : ''}${team === m.roster_id ? ' sel' : ''}`}
                    onClick={() => setTeam(team === m.roster_id ? null : m.roster_id)}
                    title={team === m.roster_id ? 'Show every pick' : "Show this team's picks"}
                  >
                    <td className="grade">{m.grade || '-'}</td>
                    <td className="nowrap">
                      <DraftTeam m={m} colors={colors} />
                    </td>
                    <td className="num">{m.picks}</td>
                    <td className="num">{pts(m.value, 0)}</td>
                    <td className="num">{pts(m.expected, 0)}</td>
                    <td className="num">{signed(m.diff, 0)}</td>
                    <td>
                      <Diverging value={m.diff} max={mMax} label={`${m.team}: ${signed(m.diff, 0)}`} />
                    </td>
                    <td className="nowrap">
                      <PickRef p={m.best} />
                    </td>
                    <td className="nowrap">
                      <PickRef p={m.worst} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card
        title="Picks"
        sub={`${d.count} picks, value ${seasons}`}
        actions={
          <select
            value={team == null ? '' : String(team)}
            onChange={(e) => setTeam(e.target.value === '' ? null : Number(e.target.value))}
            className="btn"
          >
            <option value="">Every team</option>
            {[...d.managers]
              .sort((a, b) => (a.mine ? -1 : b.mine ? 1 : a.team.localeCompare(b.team)))
              .map((m) => (
                <option key={m.roster_id} value={String(m.roster_id)}>
                  {m.team}
                  {m.mine ? ' (you)' : ''}
                </option>
              ))}
          </select>
        }
      >
        <div className="legend">
          <span>
            <span className="key bar" style={{ background: 'var(--series-1)' }} />
            Above expected
          </span>
          <span>
            <span className="key bar" style={{ background: 'var(--text-muted)' }} />
            Below
          </span>
          <span className="muted">Hover a bar for the player's seasons.</span>
        </div>
        {/* Not in a scroll box: the page scrolls, and the header sticks to the top of it. */}
        <div onPointerLeave={() => onTip(null)}>
          <table className="tbl sticky">
            <thead>
              <tr>
                <th>Pick</th>
                <th>Team</th>
                <th>Player</th>
                <th className="num" title="Games he played since the draft">
                  Games
                </th>
                <th className="num" title="Games he scored like a starter at his position">
                  Starter wks
                </th>
                <th className="num" title="Points above a replacement starter since the draft">
                  Value
                </th>
                <th className="num" title="What a pick at that spot usually returns">
                  Expected
                </th>
                <th className="num">+/-</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {rounds.map((rd) => (
                <Fragment key={rd}>
                  <tr className="group">
                    <td colSpan={9}>Round {rd}</td>
                  </tr>
                  {shown
                    .filter((p) => p.round === rd)
                    .map((p) => {
                      const m = byRoster.get(p.roster_id);
                      return (
                        <tr key={p.no} className={m?.mine ? 'me' : ''}>
                          <td className="num nowrap">{p.label}</td>
                          <td className="nowrap">
                            {m ? <DraftTeam m={m} colors={colors} /> : teamName(p.roster_id)}
                            {p.via != null && <div className="muted">via {teamName(p.via)}</div>}
                          </td>
                          <td>
                            <div className="nowrap">{p.name}</div>
                            <div className="muted">
                              {p.pos} {p.in_nfl ? p.team || 'FA' : 'out of the NFL'}
                              {p.owner != null && p.owner !== p.roster_id ? `, now on ${p.owner_name}` : ''}
                            </div>
                          </td>
                          <td className="num">{p.games}</td>
                          <td className="num">{p.starts}</td>
                          <td className="num">{pts(p.value, 0)}</td>
                          <td className="num">{pts(p.expected, 0)}</td>
                          <td className="num">{signed(p.diff, 0)}</td>
                          <td>
                            <Diverging
                              value={p.diff}
                              max={pMax}
                              label={`${p.name}: ${signed(p.diff, 0)}`}
                              onTip={(e) => onTip(e && { p, d, x: e.clientX, y: e.clientY })}
                            />
                          </td>
                        </tr>
                      );
                    })}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </>
  );
}

function EveryDraft({ dr, picker, colors, open }) {
  const cols = [...dr.drafts].sort((a, b) => a.season - b.season || a.label.localeCompare(b.label));
  const first = cols[0]?.season;
  return (
    <Card title="Draft grades" sub={`every draft since ${first}: each manager's grade`} actions={picker}>
      <p className="note" style={{ marginTop: 0 }}>
        Each cell is the manager's grade in that draft, and below it how far the picks' value (points above a replacement
        starter since the draft) beat what picks at those spots usually return. Grades are on a curve within each draft:
        A is a standard deviation or more above the average manager, F one or more below. Click a draft for its picks.
      </p>
      <p className="note">
        Avg: A = 4 down to F = 0, every draft counting the same. Rookie +/-: points above expected, summed over the rookie
        drafts. A former manager is listed by the name last used in the league.
      </p>
      <div className="scroll-x" style={{ marginTop: 10 }}>
        <table className="tbl">
          <thead>
            <tr>
              <th>Team</th>
              {cols.map((d) => (
                <th key={d.id} className="cell click" onClick={() => open(d.id)} title={`Open the ${d.label}`}>
                  {d.season}
                  <div className="muted" style={{ fontWeight: 400 }}>
                    {d.kind === 'rookie' ? 'rookie' : d.kind === 'startup' ? 'startup' : 'draft'}
                  </div>
                </th>
              ))}
              <th className="num" title="Average grade: A = 4, B = 3, C = 2, D = 1, F = 0">
                Avg
              </th>
              <th className="num" title="Points above expected, summed over the rookie drafts">
                Rookie +/-
              </th>
            </tr>
          </thead>
          <tbody>
            {dr.managers.map((m) => (
              <tr key={m.user_id} className={m.mine ? 'me' : ''}>
                <td className="nowrap">
                  {m.former ? (
                    <>
                      <Team name={m.team} color="var(--text-muted)" />
                      <div className="muted">former manager</div>
                    </>
                  ) : (
                    <Team name={m.team} color={colors[m.roster_id]} you={m.mine} />
                  )}
                </td>
                {cols.map((d) => {
                  const c = m.drafts[d.id];
                  return (
                    <td
                      key={d.id}
                      className={`cell${c ? ' click' : ''}`}
                      onClick={c ? () => open(d.id) : undefined}
                      title={
                        c
                          ? `${d.label}: ${c.grade || 'not graded'}, rank ${c.rank} of ${d.managers.length}, ${signed(c.diff, 0)} on ${c.picks} pick${c.picks === 1 ? '' : 's'}`
                          : `No picks in the ${d.label}`
                      }
                    >
                      {c ? (
                        <>
                          <div className="grade">{c.grade || '-'}</div>
                          <div className="muted">{signed(c.diff, 0)}</div>
                        </>
                      ) : (
                        <span className="muted">-</span>
                      )}
                    </td>
                  );
                })}
                <td className="num">{m.gpa == null ? '-' : m.gpa.toFixed(1)}</td>
                <td className="num">{signed(m.rookie_diff, 0)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

/** A team in a draft: its color and name; a former manager in gray with that note. */
function DraftTeam({ m, colors }) {
  if (m.former) {
    return (
      <span>
        <Team name={m.team} color="var(--text-muted)" />
        <span className="muted">{m.manager !== m.team ? `${m.manager}, ` : ''}former manager</span>
      </span>
    );
  }
  return <Team name={m.team} color={colors[m.roster_id]} you={m.mine} />;
}

function PickRef({ p }) {
  if (!p) return '-';
  return (
    <>
      <span className="muted">{p.label}</span> {p.name} <span className="muted">{signed(p.diff, 0)}</span>
    </>
  );
}

/** A horizontal bar from the middle (0) out to value, on a scale of +/- max. */
function Diverging({ value, max, label, onTip }) {
  const mid = DW / 2;
  const len = Math.min(1, Math.abs(value) / max) * (mid - 1);
  const show = onTip ? (e) => onTip(e) : undefined;
  return (
    <svg width={DW} height={DH} role="img" aria-label={label} style={{ display: 'block' }}>
      <line x1={mid} x2={mid} y1="1" y2={DH - 1} stroke="var(--chart-axis)" strokeWidth="1" />
      {len >= 0.5 && (
        <path d={hbar(mid, 4, len, DH - 8, value >= 0)} fill={value >= 0 ? 'var(--series-1)' : 'var(--text-muted)'} />
      )}
      {onTip && (
        <rect
          x="0"
          y="0"
          width={DW}
          height={DH}
          fill="transparent"
          onPointerEnter={show}
          onPointerMove={show}
          onPointerLeave={() => onTip(null)}
        />
      )}
    </svg>
  );
}

/** A bar from x = zero, len long, right when up is true, with its far end rounded. */
function hbar(zero, y, len, h, up) {
  const r = Math.min(2, len, h / 2);
  const x1 = up ? zero + len : zero - len;
  const s = up ? 1 : -1;
  return `M${zero},${y}H${x1 - s * r}Q${x1},${y} ${x1},${y + r}V${y + h - r}Q${x1},${y + h} ${x1 - s * r},${y + h}H${zero}Z`;
}

function Tip({ tip }) {
  const { p, d } = tip;
  const left = Math.min(tip.x + 14, window.innerWidth - TIP_W - 8);
  const top = Math.min(tip.y + 14, window.innerHeight - 60 - 20 * (p.seasons.length + 3));
  return (
    <div className="tooltip" style={{ position: 'fixed', left, top, minWidth: 0, width: TIP_W }}>
      <div className="tt-title">
        {p.name}, {p.label} in the {d.label}
      </div>
      <div className="tt-row">
        <span className="tt-val">{signed(p.diff, 1)}</span>
        <span className="tt-name">
          {pts(p.value, 1)} value against {pts(p.expected, 1)} expected
        </span>
      </div>
      {p.seasons.length ? (
        p.seasons.map((s) => (
          <div className="tt-row" key={s.season}>
            <span className="tt-val">{pts(s.value, 1)}</span>
            <span className="tt-name">
              in {s.season}: {s.games} game{s.games === 1 ? '' : 's'}, {s.starts} scored like a starter
            </span>
          </div>
        ))
      ) : (
        <div className="tt-row">
          <span className="tt-name">No games since the draft</span>
        </div>
      )}
    </div>
  );
}
