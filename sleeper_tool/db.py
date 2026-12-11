"""data/sleeper.db: a queryable copy of the raw cache, rebuilt from it after every sync.

The raw JSON is the source of truth. The database is built in a temp file and swapped
in, so a reader never sees a half-built copy.
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone

from .data import league_points
from .lineup import NON_STARTER_SLOTS

SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE leagues (
  league_id TEXT PRIMARY KEY, season TEXT, name TEXT, status TEXT, previous_league_id TEXT,
  draft_id TEXT, total_rosters INT, leg INT, last_scored_leg INT, playoff_week_start INT,
  roster_positions TEXT, scoring_settings TEXT, settings TEXT);
CREATE TABLE users (
  league_id TEXT, user_id TEXT, display_name TEXT, team_name TEXT, is_owner INT,
  PRIMARY KEY (league_id, user_id));
CREATE TABLE rosters (
  league_id TEXT, roster_id INT, owner_id TEXT, co_owners TEXT, wins INT, losses INT, ties INT,
  fpts REAL, fpts_against REAL, ppts REAL, waiver_budget_used INT, waiver_position INT,
  total_moves INT, record TEXT, PRIMARY KEY (league_id, roster_id));
-- slot: starter | bench | reserve (IR) | taxi
CREATE TABLE roster_players (
  league_id TEXT, roster_id INT, player_id TEXT, slot TEXT,
  PRIMARY KEY (league_id, roster_id, player_id));
-- Totals as of each scored week (saved by sync from the week it first ran).
CREATE TABLE roster_snapshots (
  league_id TEXT, after_week INT, captured_at TEXT, roster_id INT, wins INT, losses INT,
  fpts REAL, ppts REAL, PRIMARY KEY (league_id, after_week, roster_id));
CREATE TABLE matchups (
  league_id TEXT, week INT, roster_id INT, matchup_id INT, points REAL,
  PRIMARY KEY (league_id, week, roster_id));
CREATE TABLE matchup_players (
  league_id TEXT, week INT, roster_id INT, player_id TEXT, points REAL, starter_slot TEXT,
  PRIMARY KEY (league_id, week, roster_id, player_id));
CREATE TABLE transactions (
  transaction_id TEXT PRIMARY KEY, league_id TEXT, week INT, type TEXT, status TEXT,
  created_ms INT, status_updated_ms INT, creator TEXT, roster_ids TEXT, waiver_bid INT,
  notes TEXT, raw TEXT);
-- action: add | drop
CREATE TABLE transaction_moves (
  transaction_id TEXT, league_id TEXT, week INT, roster_id INT, player_id TEXT, action TEXT);
CREATE TABLE transaction_picks (
  transaction_id TEXT, league_id TEXT, season TEXT, round INT, roster_id INT, owner_id INT,
  previous_owner_id INT);
CREATE TABLE transaction_faab (
  transaction_id TEXT, league_id TEXT, sender INT, receiver INT, amount INT);
CREATE TABLE traded_picks (
  league_id TEXT, season TEXT, round INT, roster_id INT, owner_id INT, previous_owner_id INT);
CREATE TABLE brackets (
  league_id TEXT, bracket TEXT, m INT, r INT, t1 INT, t2 INT, w INT, l INT, p INT,
  t1_from TEXT, t2_from TEXT);
CREATE TABLE drafts (
  draft_id TEXT PRIMARY KEY, league_id TEXT, season TEXT, status TEXT, type TEXT, rounds INT,
  start_time_ms INT, draft_order TEXT, slot_to_roster_id TEXT, settings TEXT);
CREATE TABLE draft_picks (
  draft_id TEXT, round INT, pick_no INT, draft_slot INT, roster_id INT, picked_by TEXT,
  player_id TEXT, is_keeper INT, player_name TEXT, position TEXT, team TEXT);
CREATE TABLE draft_traded_picks (
  draft_id TEXT, season TEXT, round INT, roster_id INT, owner_id INT, previous_owner_id INT);
CREATE TABLE players (
  player_id TEXT PRIMARY KEY, full_name TEXT, position TEXT, fantasy_positions TEXT, team TEXT,
  status TEXT, injury_status TEXT, injury_body_part TEXT, injury_start_date TEXT,
  injury_notes TEXT, practice_participation TEXT, years_exp INT, age INT,
  depth_chart_position TEXT, depth_chart_order INT, active INT, search_rank INT);
CREATE TABLE nfl_games (
  season TEXT, week INT, game_id TEXT, date TEXT, home TEXT, away TEXT, status TEXT,
  PRIMARY KEY (season, game_id));
-- kind: stat | proj. pts_league uses the current league's scoring_settings.
CREATE TABLE player_weeks (
  season TEXT, week INT, kind TEXT, player_id TEXT, team TEXT, opponent TEXT, game_id TEXT,
  pts_league REAL, pts_ppr REAL, stats TEXT, PRIMARY KEY (season, week, kind, player_id));
CREATE TABLE trending (kind TEXT, player_id TEXT, count INT, PRIMARY KEY (kind, player_id));

CREATE INDEX idx_mp_player ON matchup_players (player_id);
CREATE INDEX idx_moves_player ON transaction_moves (player_id);
CREATE INDEX idx_pw_player ON player_weeks (player_id);

CREATE VIEW v_rosters AS
  SELECT l.season, r.*, COALESCE(NULLIF(TRIM(u.team_name), ''), u.display_name) AS team,
         u.display_name AS manager
  FROM rosters r JOIN leagues l USING (league_id)
  LEFT JOIN users u ON u.league_id = r.league_id AND u.user_id = r.owner_id;
"""


