"""Dynasty analysis: team timelines, strategy buckets, and trade matching.

Everything keys off FantasyCalc dynasty `value` (long-term) and `redraft_value`
(win-now), joined to Sleeper rosters by player_id.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Bucket = Literal["Win Now", "Win Soon", "Rebuild"]

# Starting-lineup slots we resolve greedily by value.
FLEX_ELIGIBLE = {"RB", "WR", "TE"}
SUPERFLEX_ELIGIBLE = {"QB", "RB", "WR", "TE"}

# --- Playing-time / production model -------------------------------------
# How much a *backup* actually plays / carries standalone value (order 2, behind
# an average starter), by fantasy position. QB2 almost never plays in 1-QB; RB2
# has real injury/committee value; WR/TE backups less so.
_BACKUP_BASE = {"QB": 0.10, "RB": 0.55, "WR": 0.40, "TE": 0.35}
_ORDER_DECAY = {2: 1.0, 3: 0.6, 4: 0.4}

# Season projected points of a *solid weekly starter* at each position — used to
# normalize a per-game talent estimate into a 0..1 "produces like a starter" factor.
_STARTER_PPG = {"QB": 17.0, "RB": 12.0, "WR": 11.0, "TE": 8.0}

# --- Multi-year dynasty projection ---------------------------------------
# Blend weights for the current-ability (talent) estimate: this year's
# projection + the prior two years' ACTUAL per-game production.
_TALENT_W = {"proj": 0.45, "y1": 0.35, "y2": 0.20}
_DISCOUNT = 0.85          # future seasons discounted (uncertainty compounds, DCF-style)
_OUTLOOK_YEARS = 3        # this season + next two
_GAMES = 17


def _talent_ppg(proj_ppg, y1_ppg, y2_ppg) -> float | None:
    """Current-ability points-per-game: weighted blend of this year's projection
    and the last two years of actual per-game output. Using *per game* means an
    injury-shortened season isn't unfairly punished — a player who dominated in
    limited games keeps a high baseline."""
    samples = []
    if proj_ppg is not None:
        samples.append((proj_ppg, _TALENT_W["proj"]))
    if y1_ppg is not None:
        samples.append((y1_ppg, _TALENT_W["y1"]))
    if y2_ppg is not None:
        samples.append((y2_ppg, _TALENT_W["y2"]))
    if not samples:
        return None
    tw = sum(w for _, w in samples)
    blend = sum(v * w for v, w in samples) / tw
    # Talent floors at half the best healthy season seen (demonstrated ceiling).
    ceiling = max(v for v, _ in samples)
    return round(max(blend, 0.5 * ceiling), 2)


def _aging_mult(position: str, age: float | None) -> float:
    """Position-specific age curve (breakout windows + decline). Multiplier on a
    player's baseline ppg at a given age."""
    if age is None:
        return 1.0
    a = age
    if position == "WR":     # breakout window yrs 2-3 (age 23-24), peak 25-27
        return (0.88 if a <= 21 else 1.02 if a <= 24 else 1.10 if a <= 27
                else 1.00 if a <= 29 else 0.85 if a <= 31 else 0.65)
    if position == "RB":     # peak workload 23-25, steep decline after 28
        return (0.95 if a <= 21 else 1.08 if a <= 25 else 0.95 if a <= 27
                else 0.80 if a <= 28 else 0.60 if a <= 30 else 0.40)
    if position == "TE":     # slow starters, peak 26-29
        return (0.72 if a <= 23 else 0.95 if a <= 25 else 1.08 if a <= 29
                else 0.95 if a <= 31 else 0.70)
    if position == "QB":     # long plateau, decline after ~34
        return (0.90 if a <= 23 else 1.05 if a <= 29 else 1.00 if a <= 34
                else 0.90 if a <= 37 else 0.70)
    return 1.0


def multiyear_outlook(position: str, age: float | None,
                      talent_ppg: float | None) -> dict | None:
    """Project the next ``_OUTLOOK_YEARS`` seasons of per-game output via the age
    curve, then discount future seasons DCF-style into a single outlook score."""
    if talent_ppg is None:
        return None
    cur = _aging_mult(position, age) or 1.0
    years = []
    for t in range(_OUTLOOK_YEARS):
        a = (age + t) if age is not None else None
        mult = (_aging_mult(position, a) / cur) if cur else 1.0
        years.append(round(talent_ppg * mult, 2))
    outlook = sum(years[t] * _GAMES * (_DISCOUNT ** t) for t in range(_OUTLOOK_YEARS))
    return {"years_ppg": years, "outlook": round(outlook)}


