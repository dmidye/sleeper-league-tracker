import { Card } from '../components/bits.jsx';
import { pts, signed, weeksLabel } from '../lib/format.js';

const TAXI_SOURCE = 'https://support.sleeper.com/en/articles/4028606-do-taxi-players-count-toward-max-pf';

export default function VerifyView({ data }) {
  const v = data.verify;
  const me = data.race.me;
  if (!v.weeks.length) {
    return (
      <div className="view">
        <Card title="Max PF check">No scored weeks yet; nothing to verify.</Card>
      </div>
    );
  }
  return (
    <div className="view">
      <Card
        title="Max PF check"
        sub={`${v.league.season}, ${weeksLabel(v.weeks)}`}
        actions={
          <span className={v.passed ? 'chip good' : 'chip bad'}>
            <span className="dot" />
            {v.passed ? 'PASS' : 'FAIL'}: {v.n_ok} of {v.n} teams match to the cent
          </span>
        }
      >
        <p className="note" style={{ marginTop: 0 }}>
          For each team and week: the best legal lineup from every player on the roster that week (starters, bench, IR and
          taxi), scored with Sleeper's own player points and eligible by each player's positions. Slots:{' '}
          {v.slots.join(', ')}. Solved as an assignment problem. The weekly bests are summed and compared with Sleeper's Max
          PF.
        </p>
        <div className="scroll-x" style={{ marginTop: 10 }}>
          <table className="tbl">
            <thead>
              <tr>
                <th>Team</th>
                <th className="num">Sleeper</th>
                <th className="num">Recomputed</th>
                <th className="num">Diff</th>
                {v.weeks.map((w) => (
                  <th key={w} className="num">
                    W{w}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {v.rows.map((r) => (
                <tr key={r.roster_id} className={r.roster_id === me ? 'me' : ''}>
                  <td className="nowrap">{r.team}</td>
                  <td className="num">{pts(r.sleeper)}</td>
                  <td className="num">{pts(r.recomputed)}</td>
                  <td className="num">{signed(r.diff)}</td>
                  {r.weekly.map((x, i) => (
                    <td key={i} className="num">
                      {pts(x)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <div className="row">
        <Card title="What counts" sub="IR, taxi and empty slots">
          {v.variants.map((x) => (
            <div key={x.label} style={{ marginBottom: 10 }}>
              <div>
                Players now on {x.label}: {x.held}. They scored in a recomputed best lineup {x.used.length} time(s).
              </div>
              {x.used.map((u, i) => (
                <div key={i} className="muted">
                  W{u.week} {u.team}: {u.player} {pts(u.points)} at {u.slot}
                </div>
              ))}
              <div className="dim">
                {x.changed
                  ? `Leaving them out of every week breaks the match for ${x.changed} team(s), so Sleeper counted those points. The API keeps no past ${x.label} lists, so this cannot tell whether they sat in the ${x.label} slot that week or moved there later.`
                  : 'Leaving them out changes no total, so these weeks cannot show whether Sleeper counts them.'}
              </div>
              {x.label === 'taxi' && (
                <div className="dim">
                  Sleeper's help center says taxi players always count toward Max PF ({TAXI_SOURCE}).
                </div>
              )}
            </div>
          ))}
          <div className="dim" style={{ marginBottom: 10 }}>
            {v.direct.tested
              ? v.direct.counted.length || v.direct.excluded.length
                ? `Direct IR test from saved IR lists: counted in ${v.direct.counted.length} team-week(s), left out in ${v.direct.excluded.length}.`
                : `Direct IR test: ${v.direct.tested} team-weeks with saved IR lists; no IR or taxi player would have changed a best lineup yet.`
              : 'Direct IR test: none yet. It needs the IR lists from a sync during a week plus the totals after it; syncs save both from week 6 on.'}
          </div>
          <div className="dim">
            {v.empty.changed
              ? `Leaving a slot empty instead of starting a negative score changes ${v.empty.changed} total(s); Sleeper fills every slot it can.`
              : 'Leaving a slot empty instead of starting a negative score changes no total in these weeks.'}
          </div>
        </Card>

        <Card title="Solver and earlier seasons">
          <div className="dim" style={{ marginBottom: 8 }}>
            {v.solver.multi.length
              ? `Multi-position players: ${v.solver.multi.map((m) => `${m.short} (${m.positions})`).join(', ')}.`
              : 'No player on these rosters has more than one startable position.'}{' '}
            The fast simulation solver agrees with the exact one on {v.solver.agree} of {v.solver.total} team-weeks.
          </div>
          <table className="tbl">
            <thead>
              <tr>
                <th>Season</th>
                <th>Weeks</th>
                <th className="num">Teams matching</th>
                <th className="num">Largest gap</th>
              </tr>
            </thead>
            <tbody>
              {v.history.map((h) => (
                <tr key={h.season}>
                  <td>{h.season}</td>
                  <td>1-{h.weeks}</td>
                  <td className="num">
                    {h.n_ok} of {h.n}
                  </td>
                  <td className="num">{pts(h.largest_gap)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="note">
            Older seasons are scored with today's player positions, so a player whose position has changed since causes a
            gap there. Gaps under 1 point are most likely late stat corrections.
          </p>
        </Card>
      </div>
    </div>
  );
}