def _cents(settings, key):
    return (int(settings.get(key) or 0) * 100 + int(settings.get(f"{key}_decimal") or 0)) / 100


def _j(x):
    return json.dumps(x) if x is not None else None


def rebuild(cache):
    db_path = cache.data_dir / "sleeper.db"
    tmp = cache.data_dir / "sleeper.db.tmp"
    if tmp.exists():
        tmp.unlink()
    con = sqlite3.connect(tmp)
    try:
        con.executescript(SCHEMA)
        chain = cache.read("chain.json") or []
        for entry in chain:
            _load_league(con, cache, entry["league_id"])
        _load_players(con, cache)
        if chain:
            current = cache.read(f"leagues/{chain[0]['league_id']}/league.json")
            _load_nfl(con, cache, current["season"], current.get("scoring_settings") or {})
        _load_trending(con, cache)
        con.execute("INSERT INTO meta VALUES ('built_at', ?)",
                    (datetime.now(timezone.utc).isoformat(timespec="seconds"),))
        con.commit()
    finally:
        con.close()
    os.replace(tmp, db_path)
    return db_path


def _load_league(con, cache, lid):
    base = f"leagues/{lid}"
    lg = cache.read(f"{base}/league.json")
    s = lg.get("settings") or {}
    con.execute("INSERT INTO leagues VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (
        lid, lg.get("season"), lg.get("name"), lg.get("status"), lg.get("previous_league_id"),
        lg.get("draft_id"), lg.get("total_rosters"), s.get("leg"), s.get("last_scored_leg"),
        s.get("playoff_week_start"), _j(lg.get("roster_positions")),
        _j(lg.get("scoring_settings")), _j(s)))

    for u in cache.read(f"{base}/users.json") or []:
        con.execute("INSERT INTO users VALUES (?,?,?,?,?)", (
            lid, u["user_id"], u.get("display_name"), (u.get("metadata") or {}).get("team_name"),
            1 if u.get("is_owner") else 0))

    for r in cache.read(f"{base}/rosters.json") or []:
        rs = r.get("settings") or {}
        con.execute("INSERT INTO rosters VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            lid, r["roster_id"], r.get("owner_id"), _j(r.get("co_owners")), rs.get("wins"),
            rs.get("losses"), rs.get("ties"), _cents(rs, "fpts"), _cents(rs, "fpts_against"),
            _cents(rs, "ppts"), rs.get("waiver_budget_used"), rs.get("waiver_position"),
            rs.get("total_moves"), (r.get("metadata") or {}).get("record")))
        starters = set(r.get("starters") or [])
        reserve = set(r.get("reserve") or [])
        taxi = set(r.get("taxi") or [])
        for pid in r.get("players") or []:
            slot = ("reserve" if pid in reserve else "taxi" if pid in taxi
                    else "starter" if pid in starters else "bench")
            con.execute("INSERT OR IGNORE INTO roster_players VALUES (?,?,?,?)",
                        (lid, r["roster_id"], pid, slot))

    for name in cache.list(f"{base}/snapshots"):
        snap = cache.read(f"{base}/snapshots/{name}")
        for r in snap["rosters"]:
            rs = r["settings"]
            con.execute("INSERT INTO roster_snapshots VALUES (?,?,?,?,?,?,?,?)", (
                lid, snap["last_scored_leg"], snap["captured_at"], r["roster_id"],
                rs.get("wins"), rs.get("losses"), _cents(rs, "fpts"), _cents(rs, "ppts")))

    slots = [p for p in lg.get("roster_positions") or [] if p not in NON_STARTER_SLOTS]
    for name in cache.list(f"{base}/matchups"):
        week = int(name.split(".")[0])
        for m in cache.read(f"{base}/matchups/{name}") or []:
            con.execute("INSERT INTO matchups VALUES (?,?,?,?,?)",
                        (lid, week, m["roster_id"], m.get("matchup_id"), m.get("points")))
            starter_slot = {}
            for i, pid in enumerate(m.get("starters") or []):
                if pid and pid != "0" and i < len(slots):
                    starter_slot[pid] = slots[i]
            pts = m.get("players_points") or {}
            for pid in m.get("players") or []:
                con.execute("INSERT OR IGNORE INTO matchup_players VALUES (?,?,?,?,?,?)",
                            (lid, week, m["roster_id"], pid, pts.get(pid), starter_slot.get(pid)))

    for name in cache.list(f"{base}/transactions"):
        week = int(name.split(".")[0])
        for t in cache.read(f"{base}/transactions/{name}") or []:
            tid = t["transaction_id"]
            ts = t.get("settings") or {}
            con.execute("INSERT OR REPLACE INTO transactions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (
                tid, lid, week, t.get("type"), t.get("status"), t.get("created"),
                t.get("status_updated"), t.get("creator"), _j(t.get("roster_ids")),
                ts.get("waiver_bid"), (t.get("metadata") or {}).get("notes"), _j(t)))
            for action, moves in (("add", t.get("adds")), ("drop", t.get("drops"))):
                for pid, rid in (moves or {}).items():
                    con.execute("INSERT INTO transaction_moves VALUES (?,?,?,?,?,?)",
                                (tid, lid, week, rid, pid, action))
            for p in t.get("draft_picks") or []:
                con.execute("INSERT INTO transaction_picks VALUES (?,?,?,?,?,?,?)", (
                    tid, lid, p.get("season"), p.get("round"), p.get("roster_id"),
                    p.get("owner_id"), p.get("previous_owner_id")))
            for b in t.get("waiver_budget") or []:
                con.execute("INSERT INTO transaction_faab VALUES (?,?,?,?,?)",
                            (tid, lid, b.get("sender"), b.get("receiver"), b.get("amount")))

    for p in cache.read(f"{base}/traded_picks.json") or []:
        con.execute("INSERT INTO traded_picks VALUES (?,?,?,?,?,?)", (
            lid, p.get("season"), p.get("round"), p.get("roster_id"), p.get("owner_id"),
            p.get("previous_owner_id")))

    for bracket in ("winners", "losers"):
        for b in cache.read(f"{base}/{bracket}_bracket.json") or []:
            con.execute("INSERT INTO brackets VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
                lid, bracket, b.get("m"), b.get("r"), b.get("t1"), b.get("t2"), b.get("w"),
                b.get("l"), b.get("p"), _j(b.get("t1_from")), _j(b.get("t2_from"))))

    for d in cache.read(f"{base}/drafts.json") or []:
        did = d["draft_id"]
        draft = cache.read(f"drafts/{did}/draft.json") or d
        ds = draft.get("settings") or {}
        con.execute("INSERT OR REPLACE INTO drafts VALUES (?,?,?,?,?,?,?,?,?,?)", (
            did, lid, draft.get("season"), draft.get("status"), draft.get("type"),
            ds.get("rounds"), draft.get("start_time"), _j(draft.get("draft_order")),
            _j(draft.get("slot_to_roster_id")), _j(ds)))
        for p in cache.read(f"drafts/{did}/picks.json") or []:
            meta = p.get("metadata") or {}
            name = f"{meta.get('first_name', '')} {meta.get('last_name', '')}".strip()
            con.execute("INSERT INTO draft_picks VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
                did, p.get("round"), p.get("pick_no"), p.get("draft_slot"), p.get("roster_id"),
                p.get("picked_by"), p.get("player_id"), 1 if p.get("is_keeper") else 0,
                name or None, meta.get("position"), meta.get("team")))
        for p in cache.read(f"drafts/{did}/traded_picks.json") or []:
            con.execute("INSERT INTO draft_traded_picks VALUES (?,?,?,?,?,?)", (
                did, p.get("season"), p.get("round"), p.get("roster_id"), p.get("owner_id"),
                p.get("previous_owner_id")))


