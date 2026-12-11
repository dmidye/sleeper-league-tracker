import { useState } from 'react';
import { Card } from '../components/bits.jsx';
import { teamColors } from '../lib/colors.js';
import { pts, signed, weeksLabel } from '../lib/format.js';

export default function RivalsView({ data, onMarkSeen, marking }) {
  const rv = data.rivals;
  const [showAll, setShowAll] = useState(false);
  const colors = teamColors(data.race.me, data.race.rivals);
  const newCount = rv.rivals.reduce((n, r) => n + r.new.count, 0);
  return (
    <div className="view">
      <Card
        title="Rival watch"
        sub={`moves since ${rv.since}`}
        actions={
          <>
            <div className="seg">
              <button className={showAll ? '' : 'on'} onClick={() => setShowAll(false)}>
                New
              </button>
              <button className={showAll ? 'on' : ''} onClick={() => setShowAll(true)}>
                Whole season
              </button>
            </div>
            <button className="btn" onClick={onMarkSeen} disabled={marking || !newCount}>
              Mark all seen
            </button>
          </>
        }
      >
        <p className="note" style={{ marginTop: 0 }}>
          Effect = the change in that rival's projected Max PF for {weeksLabel(rv.rest) || 'the rest of the season'}: today's
          roster against today's roster with the move undone. A rival lowering their Max PF is tanking too, which is bad for
          you. Moves of {pts(rv.meaningful, 0)} or more either way are flagged.
        </p>
      </Card>
      {rv.rivals.map((r) => (
        <RivalCard key={r.roster_id} r={r} color={colors[r.roster_id]} teams={rv.teams} showAll={showAll} rest={rv.rest} />
      ))}
    </div>
  );
}

function RivalCard({ r, color, teams, showAll, rest }) {
  const moves = showAll ? r.moves : r.moves.filter((m) => m.new);
  const nw = r.new;
  return (
    <Card
      title={
        <span className="team">
          <span className="key" style={{ background: color }} />
          {r.team}
        </span>
      }
      sub={`projected Max PF ${weeksLabel(rest)}: ${pts(r.ros_projection, 1)}`}
      actions={
        <span className="dim">
          {nw.count} new: {nw.adds} add{nw.adds === 1 ? '' : 's'}, {nw.drops} drop{nw.drops === 1 ? '' : 's'}, {nw.trades}{' '}
          trade{nw.trades === 1 ? '' : 's'}; effects sum to {signed(nw.effect, 1)}
        </span>
      }
    >
      {moves.length === 0 ? (
        <div className="muted">{showAll ? 'No moves this season.' : 'Nothing new since you last looked.'}</div>
      ) : (
        <table className="tbl">
          <thead>
            <tr>
              <th>When</th>
              <th>Move</th>
              <th>Players and picks</th>
              <th className="num">Effect</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {moves.map((m) => (
              <tr key={m.id}>
                <td className="nowrap">
                  {m.at.replace(/ \d{4}/, '')}
                  {m.new && showAll ? (
                    <>
                      {' '}
                      <span className="chip new">new</span>
                    </>
                  ) : null}
                </td>
                <td className="nowrap">
                  W{m.week} {m.type.replace('_', ' ')}
                  {m.partners.length ? <div className="muted">with {m.partners.map((p) => teams[String(p)] || p).join(', ')}</div> : null}
                </td>
                <td>
                  {m.adds.map((p) => (
                    <div key={`a${p.pid}`}>+ {playerText(p)}</div>
                  ))}
                  {m.drops.map((p) => (
                    <div key={`d${p.pid}`} className="dim">
                      - {playerText(p)}
                    </div>
                  ))}
                  {m.picks_in.map((p, i) => (
                    <div key={`pi${i}`}>
                      + {p.season} round {p.round} pick ({teams[String(p.original_roster)] || p.original_roster}'s)
                    </div>
                  ))}
                  {m.picks_out.map((p, i) => (
                    <div key={`po${i}`} className="dim">
                      - {p.season} round {p.round} pick ({teams[String(p.original_roster)] || p.original_roster}'s)
                    </div>
                  ))}
                  {(m.faab_in || m.faab_out) > 0 && (
                    <div className="muted">
                      FAAB +${m.faab_in} / -${m.faab_out}
                    </div>
                  )}
                  {m.waiver_bid ? <div className="muted">waiver bid ${m.waiver_bid}</div> : null}
                </td>
                <td className="num">{m.effect == null ? '-' : signed(m.effect, 1)}</td>
                <td>
                  {m.flags.includes('lowered their Max PF') && (
                    <span className="chip bad">
                      <span className="dot" />
                      Lowered their Max PF: bad for you
                    </span>
                  )}
                  {m.flags.includes('raised their Max PF') && (
                    <span className="chip good">
                      <span className="dot" />
                      Raised their Max PF: good for you
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}

function playerText(p) {
  const inj = p.injury ? ` ${p.injury}` : '';
  return `${p.name} ${p.pos} ${p.team || 'FA'}${inj} (rest ${pts(p.ros, 1)}, season ${pts(p.season_pts, 1)})`;
}