def role_score(order: int | None, position: str,
               own_value: int, blocker_value: int) -> float:
    """0..1 estimate of how much a player actually sees the field, from the NFL
    depth chart (fallback when we have no projected points).

    Starters ~1.0. Backups scaled down by how deep they sit AND by how good the
    player(s) ahead of them are — a backup behind a superstar barely plays, while
    a backup rivaling a mediocre starter (committee) keeps real value.
    """
    if order is None:
        return 0.80                       # unknown depth: mild, don't over-penalize
    if order <= 1:
        return 1.0
    base = _BACKUP_BASE.get(position, 0.40) * _ORDER_DECAY.get(order, 0.30)
    if blocker_value and own_value:
        r = min(own_value / blocker_value, 1.0)   # ~1 => you rival him; <<1 => he's a stud
        base *= 0.25 + 0.75 * r                    # stud ahead -> x0.25 ; even -> x1.0
    return round(min(base, 0.90), 3)


def production_score(talent_ppg: float | None, position: str,
                     order: int | None, own_value: int, blocker_value: int) -> float:
    """0..1 expected weekly output vs a starter, from the multi-year *talent* ppg
    (projection blended with prior-year actuals). Falls back to the depth-chart
    heuristic only when a player has no projection or stat history."""
    if talent_ppg is not None:
        base = _STARTER_PPG.get(position, 10.0)
        return round(min(talent_ppg / base, 1.0), 3)
    return role_score(order, position, own_value, blocker_value)


@dataclass
class PlayerLine:
    player_id: str
    name: str
    position: str
    age: float | None
    value: int
    redraft_value: int
    trend_30d: int | None
    is_starter: bool = False
    depth_chart_order: int | None = None
    depth_chart_pos: str | None = None
    blocker_value: int = 0
    proj_points: float | None = None
    proj_ppg: float | None = None
    y1_ppg: float | None = None
    y2_ppg: float | None = None

    @property
    def talent_ppg(self) -> float | None:
        """Current-ability points/game: projection blended with prior-2-yr actuals."""
        return _talent_ppg(self.proj_ppg, self.y1_ppg, self.y2_ppg)

    @property
    def startability(self) -> float:
        """How much this player produces vs a starter (0..1). Multi-year talent
        ppg first, depth-chart heuristic as fallback — see production_score."""
        return production_score(self.talent_ppg, self.position,
                                self.depth_chart_order, self.value, self.blocker_value)

    @property
    def outlook(self) -> int:
        """Discounted 3-year projected production (points) via the age curve."""
        m = multiyear_outlook(self.position, self.age, self.talent_ppg)
        return m["outlook"] if m else 0

    @property
    def years_ppg(self) -> list[float]:
        m = multiyear_outlook(self.position, self.age, self.talent_ppg)
        return m["years_ppg"] if m else []

    @property
    def eff_value(self) -> int:
        """Dynasty value discounted by real playing time — what this player is
        actually worth to your *starting lineup right now* (a buried backup is
        worth a fraction of his raw value week to week)."""
        return round(self.value * self.startability)


@dataclass
class PickLine:
    season: int
    round: int
    orig: int              # roster_id whose draft slot this is (drives early/late)
    value: int = 0
    label: str = ""        # e.g. "2027 1st (early)"

    # --- uniform "asset" interface so picks trade like players ---
    @property
    def name(self) -> str:
        return self.label or f"{self.season} R{self.round}"

    @property
    def position(self) -> str:
        return "PICK"

    @property
    def age(self) -> None:
        return None

    @property
    def redraft_value(self) -> int:
        return int(self.value * 0.2)   # picks are future assets, little win-now use

    @property
    def trend_30d(self) -> None:
        return None

    @property
    def is_starter(self) -> bool:
        return False

    @property
    def startability(self) -> float:
        return 1.0

    @property
    def eff_value(self) -> int:
        return self.value

    @property
    def depth_chart_order(self) -> None:
        return None

    @property
    def blocker_value(self) -> int:
        return 0

    @property
    def player_id(self) -> str:
        return f"pick-{self.season}-{self.round}-{self.orig}"


