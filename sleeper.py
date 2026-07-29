"""Sleeper API fetch layer (public, read-only, no auth).

Docs (unofficial): https://docs.sleeper.app/
All endpoints are GET against https://api.sleeper.app/v1/.
"""
from __future__ import annotations

import json
import os
import time
from typing import Any

import requests

BASE = "https://api.sleeper.app/v1"
CACHE_DIR = os.path.join(os.path.dirname(__file__), ".cache")
PLAYERS_CACHE = os.path.join(CACHE_DIR, "players_nfl.json")
PLAYERS_TTL = 24 * 60 * 60  # refresh the big players dump at most once/day


def _get(path: str) -> Any:
    url = f"{BASE}/{path.lstrip('/')}"
    resp = requests.get(url, timeout=30)
    resp.raise_for_status()
    return resp.json()


def get_user(username_or_id: str) -> dict | None:
    """Resolve a username OR numeric user_id to the user object."""
    try:
        return _get(f"user/{username_or_id}")
    except requests.HTTPError:
        return None


def get_user_leagues(user_id: str, season: str | int, sport: str = "nfl") -> list[dict]:
    return _get(f"user/{user_id}/leagues/{sport}/{season}") or []


def get_league(league_id: str) -> dict:
    return _get(f"league/{league_id}")


def get_rosters(league_id: str) -> list[dict]:
    return _get(f"league/{league_id}/rosters") or []


def get_league_users(league_id: str) -> list[dict]:
    return _get(f"league/{league_id}/users") or []


def get_traded_picks(league_id: str) -> list[dict]:
    try:
        return _get(f"league/{league_id}/traded_picks") or []
    except requests.HTTPError:
        return []


