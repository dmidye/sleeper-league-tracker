import { useEffect, useState } from 'react';
import { Card } from '../components/bits.jsx';
import { engineInfo, openHome, runEngine } from '../lib/engine.js';
import { pts, when } from '../lib/format.js';

const SIM_CHOICES = [1000, 2000, 5000, 10000];

export default function SettingsView({ data, sims, setSims, onSaved, onForceSync, busy }) {
  const st = data.status;
  const teams = Object.values(st.teams).sort((a, b) => a.roster_id - b.roster_id);
  const [me, setMe] = useState(st.config.my_roster_id);
  const [race, setRace] = useState(st.config.race_roster_ids.filter((r) => r !== st.config.my_roster_id));
  const [tz, setTz] = useState(st.config.timezone);
  const [info, setInfo] = useState(null);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState(null);

  useEffect(() => {
    engineInfo().then(setInfo).catch(() => setInfo(null));
  }, []);

  const dirty =
    me !== st.config.my_roster_id ||
    tz !== st.config.timezone ||
    [...race].sort().join(',') !== st.config.race_roster_ids.filter((r) => r !== st.config.my_roster_id).sort().join(',');

  const save = async () => {
    setSaving(true);
    setMsg(null);
    try {
      const rivals = race.filter((r) => r !== me);
      await runEngine(
        ['config', '--set-json', JSON.stringify({ my_roster_id: me, race_roster_ids: [...rivals, me], timezone: tz.trim() })],
        'config',
      );
      setMsg('Saved. Refreshing...');
      onSaved();
    } catch (e) {
      setMsg(String(e));
    } finally {
      setSaving(false);
    }
  };

  const sync = st.sync;
  return (
    <div className="view">
      <div className="row">
        <Card title="League" sub={`${st.league.name} ${st.league.season}`}>
          <div className="field">
            <label>League ID</label>
            <div className="mono">{st.config.league_id}</div>
            <div className="muted">To track a different league, change league_id in {st.paths.config}.</div>
          </div>
          <div className="field">
            <label htmlFor="me">Your team</label>
            <select id="me" value={me} onChange={(e) => setMe(Number(e.target.value))}>
              {teams.map((t) => (
                <option key={t.roster_id} value={t.roster_id}>
                  {t.team} ({t.manager}), roster {t.roster_id}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label>Race rivals: the teams you must finish below</label>
            <div className="checks">
              {teams
                .filter((t) => t.roster_id !== me)
                .map((t) => (
                  <label key={t.roster_id}>
                    <input
                      type="checkbox"
                      checked={race.includes(t.roster_id)}
                      onChange={(e) =>
                        setRace(e.target.checked ? [...race, t.roster_id] : race.filter((r) => r !== t.roster_id))
                      }
                    />
                    {t.team} <span className="muted">{pts(t.ppts)}</span>
                  </label>
                ))}
            </div>
          </div>
          <div className="field">
            <label htmlFor="tz">Time zone</label>
            <input id="tz" type="text" value={tz} onChange={(e) => setTz(e.target.value)} spellCheck={false} />
          </div>
          <div className="chips">
            <button className="btn primary" onClick={save} disabled={!dirty || saving || busy || !race.length}>
              Save
            </button>
            {msg && <span className="dim">{msg}</span>}
          </div>
        </Card>

        <Card title="App">
          <div className="field">
            <label htmlFor="sims">Monte Carlo runs per refresh</label>
            <select id="sims" value={sims} onChange={(e) => setSims(Number(e.target.value))}>
              {SIM_CHOICES.map((n) => (
                <option key={n} value={n}>
                  {n.toLocaleString()} {n === 5000 ? '(default)' : ''}
                </option>
              ))}
            </select>
            <div className="muted">More runs: steadier percentages, slower refresh. What-if uses up to 3,000.</div>
          </div>
          <div className="kv" style={{ marginBottom: 12 }}>
            <div>Last sync</div>
            <div>
              {sync ? `${when(sync.at)}: ${sync.fetched} API calls, ${sync.reused} files from cache, ${sync.seconds}s` : 'never'}
            </div>
            <div>Data folder</div>
            <div className="mono">{st.paths.home}</div>
            <div>Database</div>
            <div className="mono">{st.paths.db}</div>
            <div>Engine</div>
            <div className="mono">{info?.engine || st.paths.engine}</div>
            <div>Python</div>
            <div className="mono">{info?.python || st.python}</div>
          </div>
          <div className="chips">
            <button className="btn" onClick={() => openHome()}>
              Open data folder
            </button>
            <button className="btn" onClick={onForceSync} disabled={busy} title="Refetch every season from Sleeper (about 4 minutes)">
              Refetch everything
            </button>
          </div>
          <p className="note">
            The database (SQLite) is the same one the command line tool uses: ./sleeper in the repo reads and writes this
            folder too.
          </p>
        </Card>
      </div>
    </div>
  );
}