@dataclass
class TeamProfile:
    roster_id: int
    name: str
    players: list[PlayerLine] = field(default_factory=list)
    total_value: int = 0
    redraft_value: int = 0
    effective_value: int = 0        # roster value weighted by real playing time
    outlook_value: int = 0          # discounted 3-year projected production
    vw_age: float = 0.0
    youth_value: int = 0
    veteran_value: int = 0
    value_pct: float = 0.0          # percentile of capital in league (0..1)
    bucket: Bucket = "Win Soon"
    starters_value: int = 0
    picks: list[PickLine] = field(default_factory=list)
    picks_value: int = 0            # weighted, discounted draft capital
    capital: int = 0                # total_value + picks_value (used for buckets)
    pos_stats: dict = field(default_factory=dict)

    @property
    def bench(self) -> list[PlayerLine]:
        return [p for p in self.players if not p.is_starter]

    @property
    def starters(self) -> list[PlayerLine]:
        return [p for p in self.players if p.is_starter]

    @property
    def first_round_picks(self) -> list[PickLine]:
        return [p for p in self.picks if p.round == 1]


def _starting_slots(roster_positions: list[str]) -> dict[str, int]:
    slots: dict[str, int] = {}
    for pos in roster_positions:
        if pos in ("BN", "IR", "TAXI"):
            continue
        slots[pos] = slots.get(pos, 0) + 1
    return slots


def _assign_starters(players: list[PlayerLine], slots: dict[str, int]) -> None:
    """Greedy: fill fixed positions by playable value, then FLEX/SUPER_FLEX.

    Ranks by ``eff_value`` (value × real playing time) so a buried backup never
    counts as a lineup contributor over a lower-owned player who actually starts.
    """
    by_pos: dict[str, list[PlayerLine]] = {}
    for p in players:
        by_pos.setdefault(p.position, []).append(p)
    for lst in by_pos.values():
        lst.sort(key=lambda x: x.eff_value, reverse=True)

    used: set[str] = set()
    # fixed slots first
    for pos, count in slots.items():
        if pos in ("FLEX", "SUPER_FLEX", "REC_FLEX"):
            continue
        for p in by_pos.get(pos, [])[:count]:
            p.is_starter = True
            used.add(p.player_id)

    def fill_flex(eligible: set[str], count: int) -> None:
        pool = sorted(
            [p for p in players if p.position in eligible and p.player_id not in used],
            key=lambda x: x.eff_value, reverse=True,
        )
        for p in pool[:count]:
            p.is_starter = True
            used.add(p.player_id)

    fill_flex(FLEX_ELIGIBLE, slots.get("FLEX", 0) + slots.get("REC_FLEX", 0))
    fill_flex(SUPERFLEX_ELIGIBLE, slots.get("SUPER_FLEX", 0))


def _best_lineup_value(players: list, slots: dict[str, int]) -> int:
    """Value of the optimal starting lineup from `players` (non-mutating).

    Uses ``eff_value`` (playing-time-weighted) so the lineup reflects real
    weekly output, not buried depth. Picks (position 'PICK') never start. An
    unfillable slot contributes nothing — which is how gutting a position shows
    up as a lineup drop.
    """
    by_pos: dict[str, list] = {}
    for p in players:
        by_pos.setdefault(p.position, []).append(p)
    for lst in by_pos.values():
        lst.sort(key=lambda x: x.eff_value, reverse=True)

    used: set[str] = set()
    total = 0
    for pos, count in slots.items():
        if pos in ("FLEX", "SUPER_FLEX", "REC_FLEX"):
            continue
        for p in by_pos.get(pos, [])[:count]:
            used.add(p.player_id)
            total += p.eff_value

    def fill(eligible: set[str], count: int) -> int:
        pool = sorted([p for p in players if p.position in eligible and p.player_id not in used],
                      key=lambda x: x.eff_value, reverse=True)
        s = 0
        for p in pool[:count]:
            used.add(p.player_id)
            s += p.eff_value
        return s

    total += fill(FLEX_ELIGIBLE, slots.get("FLEX", 0) + slots.get("REC_FLEX", 0))
    total += fill(SUPERFLEX_ELIGIBLE, slots.get("SUPER_FLEX", 0))
    return total