def _load_players(con, cache):
    players = cache.read("nfl/players.json") or {}
    rows = []
    for pid, p in players.items():
        name = p.get("full_name") or f"{p.get('first_name', '')} {p.get('last_name', '')}".strip()
        rows.append((
            pid, name, p.get("position"), _j(p.get("fantasy_positions")), p.get("team"),
            p.get("status"), p.get("injury_status"), p.get("injury_body_part"),
            p.get("injury_start_date"), p.get("injury_notes"), p.get("practice_participation"),
            p.get("years_exp"), p.get("age"), p.get("depth_chart_position"),
            p.get("depth_chart_order"), 1 if p.get("active") else 0, p.get("search_rank")))
    con.executemany("INSERT INTO players VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)


def _load_nfl(con, cache, season, scoring):
    for g in cache.read(f"nfl/{season}/schedule.json") or []:
        con.execute("INSERT OR REPLACE INTO nfl_games VALUES (?,?,?,?,?,?,?)", (
            season, g.get("week"), g.get("game_id"), g.get("date"), g.get("home"), g.get("away"),
            g.get("status")))
    for kind, folder in (("stat", "stats"), ("proj", "projections")):
        for name in cache.list(f"nfl/{season}/{folder}"):
            week = int(name.split(".")[0])
            rows = []
            for r in cache.read(f"nfl/{season}/{folder}/{name}") or []:
                st = r.get("stats") or {}
                rows.append((season, week, kind, r["player_id"], r.get("team"), r.get("opponent"),
                             r.get("game_id"), round(league_points(st, scoring), 2),
                             st.get("pts_ppr"), _j(st)))
            con.executemany("INSERT OR REPLACE INTO player_weeks VALUES (?,?,?,?,?,?,?,?,?,?)", rows)


def _load_trending(con, cache):
    for kind in ("add", "drop"):
        for t in cache.read(f"nfl/trending_{kind}.json") or []:
            con.execute("INSERT OR REPLACE INTO trending VALUES (?,?,?)",
                        (kind, t.get("player_id"), t.get("count")))
