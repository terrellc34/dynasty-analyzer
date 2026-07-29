"""Dynasty player values from FantasyCalc (free, has Sleeper IDs to join on).

Endpoint: https://api.fantasycalc.com/values/current?isDynasty=true&numQbs=<1|2>&ppr=<n>
Each row: { value, redraftValue, overallRank, positionRank, trend30Day,
            player: { sleeperId, name, position, maybeAge, maybeTeam, ... } }
"""
from __future__ import annotations

import json
import os
import time
from typing import Any

import requests

CACHE_DIR = os.path.join(os.path.dirname(__file__), ".cache")
TTL = 12 * 60 * 60  # values move slowly; refresh twice a day at most


def _cache_path(is_dynasty: bool, num_qbs: int, ppr: float) -> str:
    return os.path.join(CACHE_DIR, f"fc_dyn{int(is_dynasty)}_qb{num_qbs}_ppr{ppr}.json")


def fetch_values(is_dynasty: bool = True, num_qbs: int = 1, ppr: float = 1,
                 force: bool = False) -> list[dict[str, Any]]:
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = _cache_path(is_dynasty, num_qbs, ppr)
    if not force and os.path.exists(path):
        if time.time() - os.path.getmtime(path) < TTL:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
    url = (f"https://api.fantasycalc.com/values/current?"
           f"isDynasty={str(is_dynasty).lower()}&numQbs={num_qbs}&ppr={ppr}")
    resp = requests.get(url, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    return data


def values_by_sleeper_id(is_dynasty: bool = True, num_qbs: int = 1, ppr: float = 1,
                         force: bool = False) -> dict[str, dict]:
    """Index FantasyCalc rows by Sleeper player_id (string) for fast roster joins."""
    rows = fetch_values(is_dynasty, num_qbs, ppr, force)
    out: dict[str, dict] = {}
    for row in rows:
        p = row.get("player") or {}
        sid = p.get("sleeperId")
        if sid is None:
            continue
        out[str(sid)] = {
            "name": p.get("name"),
            "position": p.get("position"),
            "team": p.get("maybeTeam"),
            "age": p.get("maybeAge"),
            "yoe": p.get("maybeYoe"),
            "value": row.get("value", 0) or 0,
            "redraft_value": row.get("redraftValue", 0) or 0,
            "overall_rank": row.get("overallRank"),
            "position_rank": row.get("positionRank"),
            "trend_30d": row.get("trend30Day"),
        }
    return out