def evaluate_trade(me: "TeamProfile", get_pkg: list, send_pkg: list,
                   my_strategy: Bucket, slots: dict[str, int]) -> dict:
    """Does this trade actually make the team better *after* it's completed?

    Simulates the post-trade roster and measures the change in the optimal
    starting-lineup value, plus the net swing in future draft capital. Gates
    and scores by strategy:
      - Win Now  : must not weaken starters; picks nearly worthless.
      - Win Soon : tiny starter dip OK if it buys youth/picks.
      - Rebuild  : starter dip is fine when trading win-now vets for youth/picks.
    """
    send_ids = {a.player_id for a in send_pkg}
    get_players = [a for a in get_pkg if a.position != "PICK"]
    post_players = [p for p in me.players if p.player_id not in send_ids] + get_players

    before = _best_lineup_value(me.players, slots)
    after = _best_lineup_value(post_players, slots)
    lineup_delta = after - before

    pick_delta = (sum(a.value for a in get_pkg if a.position == "PICK")
                  - sum(a.value for a in send_pkg if a.position == "PICK"))
    # Youth swing (ascending assets), for the rebuild lens.
    youth = lambda lst: sum(a.value for a in lst if a.position != "PICK" and a.age and a.age <= 25)
    youth_delta = youth(get_pkg) - youth([a for a in send_pkg])

    # Snap/role swing kept as an explicit, human-readable signal (the lineup
    # value above is already playing-time-weighted, so this is for display/tags).
    play = lambda a: a.value * a.startability
    get_role = sum(play(a) for a in get_pkg if a.position != "PICK")
    send_role = sum(play(a) for a in send_pkg if a.position != "PICK")
    role_delta = get_role - send_role

    base = max(before, 1)
    if my_strategy == "Win Now":
        ok = lineup_delta >= -0.01 * base
        improve = lineup_delta + 0.1 * pick_delta
    elif my_strategy == "Win Soon":
        ok = lineup_delta >= -0.03 * base
        improve = lineup_delta + 0.5 * pick_delta + 0.3 * youth_delta
    else:  # Rebuild
        ok = True
        improve = 0.3 * lineup_delta + pick_delta + youth_delta

    return {"ok": ok, "lineup_delta": lineup_delta, "pick_delta": pick_delta,
            "youth_delta": youth_delta, "role_delta": round(role_delta),
            "get_role": round(get_role), "send_role": round(send_role),
            "improve": improve, "before": before, "after": after}


def build_team(roster: dict, name: str, values: dict[str, dict],
               slots: dict[str, int]) -> TeamProfile:
    lines: list[PlayerLine] = []
    for pid in (roster.get("players") or []):
        v = values.get(str(pid))
        if not v or not v.get("position"):
            continue  # unvalued (K/DEF often missing, deep stashes) -> skip from value math
        lines.append(PlayerLine(
            player_id=str(pid), name=v["name"], position=v["position"],
            age=v.get("age"), value=int(v["value"]), redraft_value=int(v["redraft_value"]),
            trend_30d=v.get("trend_30d"),
            depth_chart_order=v.get("depth_chart_order"),
            depth_chart_pos=v.get("depth_chart_pos"),
            blocker_value=int(v.get("blocker_value") or 0),
            proj_points=v.get("proj_points"),
            proj_ppg=v.get("proj_ppg"),
            y1_ppg=v.get("y1_ppg"),
            y2_ppg=v.get("y2_ppg"),
        ))
    _assign_starters(lines, slots)

    total = sum(p.value for p in lines)
    redraft = sum(p.redraft_value for p in lines)
    effective = sum(p.eff_value for p in lines)
    outlook = sum(p.outlook for p in lines)
    aged = [(p.value, p.age) for p in lines if p.age]
    vw_age = (sum(v * a for v, a in aged) / sum(v for v, _ in aged)) if aged else 0.0
    youth = sum(p.value for p in lines if p.age and p.age <= 24)
    vet = sum(p.value for p in lines if p.age and p.age >= 28)

    return TeamProfile(
        roster_id=roster["roster_id"], name=name, players=lines,
        total_value=total, redraft_value=redraft, effective_value=effective,
        outlook_value=outlook,
        vw_age=round(vw_age, 1),
        youth_value=youth, veteran_value=vet,
        starters_value=sum(p.eff_value for p in lines if p.is_starter),
        capital=total,
    )


# ---- Draft-pick capital ---------------------------------------------------

# Base dynasty value of a "mid" pick per round (FantasyCalc-ish 1QB scale).
PICK_BASE = {1: 4000, 2: 1400, 3: 500, 4: 200}
# How much later years are discounted (index = seasons out - 1).
YEAR_DISCOUNT = [1.0, 0.82, 0.66, 0.55]