def get_players(force: bool = False) -> dict[str, dict]:
    """The full NFL player dictionary keyed by Sleeper player_id.

    This is a large (~5MB) payload; cache to disk and refresh at most daily.
    """
    os.makedirs(CACHE_DIR, exist_ok=True)
    if not force and os.path.exists(PLAYERS_CACHE):
        age = time.time() - os.path.getmtime(PLAYERS_CACHE)
        if age < PLAYERS_TTL:
            with open(PLAYERS_CACHE, "r", encoding="utf-8") as fh:
                return json.load(fh)
    data = _get("players/nfl")
    with open(PLAYERS_CACHE, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    return data


def future_pick_inventory(
    league_id: str,
    rosters: list[dict] | None = None,
    current_season: int | None = None,
    years_out: int = 3,
    rounds: int | None = None,
) -> dict[int, list[dict]]:
    """Which future rookie draft picks each roster currently owns.

    Returns roster_id -> list of picks, each pick a dict:
        {"season": int, "round": int, "orig": int}
    where ``orig`` is the roster_id whose original draft slot it is (this drives
    how early/late the pick lands, based on that team's projected finish).

    Every roster starts owning its own pick in every round for each future
    season; ``traded_picks`` then reassigns individual slots to their current
    holder (``owner_id``).
    """
    lg = get_league(league_id)
    if rosters is None:
        rosters = get_rosters(league_id)
    if current_season is None:
        current_season = int(lg.get("season") or 0)
    if rounds is None:
        rounds = int((lg.get("settings") or {}).get("draft_rounds") or 3)

    roster_ids = [r["roster_id"] for r in rosters]
    seasons = [current_season + i for i in range(1, years_out + 1)]

    # Default: (season, round, orig_slot) owned by the slot's original roster.
    owner: dict[tuple[int, int, int], int] = {}
    for s in seasons:
        for rd in range(1, rounds + 1):
            for rid in roster_ids:
                owner[(s, rd, rid)] = rid

    # Apply trades (only for the future seasons we track).
    for t in get_traded_picks(league_id):
        try:
            s = int(t["season"]); rd = int(t["round"])
            orig = int(t["roster_id"]); cur = int(t["owner_id"])
        except (KeyError, TypeError, ValueError):
            continue
        if s in seasons and (s, rd, orig) in owner:
            owner[(s, rd, orig)] = cur

    inv: dict[int, list[dict]] = {rid: [] for rid in roster_ids}
    for (s, rd, orig), cur in owner.items():
        inv.setdefault(cur, []).append({"season": s, "round": rd, "orig": orig})
    for rid in inv:
        inv[rid].sort(key=lambda p: (p["season"], p["round"], p["orig"]))
    return inv


def season_points(kind: str, season: str | int, scoring: str = "ppr") -> dict[str, dict]:
    """Bulk season fantasy points per player_id -> {'pts': float, 'gp': float}.

    kind='proj' hits the projections feed (forecast); kind='actual' hits the
    stats feed (what really happened). One HTTP call for the whole league,
    cached daily.
    """
    os.makedirs(CACHE_DIR, exist_ok=True)
    cache = os.path.join(CACHE_DIR, f"{kind}pts_{season}_{scoring}.json")
    if os.path.exists(cache) and (time.time() - os.path.getmtime(cache) < PLAYERS_TTL):
        with open(cache, "r", encoding="utf-8") as fh:
            return json.load(fh)
    base = "projections" if kind == "proj" else "stats"
    url = (f"https://api.sleeper.com/{base}/nfl/{season}?season_type=regular"
           f"&position[]=QB&position[]=RB&position[]=WR&position[]=TE&order_by=pts_ppr")
    key = f"pts_{scoring}"
    out: dict[str, dict] = {}
    try:
        rows = requests.get(url, timeout=30).json() or []
        for row in rows:
            pid = row.get("player_id") or (row.get("player") or {}).get("player_id")
            stats = row.get("stats") or {}
            pts = stats.get(key)
            if pid is not None and pts is not None:
                out[str(pid)] = {"pts": float(pts), "gp": float(stats.get("gp") or 0)}
    except (requests.RequestException, ValueError):
        return {}
    with open(cache, "w", encoding="utf-8") as fh:
        json.dump(out, fh)
    return out


def season_projections(season: str | int, scoring: str = "ppr") -> dict[str, float]:
    """Sleeper's season-long projected fantasy points, keyed by player_id."""
    return {pid: d["pts"] for pid, d in season_points("proj", season, scoring).items()}


def attach_projections(values: dict[str, dict], season: str | int,
                       scoring: str = "ppr") -> dict[str, dict]:
    """Stamp per-game production samples onto each valued player for the
    multi-year model:
      proj_points  season projected points (display)
      proj_ppg     current-season projected points per game
      y1_ppg       last season's ACTUAL points per game
      y2_ppg       two seasons ago ACTUAL points per game
    """
    season = int(season)
    proj = season_points("proj", season, scoring)
    y1 = season_points("actual", season - 1, scoring)
    y2 = season_points("actual", season - 2, scoring)

    def ppg(d: dict | None) -> float | None:
        if not d:
            return None
        gp = d.get("gp") or 0
        return round(d["pts"] / gp, 2) if gp else None

    for sid, info in values.items():
        pj = proj.get(str(sid))
        info["proj_points"] = pj["pts"] if pj else None
        info["proj_ppg"] = ppg(pj)
        info["y1_ppg"] = ppg(y1.get(str(sid)))
        info["y2_ppg"] = ppg(y2.get(str(sid)))
    return values


def attach_depth_chart(values: dict[str, dict],
                       players: dict[str, dict] | None = None) -> dict[str, dict]:
    """Enrich a values dict (sleeperId -> info) with NFL depth-chart context.

    Mutates each info in place, adding:
      depth_chart_order  int|None  1 = starter, 2 = backup, 3+ = buried
      depth_chart_pos    str|None  specific alignment (e.g. 'RB', 'SWR')
      nfl_team           str|None
      blocker_value      int       best value among same-team, same-fantasy-position
                                    players AHEAD of them (a superstar ahead => you sit)

    Only fantasy-valued players are considered as blockers, which is all we need
    (studs are always valued). Returns the same dict for convenience.
    """
    from collections import defaultdict
    if players is None:
        players = get_players()

    for sid, info in values.items():
        p = players.get(sid) or {}
        info["depth_chart_order"] = p.get("depth_chart_order")
        info["depth_chart_pos"] = p.get("depth_chart_position")
        info["nfl_team"] = p.get("team")

    tbl: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for info in values.values():
        team, pos, order = info.get("nfl_team"), info.get("position"), info.get("depth_chart_order")
        if team and pos and order is not None:
            tbl[(team, pos)].append(info)

    for info in values.values():
        team, pos, order = info.get("nfl_team"), info.get("position"), info.get("depth_chart_order")
        blocker = 0
        if team and pos and order is not None:
            for mate in tbl[(team, pos)]:
                mo = mate.get("depth_chart_order")
                if mo is not None and mo < order:
                    blocker = max(blocker, int(mate.get("value") or 0))
        info["blocker_value"] = blocker
    return values


def owner_display_map(league_id: str) -> dict[str, str]:
    """roster_id -> team/display name."""
    users = {u["user_id"]: u for u in get_league_users(league_id)}
    rosters = get_rosters(league_id)
    out: dict[str, str] = {}
    for r in rosters:
        uid = r.get("owner_id")
        u = users.get(uid, {})
        meta = u.get("metadata") or {}
        name = meta.get("team_name") or u.get("display_name") or f"Roster {r['roster_id']}"
        out[r["roster_id"]] = name
    return out