def _slot_multiplier(rnd: int, orig_pct: float) -> tuple[float, str]:
    """Early picks (from weak teams) are worth more; late picks less.

    ``orig_pct`` is the projected-finish percentile of the slot's original
    team (0 = worst → earliest pick, 1 = best → latest pick). Spread is widest
    for 1sts and dampens for later rounds.
    """
    spread = {1: 0.45, 2: 0.22, 3: 0.12}.get(rnd, 0.10)
    mult = 1.0 + spread * (1.0 - 2.0 * orig_pct)   # pct 0 -> 1+spread, pct 1 -> 1-spread
    if orig_pct <= 0.33:
        tier = "early"
    elif orig_pct >= 0.66:
        tier = "late"
    else:
        tier = "mid"
    return mult, tier


def attach_pick_values(teams: list[TeamProfile], inventory: dict[int, list[dict]],
                       current_season: int, weight: float = 0.8) -> None:
    """Value each team's future picks and fold them into ``capital`` (in place).

    ``weight`` (0..1) globally scales pick capital so picks inform — but don't
    dominate — bucketing, since a pick is a less-certain asset than a rostered
    player.
    """
    # Projected finish comes from player-only value (picks don't set the slot).
    ordered = sorted(teams, key=lambda t: t.total_value)
    n = max(len(ordered), 1)
    orig_pct = {t.roster_id: (i + 0.5) / n for i, t in enumerate(ordered)}

    for t in teams:
        picks: list[PickLine] = []
        for pk in inventory.get(t.roster_id, []):
            rnd = int(pk["round"]); season = int(pk["season"])
            base = PICK_BASE.get(rnd, 150)
            years_out = max(season - current_season, 1)
            disc = YEAR_DISCOUNT[min(years_out - 1, len(YEAR_DISCOUNT) - 1)]
            mult, tier = _slot_multiplier(rnd, orig_pct.get(pk["orig"], 0.5))
            val = int(round(base * disc * mult * weight))
            ord_suffix = {1: "1st", 2: "2nd", 3: "3rd"}.get(rnd, f"{rnd}th")
            picks.append(PickLine(
                season=season, round=rnd, orig=pk["orig"], value=val,
                label=f"{season} {ord_suffix} ({tier})",
            ))
        picks.sort(key=lambda p: (-p.value, p.season, p.round))
        t.picks = picks
        t.picks_value = sum(p.value for p in picks)
        t.capital = t.total_value + t.picks_value
        # Picks are future/youth assets — count them toward youth capital.
        t.youth_value += t.picks_value


# ---- Positional strengths / weaknesses ------------------------------------

CORE_POSITIONS = ["QB", "RB", "WR", "TE"]


def analyze_positions(teams: list[TeamProfile]) -> None:
    """Score each team's positional depth vs the league average (in place).

    Sets ``team.pos_stats[pos] = {value, eff_value, starter_value, count,
    avg_age, ratio, grade}``. The league-relative ``ratio``/``grade`` are based
    on **eff_value** (playing-time-weighted) so a position stacked with buried
    backups grades as the thin spot it really is, while ``value`` still reports
    raw dynasty asset value at the position.
    """
    # League average PLAYABLE value per position (across all teams).
    league_pos_val: dict[str, float] = {p: 0.0 for p in CORE_POSITIONS}
    for t in teams:
        for p in t.players:
            if p.position in league_pos_val:
                league_pos_val[p.position] += p.eff_value
    n = max(len(teams), 1)
    league_avg = {p: (v / n) or 1.0 for p, v in league_pos_val.items()}

    for t in teams:
        stats: dict[str, dict] = {}
        for pos in CORE_POSITIONS:
            plist = [p for p in t.players if p.position == pos]
            val = sum(p.value for p in plist)
            eff = sum(p.eff_value for p in plist)
            starter_val = sum(p.eff_value for p in plist if p.is_starter)
            aged = [(p.value, p.age) for p in plist if p.age]
            avg_age = round(sum(v * a for v, a in aged) / sum(v for v, _ in aged), 1) if aged else None
            ratio = eff / league_avg[pos]
            grade = _pos_grade(ratio)
            stats[pos] = {
                "value": val, "eff_value": eff, "starter_value": starter_val,
                "count": len(plist), "avg_age": avg_age,
                "ratio": round(ratio, 2), "grade": grade,
            }
        t.pos_stats = stats


def _pos_grade(ratio: float) -> str:
    if ratio >= 1.4:
        return "A"
    if ratio >= 1.1:
        return "B"
    if ratio >= 0.8:
        return "C"
    if ratio >= 0.55:
        return "D"
    return "F"


def strongest_weakest(team: TeamProfile) -> tuple[list[tuple[str, dict]], list[tuple[str, dict]]]:
    """Return (strongest_first, weakest_first) position lists by league-relative ratio."""
    items = sorted(team.pos_stats.items(), key=lambda kv: kv[1]["ratio"], reverse=True)
    return items, list(reversed(items))


def classify_league(teams: list[TeamProfile]) -> None:
    """Assign value percentile + strategy bucket to each team (in place).

    Ranks on ``capital`` (players + weighted draft picks) so a pick-rich
    rebuilder isn't judged as barren as its raw roster value alone.
    """
    ordered = sorted(teams, key=lambda t: t.capital or t.total_value)
    n = len(ordered)
    for i, t in enumerate(ordered):
        t.value_pct = (i + 0.5) / n  # 0 (worst) .. 1 (best)
        if t.value_pct >= 0.60:
            t.bucket = "Win Now" if t.vw_age >= 26.0 else "Win Soon"
        elif t.value_pct <= 0.35:
            t.bucket = "Rebuild"
        else:
            t.bucket = "Win Now" if t.vw_age >= 27.0 else "Win Soon"


# ---- Trade matching -------------------------------------------------------

# How well two strategies complement each other as trade partners (0..1).
_COMPLEMENT = {
    ("Win Now", "Rebuild"): 1.0,
    ("Rebuild", "Win Now"): 1.0,
    ("Win Now", "Win Soon"): 0.6,
    ("Win Soon", "Win Now"): 0.6,
    ("Rebuild", "Win Soon"): 0.6,
    ("Win Soon", "Rebuild"): 0.6,
    ("Win Soon", "Win Soon"): 0.4,
    ("Win Now", "Win Now"): 0.2,
    ("Rebuild", "Rebuild"): 0.2,
}


def _is_pick(a) -> bool:
    return isinstance(a, PickLine)


def _wants(bucket: Bucket, a, target_positions: set[str] | None = None) -> float:
    """How much a team in `bucket` wants asset `a` (player or pick), 0..1.

    `target_positions` (only meaningful for the acquiring team) boosts players
    at positions the team is trying to shore up.
    """
    if _is_pick(a):
        # Draft picks: rebuilders covet them, contenders less so.
        base = {"Rebuild": 1.0, "Win Soon": 0.55, "Win Now": 0.25}[bucket]
        # A near, early 1st is universally desirable; nudge contenders up for those.
        if a.round == 1 and bucket == "Win Now":
            base = 0.4
        return base

    age = a.age or 26
    if bucket == "Win Now":
        prod = a.redraft_value / max(a.value, 1)
        prime = 1.0 if age <= 28 else 0.6
        w = min(1.0, prod * prime)
    elif bucket == "Rebuild":
        young = 1.0 if age <= 24 else (0.5 if age <= 26 else 0.15)
        trend = 1.0 if (a.trend_30d or 0) >= 0 else 0.7
        w = young * trend
    else:  # Win Soon
        w = 1.0 if age <= 26 else 0.5

    # Weakest-position bias, weighted by strategy: multiply the strategy-fit
    # want so a rebuilder still only gets *young* fills and a win-now team gets
    # *proven* ones (a bad-fit player at a weak spot stays below threshold).
    if target_positions and a.position in target_positions:
        boost = {"Win Now": 1.8, "Win Soon": 1.7, "Rebuild": 1.9}[bucket]
        w = min(1.0, w * boost)
    return w


def _sell_high(bucket: Bucket, a) -> float:
    """How willing a team in `bucket` is to move asset `a` (player or pick)."""
    if _is_pick(a):
        # Contenders flip future picks for now; rebuilders hoard them.
        return {"Win Now": 1.0, "Win Soon": 0.5, "Rebuild": 0.15}[bucket]

    age = a.age or 26
    if bucket == "Win Now":
        return 1.0 if age <= 23 else 0.4
    if bucket == "Rebuild":
        return 1.0 if age >= 27 else (0.5 if age >= 25 else 0.15)
    return 0.5


def suggest_partners(me: TeamProfile, others: list[TeamProfile],
                     my_strategy: Bucket) -> list[dict]:
    ranked = []
    for o in others:
        score = _COMPLEMENT.get((my_strategy, o.bucket), 0.3)
        ranked.append({"team": o, "complement": score})
    ranked.sort(key=lambda x: x["complement"], reverse=True)
    return ranked


def suggest_trades(me: TeamProfile, partner: TeamProfile, my_strategy: Bucket,
                   tolerance: float = 0.08, max_ideas: int = 5,
                   include_picks: bool = True,
                   target_positions: set[str] | None = None,
                   protected_ids: set[str] | None = None,
                   slots: dict[str, int] | None = None) -> list[dict]:
    """Find value-fair swaps that also improve the team once completed.

    Targets = partner assets I want & they'd sell.
    Gives   = my assets they want & I'd sell.

    include_picks   — allow future draft picks as trade chips on either side.
    target_positions— bias the assets I try to acquire toward these positions
                      (typically my weakest spots), weighted by my strategy.
    protected_ids   — my player_ids that must never appear on the Send side.
    slots           — starting-lineup slots; when given, trades are simulated
                      and only kept if they actually improve the team (per
                      strategy). This is what stops "fair on value but guts my
                      lineup" swaps.
    """
    protected_ids = protected_ids or set()
    my_assets = list(me.players) + (list(me.picks) if include_picks else [])
    partner_assets = list(partner.players) + (list(partner.picks) if include_picks else [])

    targets = sorted(
        [p for p in partner_assets
         if _wants(my_strategy, p, target_positions) >= 0.5 and _sell_high(partner.bucket, p) >= 0.4],
        key=lambda p: (_wants(my_strategy, p, target_positions), p.value), reverse=True,
    )
    gives = sorted(
        [p for p in my_assets
         if p.player_id not in protected_ids
         and _wants(partner.bucket, p) >= 0.5 and _sell_high(my_strategy, p) >= 0.4],
        key=lambda p: (_wants(partner.bucket, p), p.value), reverse=True,
    )

    ideas: list[dict] = []
    seen: set[tuple] = set()
    partner_picks = [t for t in targets if t.position == "PICK"]
    partner_players = [t for t in targets if t.position != "PICK"]

    # Build candidate GET-side packages (what I acquire), each capped at 5.
    target_pkgs: list[list] = []
    for anchor in partner_players[:8]:
        target_pkgs.append([anchor])
        if partner_picks:                       # get a player AND a pick back
            target_pkgs.append([anchor, partner_picks[0]])
    # a blockbuster: my two most-wanted players together
    if len(partner_players) >= 2:
        target_pkgs.append(partner_players[:2])
    for pk in partner_picks[:2]:                # or lead with draft capital
        target_pkgs.append([pk])

    for get_pkg in target_pkgs:
        if len(ideas) >= max_ideas:
            break
        if len(get_pkg) > 5:
            continue
        get_val = sum(a.value for a in get_pkg)
        send_pkg, send_val = _assemble_package(gives, get_val, tolerance, max_items=5)
        if not send_pkg:
            continue
        key = (frozenset(a.player_id for a in get_pkg),
               frozenset(a.player_id for a in send_pkg))
        if key in seen:
            continue
        seen.add(key)
        ev = evaluate_trade(me, get_pkg, send_pkg, my_strategy, slots) if slots else None
        if ev and not ev["ok"]:
            continue                       # would make the team worse — skip it
        meta = _idea_meta(get_pkg, send_pkg, get_val, send_val,
                          my_strategy, partner.bucket, target_positions, ev)
        ideas.append({
            "get": get_pkg[0], "get_pkg": get_pkg, "send": send_pkg,
            "get_value": get_val, "send_value": send_val,
            **meta,
        })

    ideas.sort(key=lambda x: x["score"], reverse=True)
    return ideas[:max_ideas]


def _assemble_package(pool: list, target: int, tol: float, max_items: int = 5,
                      exclude: set[str] | None = None) -> tuple[list, int]:
    """Greedily assemble assets from `pool` summing within `tol` of `target`.

    Biggest-first, skipping any single item that would overshoot the band,
    until the running total lands inside [target*(1-tol), target*(1+tol)].
    """
    exclude = exclude or set()
    cand = sorted((a for a in pool if a.player_id not in exclude),
                  key=lambda a: a.value, reverse=True)
    lo, hi = target * (1 - tol), target * (1 + tol)
    pkg: list = []
    total = 0
    for a in cand:
        if len(pkg) >= max_items:
            break
        if total + a.value <= hi:
            pkg.append(a)
            total += a.value
        if lo <= total <= hi:
            break
    if pkg and lo <= total <= hi:
        return pkg, total
    return [], 0


# Fun flavor for each idea.
def _fairness(get_val: int, send_val: int) -> tuple[str, str]:
    hi = max(get_val, send_val, 1)
    diff = (get_val - send_val) / hi
    if abs(diff) <= 0.03:
        return "⚖️", "Dead even"
    if diff > 0:
        return ("🟢", "You win big") if diff > 0.08 else ("🟢", "Slight win for you")
    return ("🟡", "You overpay a bit") if diff > -0.08 else ("🔴", "You overpay")


def _idea_meta(get_pkg: list, send_pkg: list, get_val: int, send_val: int,
               my_strategy: Bucket, partner_bucket: Bucket,
               target_positions: set[str] | None, ev: dict | None = None) -> dict:
    tags: list[str] = []
    get_positions = {a.position for a in get_pkg}
    if target_positions and (get_positions & target_positions):
        filled = ", ".join(sorted(get_positions & target_positions))
        tags.append(f"🎯 Fills {filled}")
    if get_val >= 5000 or len(get_pkg) >= 2 and get_val >= 4000:
        tags.append("💎 Blockbuster")
    if any(a.position == "PICK" for a in get_pkg):
        tags.append("📦 Picks back")
    if any(a.position == "PICK" for a in send_pkg):
        tags.append("🔄 Move a pick")
    if any((getattr(a, "trend_30d", 0) or 0) < 0 for a in get_pkg):
        tags.append("📉 Buy-low")
    if any(a.age and a.age >= 28 for a in send_pkg):
        tags.append("🧓 Sell-high")

    # Playing-time flag: acquiring a buried backup who barely sees the field.
    buried_in = [a for a in get_pkg if a.position != "PICK" and a.startability < 0.35]
    if buried_in:
        b = min(buried_in, key=lambda a: a.startability)
        role_lbl = {2: "backup", 3: "3rd string"}.get(b.depth_chart_order or 0, "buried")
        tags.append(f"🪑 {b.name.split()[-1]} barely plays ({role_lbl})")

    # Post-trade lineup read.
    lineup_mult = 1.0
    if ev is not None:
        ld = ev["lineup_delta"]
        if ld > 150:
            tags.append(f"✅ Upgrades starters (+{ld:,})")
            lineup_mult = 1.35
        elif ld >= -150:
            tags.append("➖ Lineup-neutral")
            lineup_mult = 1.0
        elif my_strategy == "Rebuild":
            tags.append(f"🌱 Future-focused ({ld:,} now)")
            lineup_mult = 1.1
        else:
            tags.append(f"⚠️ Weakens lineup ({ld:,})")
            lineup_mult = 0.6

    emoji, verdict = _fairness(get_val, send_val)

    # Score for the league-wide "best move" ranking.
    complement = _COMPLEMENT.get((my_strategy, partner_bucket), 0.3)
    want = sum(_wants(my_strategy, a, target_positions) for a in get_pkg) / len(get_pkg)
    fairness_bonus = 1.0 - min(abs(get_val - send_val) / max(get_val, 1), 0.25)
    weakness_bonus = 1.25 if (target_positions and (get_positions & target_positions)) else 1.0
    simplicity = 1.0 / (1 + 0.15 * (len(get_pkg) + len(send_pkg) - 2))
    score = complement * want * fairness_bonus * weakness_bonus * simplicity * lineup_mult
    return {"tags": tags, "fair_emoji": emoji, "fair_text": verdict,
            "score": round(score, 4),
            "lineup_delta": ev["lineup_delta"] if ev else None}


def best_offer(me: TeamProfile, teams: list[TeamProfile], my_strategy: Bucket,
               tolerance: float = 0.08, include_picks: bool = True,
               target_positions: set[str] | None = None,
               protected_ids: set[str] | None = None, top_n: int = 3,
               slots: dict[str, int] | None = None) -> list[dict]:
    """Scan the whole league and return the best realistic offers, ranked."""
    all_ideas: list[dict] = []
    for o in teams:
        if o.roster_id == me.roster_id:
            continue
        for idea in suggest_trades(me, o, my_strategy, tolerance=tolerance, max_ideas=4,
                                   include_picks=include_picks,
                                   target_positions=target_positions,
                                   protected_ids=protected_ids, slots=slots):
            idea = dict(idea)
            idea["partner"] = o
            all_ideas.append(idea)
    all_ideas.sort(key=lambda x: x["score"], reverse=True)
    return all_ideas[:top_n]
