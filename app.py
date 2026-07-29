"""Dynasty Longevity & Trade Analyzer — Streamlit app.

Run:  streamlit run app.py
Enter a Sleeper username (or league_id), pick your team + strategy bucket,
and get: league-wide strategy map, your roster timeline, best trade partners,
and concrete value-fair trade ideas.
"""
from __future__ import annotations

import datetime as _dt

import pandas as pd
import streamlit as st

import sleeper
import values as fcvalues
from analysis import (
    build_team, classify_league, suggest_partners, suggest_trades,
    attach_pick_values, analyze_positions, strongest_weakest, best_offer,
    _starting_slots,
)

st.set_page_config(page_title="Dynasty Analyzer", page_icon="🏈", layout="wide")

CSS = """
<style>
:root{--muted:#8A90A2;}
.block-container{padding-top:1.4rem; max-width:1200px;}
.dz-hero{background:linear-gradient(135deg,#16283a 0%,#171A23 70%);border:1px solid #232838;
  border-radius:16px;padding:16px 22px;margin-bottom:12px;}
.dz-hero .t{font-size:25px;font-weight:800;margin:0;}
.dz-hero .s{color:var(--muted);font-size:13px;margin-top:2px;}
.dz-cards{display:flex;gap:12px;flex-wrap:wrap;margin:4px 0 8px;}
.dz-card{background:#171A23;border:1px solid #232838;border-radius:14px;padding:11px 16px;flex:1;min-width:110px;}
.dz-card .l{color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.05em;}
.dz-card .v{font-size:21px;font-weight:800;margin-top:3px;}
.badge{display:inline-block;padding:2px 11px;border-radius:999px;font-size:12px;font-weight:700;}
.b-now{background:rgba(255,107,94,.16);color:#FF8B7E;border:1px solid rgba(255,107,94,.4);}
.b-soon{background:rgba(245,196,81,.16);color:#F5C451;border:1px solid rgba(245,196,81,.4);}
.b-rebuild{background:rgba(91,157,255,.16);color:#7FB2FF;border:1px solid rgba(91,157,255,.4);}
.grade{display:inline-block;width:24px;height:24px;line-height:24px;text-align:center;border-radius:7px;font-weight:800;font-size:12px;margin-right:4px;}
.g-A{background:#0f5132;color:#57e39a;}.g-B{background:#134e4a;color:#5eead4;}
.g-C{background:#544515;color:#f5c451;}.g-D{background:#5a2f14;color:#ff9d5c;}.g-F{background:#5a1a1a;color:#ff7a7a;}
.trade{background:#171A23;border:1px solid #232838;border-left:4px solid #37C871;border-radius:12px;padding:11px 14px;margin:8px 0;}
.trade.best{border-left:4px solid #F5C451;background:linear-gradient(135deg,#20272f,#171A23);}
.trade .get{color:#7fe7a8;font-weight:700;}.trade .send{color:#ffb3a8;font-weight:700;}
.trade .fair{float:right;font-size:12px;font-weight:700;color:var(--muted);}
.tag{display:inline-block;background:#222838;color:#c7ccdb;border-radius:6px;padding:1px 8px;font-size:11px;margin:2px 6px 0 0;}
.small{color:var(--muted);font-size:12px;}

/* --- Welcome / instructions (landing) --- */
.welcome{background:#141824;border:1px solid #232838;border-radius:16px;padding:18px 22px;margin-top:4px;}
.welcome .wtitle{font-size:15px;font-weight:800;color:#37C871;text-transform:uppercase;
  letter-spacing:.05em;margin:14px 0 8px;}
.welcome .wtitle:first-child{margin-top:0;}
.welcome .wlead{color:#C7CCDB;font-size:14px;line-height:1.5;margin:0;}
.feat{display:flex;gap:10px;align-items:flex-start;background:#171A23;border:1px solid #232838;
  border-radius:12px;padding:11px 13px;flex:1;min-width:240px;}
.feat .fi{font-size:22px;line-height:1;}
.feat b{color:#E6E8EF;font-size:14px;}
.wsteps{margin:4px 0 0;padding-left:20px;color:#C7CCDB;font-size:14px;line-height:1.7;}
@media (max-width:640px){
  .welcome{padding:14px 15px;}
  .feat{min-width:calc(100% - 0px);}
}

/* --- Mobile / tablet responsiveness --- */
[data-testid="stDataFrame"]{overflow-x:auto;}
@media (max-width:640px){
  .block-container{padding:.7rem .6rem 2rem;max-width:100%;}
  .dz-hero{padding:12px 14px;border-radius:12px;}
  .dz-hero .t{font-size:18px;line-height:1.2;}
  .dz-hero .s{font-size:11px;}
  .dz-cards{gap:8px;}
  .dz-card{min-width:calc(50% - 6px);padding:9px 12px;border-radius:12px;}
  .dz-card .v{font-size:17px;}
  .dz-card .l{font-size:10px;}
  .trade{padding:10px 12px;}
  .trade .fair{float:none;display:block;margin-bottom:2px;}
  /* fat-finger friendly controls */
  .stButton>button{min-height:46px;font-size:16px;}
  [role="radiogroup"] label{padding:8px 6px;}
  [data-baseweb="select"]{min-height:44px;}
}
</style>"""
st.markdown(CSS, unsafe_allow_html=True)
st.markdown(
    '<div class="dz-hero"><div class="t">🏈 Dynasty Longevity &amp; Trade Analyzer</div>'
    '<div class="s">Sleeper league data + FantasyCalc dynasty values · a passion project, not fantasy advice 😄</div></div>',
    unsafe_allow_html=True,
)

_B_CLS = {"Win Now": "b-now", "Win Soon": "b-soon", "Rebuild": "b-rebuild"}


def bucket_badge(b: str) -> str:
    return f'<span class="badge {_B_CLS.get(b, "b-soon")}">{b}</span>'


def grade_chip(g: str) -> str:
    return f'<span class="grade g-{g}">{g}</span>'


def cards(items: list[tuple[str, str]]) -> None:
    html = '<div class="dz-cards">' + "".join(
        f'<div class="dz-card"><div class="l">{l}</div><div class="v">{v}</div></div>' for l, v in items
    ) + "</div>"
    st.markdown(html, unsafe_allow_html=True)


def _asset_str(a) -> str:
    if a.position == "PICK":
        return f'{a.name} <span class="small">(PICK · {a.value:,})</span>'
    role = ""
    order = getattr(a, "depth_chart_order", None)
    if order is not None:
        if order <= 1:
            role = ' · <span class="small">starter</span>'
        else:
            lbl = {2: "backup", 3: "3rd string"}.get(order, f"{order}th string")
            warn = " ⚠️" if getattr(a, "startability", 1.0) < 0.35 else ""
            role = f' · <span class="small">{lbl}{warn}</span>'
    return f'{a.name} <span class="small">({a.position} · {a.value:,})</span>{role}'


def trade_card(idea: dict, best: bool = False, partner_name: str | None = None) -> None:
    get_pkg = idea.get("get_pkg", [idea["get"]])
    get_str = " + ".join(_asset_str(a) for a in get_pkg)
    send_str = " + ".join(_asset_str(a) for a in idea["send"])
    tags = "".join(f'<span class="tag">{t}</span>' for t in idea.get("tags", []))
    hdr = f'<span class="small">vs {partner_name}</span> ' if partner_name else ""
    st.markdown(
        f'<div class="trade {"best" if best else ""}">'
        f'<div class="fair">{idea.get("fair_emoji","")} {idea.get("fair_text","")}</div>'
        f'{hdr}'
        f'<div><span class="get">⬇ GET</span> {get_str} <span class="small">· {idea["get_value"]:,}</span></div>'
        f'<div><span class="send">⬆ SEND</span> {send_str} <span class="small">· {idea["send_value"]:,}</span></div>'
        f'<div style="margin-top:5px">{tags}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )


@st.cache_data(ttl=3600)
def _resolve_leagues(username_or_id: str, season: str):
    user = sleeper.get_user(username_or_id)
    if not user:
        return None, []
    leagues = sleeper.get_user_leagues(user["user_id"], season)
    return user, leagues


@st.cache_data(ttl=1800)
def _load_league(league_id: str):
    lg = sleeper.get_league(league_id)
    rosters = sleeper.get_rosters(league_id)
    names = sleeper.owner_display_map(league_id)
    picks = sleeper.future_pick_inventory(league_id, rosters)
    return lg, rosters, names, picks


@st.cache_data(ttl=1800)
def _load_values(is_dynasty: bool, num_qbs: int, ppr: float, season: str):
    vals = fcvalues.values_by_sleeper_id(is_dynasty, num_qbs, ppr)
    sleeper.attach_depth_chart(vals)                       # depth-chart order + who's ahead
    scoring = "ppr" if ppr >= 1 else ("half_ppr" if ppr >= 0.5 else "std")
    sleeper.attach_projections(vals, season, scoring)      # Sleeper season projected points
    return vals


# ---- Sidebar: inputs ------------------------------------------------------
with st.sidebar:
    st.header("Your league")
    handle = st.text_input("Sleeper username or league_id", value="")
    season = st.selectbox("Season", [str(_dt.date.today().year), str(_dt.date.today().year - 1)])
    owner_mode = st.toggle(
        "🔒 Private (owner) mode", value=True,
        help="Locks the app to YOUR team so a shared copy doesn't hand leaguemates "
             "your playbook. (Sleeper data is public, so anyone can still analyze any "
             "team in their own copy — this just focuses this instance on you.)",
    )
    pick_weight = st.slider(
        "Draft-pick weight", 0.0, 1.0, 0.8, 0.05,
        help="How much future rookie picks count toward a team's capital & bucket. "
             "Lower = picks matter less than rostered players.",
    )
    compact = st.toggle(
        "📱 Compact (phone) view", value=True,
        help="Trims tables to the key columns so they fit a phone screen. "
             "Turn off on a desktop to see every column.",
    )
    go = st.button("Load", type="primary")

if not handle:
    st.markdown(
        '<div class="welcome">'
        '<div class="wtitle">What is this?</div>'
        '<p class="wlead">Point it at your <b>Sleeper</b> dynasty league and it reads every roster, '
        'then tells you where your team stands and how to get better through the right trades. '
        'It uses public Sleeper data + FantasyCalc dynasty values — nothing to install.</p>'
        '<div class="wtitle">What you get</div>'
        '<div class="dz-cards">'
        '<div class="feat"><div class="fi">🧭</div><div><b>Your team\'s window</b>'
        '<div class="small">Auto-bucketed <b>Rebuild / Win Soon / Win Now</b> from roster value, '
        'youth, and future draft picks.</div></div></div>'
        '<div class="feat"><div class="fi">💪</div><div><b>Strengths &amp; weaknesses</b>'
        '<div class="small">Every position graded A–F vs your league, weighted by real playing time.</div></div></div>'
        '<div class="feat"><div class="fi">🔮</div><div><b>Realistic player value</b>'
        '<div class="small">Blends this year\'s projection, the last two seasons, depth-chart role, '
        'and a <b>3-year aging outlook</b> — not just a name.</div></div></div>'
        '<div class="feat"><div class="fi">🔁</div><div><b>Smart trade ideas</b>'
        '<div class="small">Value-fair offers (max 5 pieces a side) that must actually <b>upgrade your '
        'starting lineup</b> for your strategy.</div></div></div>'
        '<div class="feat"><div class="fi">🔒</div><div><b>Private owner mode</b>'
        '<div class="small">Locks the view to your team so a shared screen doesn\'t hand leaguemates '
        'your playbook.</div></div></div>'
        '</div>'
        '<div class="wtitle">Get started</div>'
        '<ol class="wsteps">'
        '<li><b>Open the sidebar</b> — on a phone, tap the <b>»</b> arrow at the top-left.</li>'
        '<li>Type your <b>Sleeper username</b> (or paste a <b>league_id</b>).</li>'
        '<li>Pick your league &amp; strategy, then hit <b>Load</b>.</li>'
        '</ol>'
        '<p class="small" style="margin-top:10px">Tip: on iPhone/Android use your browser\'s '
        '<b>“Add to Home Screen”</b> for a full-screen app icon. A passion project — not fantasy advice. 😄</p>'
        '</div>',
        unsafe_allow_html=True,
    )
    st.stop()

# Resolve league (accept a raw league_id too)
league_id = None
my_user_id = None
if handle.isdigit() and len(handle) >= 12:
    league_id = handle
else:
    user, leagues = _resolve_leagues(handle, season)
    if not user:
        st.error(f"Couldn't find Sleeper user '{handle}'.")
        st.stop()
    my_user_id = user["user_id"]
    if not leagues:
        st.warning(f"No NFL leagues found for {user['display_name']} in {season}.")
        st.stop()
    label_to_id = {f"{lg['name']}  ({lg['total_rosters']} teams)": lg["league_id"] for lg in leagues}
    choice = st.sidebar.selectbox("League", list(label_to_id.keys()))
    league_id = label_to_id[choice]

lg, rosters, names, pick_inv = _load_league(league_id)
is_dynasty = lg["settings"].get("type") == 2
num_qbs = 2 if ("SUPER_FLEX" in lg["roster_positions"]) else 1
ppr = float((lg.get("scoring_settings") or {}).get("rec", 1) or 0)
slots = _starting_slots(lg["roster_positions"])
current_season = int(lg.get("season") or _dt.date.today().year)
# Player projections are forward-looking: always use the upcoming season being
# played (the current calendar year), even when analyzing a league object whose
# season field still says last year. This keeps the dynasty outlook current.
proj_season = max(current_season, _dt.date.today().year)

st.markdown(f"### {lg['name']}")
cards([
    ("Teams", str(lg["total_rosters"])),
    ("Format", "Dynasty" if is_dynasty else ("Keeper" if lg["settings"].get("type") == 1 else "Redraft")),
    ("QB", "Superflex" if num_qbs == 2 else "1-QB"),
    ("PPR", f"{ppr:g}"),
])

if not is_dynasty:
    st.warning("This isn't a dynasty league — values still load, but the timeline/bucket logic is tuned for dynasty.")

values = _load_values(is_dynasty, num_qbs, ppr, str(proj_season))

# ---- Build + classify all teams ------------------------------------------
teams = [build_team(r, names.get(r["roster_id"], f"Roster {r['roster_id']}"), values, slots)
         for r in rosters]
attach_pick_values(teams, pick_inv, current_season, weight=pick_weight)
classify_league(teams)
analyze_positions(teams)
teams_by_id = {t.roster_id: t for t in teams}

# Who is "me"? Owner mode locks to the signed-in user's roster.
my_roster_id = None
if my_user_id:
    for r in rosters:
        if r.get("owner_id") == my_user_id:
            my_roster_id = r["roster_id"]
            break

# ---- Pick your team (locked in owner mode) -------------------------------
if owner_mode and my_roster_id is not None:
    me = teams_by_id[my_roster_id]
    st.markdown(f"### Your team &nbsp; {bucket_badge(me.bucket)} &nbsp;<span class='small'>🔒 owner mode — locked to you</span>",
                unsafe_allow_html=True)
else:
    if owner_mode and my_user_id is None:
        st.caption("🔒 Owner mode needs a **username** (not a raw league_id) to know which team is yours — showing the picker.")
    st.markdown("### Your team")
    team_names = [t.name for t in sorted(teams, key=lambda x: x.name.lower())]
    _default = my_roster_id and teams_by_id[my_roster_id].name
    idx = team_names.index(_default) if _default in team_names else 0
    my_name = st.selectbox("Which team is yours?", team_names, index=idx)
    me = next(t for t in teams if t.name == my_name)

# League strategy map (hidden-by-default in owner mode to avoid tipping your hand)
show_map = st.checkbox("Show league strategy map", value=not owner_mode,
                       help="In owner mode this is off by default so a shared screen doesn't reveal the whole league read.")
if show_map:
    map_rows = []
    for t in sorted(teams, key=lambda x: x.capital, reverse=True):
        row = {
            "Team": ("👉 " + t.name) if t.roster_id == me.roster_id else t.name,
            "Bucket": t.bucket, "Capital": t.capital,
        }
        if not compact:
            row.update({
                "Roster": t.total_value, "Playable": t.effective_value,
                "Picks": t.picks_value, "1sts": len(t.first_round_picks),
                "Win-now": t.redraft_value, "Age": t.vw_age,
            })
        else:
            row.update({"Playable": t.effective_value, "1sts": len(t.first_round_picks)})
        map_rows.append(row)
    mdf = pd.DataFrame(map_rows)

    def _hl_bucket(col):
        cmap = {"Win Now": "background-color:rgba(255,107,94,.18)",
                "Win Soon": "background-color:rgba(245,196,81,.18)",
                "Rebuild": "background-color:rgba(91,157,255,.18)"}
        return [cmap.get(v, "") for v in col]

    st.dataframe(mdf.style.apply(_hl_bucket, subset=["Bucket"]),
                 width="stretch", hide_index=True)

default_idx = ["Rebuild", "Win Soon", "Win Now"].index(me.bucket)
my_strategy = st.radio(
    f"Your strategy (auto-detected: **{me.bucket}**)",
    ["Rebuild", "Win Soon", "Win Now"], index=default_idx, horizontal=True,
)

cards([
    ("Total capital", f"{me.capital:,}"),
    ("Roster value", f"{me.total_value:,}"),
    ("Playable value", f"{me.effective_value:,}"),
    ("Starters (playable)", f"{me.starters_value:,}"),
    ("3-yr outlook", f"{me.outlook_value:,}"),
    ("Avg age (wtd)", f"{me.vw_age}"),
    ("League rank", f"{sorted(teams, key=lambda x:-x.capital).index(me)+1} / {len(teams)}"),
])
st.caption("**Playable value** = roster value discounted by expected production. "
           "Production blends this season's projection with the last two years of "
           "actual per-game output (so injury-shortened seasons aren't over-punished), "
           "with depth-chart role as fallback. **3-yr outlook** projects the next three "
           "seasons through position aging curves and discounts future years.")

def _role_label(p) -> str:
    o = getattr(p, "depth_chart_order", None)
    if o is None:
        return "—"
    if o <= 1:
        return "Starter"
    base = {2: "Backup", 3: "3rd string"}.get(o, f"{o}th string")
    return base + (" ⚠️" if getattr(p, "startability", 1.0) < 0.35 else "")

def _ppg_trail(p) -> str:
    """Show the samples behind the talent estimate: proj · last-yr · 2-yr-ago."""
    def f(x):
        return f"{x:.1f}" if x is not None else "–"
    return f"{f(p.proj_ppg)} · {f(p.y1_ppg)} · {f(p.y2_ppg)}"

with st.expander("Your roster (starters ⭐, sorted by playable value)"):
    def _row(p):
        base = {
            "Player": p.name, "Pos": p.position, "Age": p.age, "Value": p.value,
            "Plays": f"{p.startability:.0%}", "3yr": p.outlook,
            "Starter": "⭐" if p.is_starter else "",
        }
        if compact:
            return base
        return {
            "Player": p.name, "Pos": p.position, "Age": p.age, "Value": p.value,
            "Role": _role_label(p),
            "Talent ppg": round(p.talent_ppg, 1) if p.talent_ppg is not None else None,
            "ppg (proj·y1·y2)": _ppg_trail(p),
            "Plays": f"{p.startability:.0%}",
            "Playable": p.eff_value, "3yr": p.outlook,
            "Win-now": p.redraft_value, "30d": p.trend_30d,
            "Starter": "⭐" if p.is_starter else "",
        }
    rdf = pd.DataFrame([_row(p) for p in sorted(me.players, key=lambda x: x.eff_value, reverse=True)])
    st.dataframe(rdf, width="stretch", hide_index=True)
    if compact:
        st.caption("**Plays** = expected share of a starter's output · **3yr** = discounted "
                   "3-season outlook. Turn off *Compact view* for talent-ppg detail.")
    else:
        st.caption("**Talent ppg** = weighted blend (proj 0.45 / last yr 0.35 / 2 yrs ago 0.20). "
                   "**ppg (proj·y1·y2)** shows the raw samples. **3yr** = discounted 3-season outlook.")

with st.expander(f"Your future draft picks ({len(me.picks)}) — {me.picks_value:,} weighted capital"):
    if me.picks:
        kdf = pd.DataFrame([{
            "Season": pk.season, "Round": pk.round, "Slot": pk.label,
            "Est. value": pk.value,
            "Own pick": "✓" if pk.orig == me.roster_id else f"via Roster {pk.orig}",
        } for pk in me.picks])
        st.dataframe(kdf, width="stretch", hide_index=True)
    else:
        st.write("No future picks tracked for this team.")

# ---- Positional strengths / weaknesses -----------------------------------
st.markdown("### Positional strengths & weaknesses")
strong, weak = strongest_weakest(me)
chips = "  ".join(f"{grade_chip(s['grade'])}<b>{pos}</b> <span class='small'>{s['ratio']:.2f}×"
                  + (f" · age {s['avg_age']}" if s["avg_age"] else "") + "</span>"
                  for pos, s in strong)
st.markdown(f"<div style='margin:2px 0 8px'>{chips}</div>", unsafe_allow_html=True)
st.caption("Grade = your position value vs league average (A ≥1.4×, F <0.55×). Age is value-weighted.")

best_pos, best = strong[0]
worst_pos, worst = weak[0]
cx, cy = st.columns(2)
cx.markdown(f"{grade_chip(best['grade'])} **Strongest: {best_pos}** "
            f"<span class='small'>({best['ratio']:.2f}× league"
            + (f", age {best['avg_age']}" if best["avg_age"] else "") + ")</span>", unsafe_allow_html=True)
cy.markdown(f"{grade_chip(worst['grade'])} **Weakest: {worst_pos}** "
            f"<span class='small'>({worst['ratio']:.2f}× league"
            + (f", age {worst['avg_age']}" if worst["avg_age"] else "") + ")</span>", unsafe_allow_html=True)
notes = []
if best["avg_age"] and best["avg_age"] >= 28:
    notes.append(f"Your **{best_pos}** strength is aging (avg {best['avg_age']}) — consider selling high before decline.")
for pos, s in weak[:2]:
    if s["grade"] in ("D", "F"):
        age_txt = f", and what you have is old (avg {s['avg_age']})" if s["avg_age"] and s["avg_age"] >= 28 else ""
        notes.append(f"**{pos}** is a hole ({s['grade']}{age_txt}) — target this when trading.")
for m in notes:
    st.write("• " + m)

# ---- Longevity read -------------------------------------------------------
st.markdown("### Longevity read")
cliffs = [p for p in me.players if p.age and p.age >= 28 and p.value >= 1500]
risers = [p for p in me.players if p.age and p.age <= 23 and p.value >= 3000]
msgs = []
if my_strategy == "Win Now":
    msgs.append("You're pushing — consolidate depth into difference-makers and don't fear aging vets.")
elif my_strategy == "Rebuild":
    msgs.append("You're building — sell aging vets at peak value for youth + picks, accumulate ascending talent.")
else:
    msgs.append("Your window is opening — keep your young core, add ascending pieces, avoid old depreciating assets.")
if cliffs:
    msgs.append("**Age-cliff / sell-high candidates:** " + ", ".join(f"{p.name} ({int(p.age)})" for p in sorted(cliffs, key=lambda x:-x.value)[:6]))
if risers:
    msgs.append("**Young cornerstones to build around:** " + ", ".join(f"{p.name} ({int(p.age)})" for p in sorted(risers, key=lambda x:-x.value)[:6]))
for m in msgs:
    st.write("• " + m)

# ---- Trade controls -------------------------------------------------------
st.markdown("### Trade lab")
partners = suggest_partners(me, [t for t in teams if t.roster_id != me.roster_id], my_strategy)

tcol1, tcol2 = st.columns(2)
with tcol1:
    tol = st.slider("Value tolerance", 0.03, 0.20, 0.08, 0.01,
                    help="Max % difference between the two sides for a swap to be suggested.")
    include_picks = st.checkbox("Include draft picks as trade chips", value=True,
                                help="Let suggested trades send/receive future rookie picks, not just players.")
with tcol2:
    target_weak = st.checkbox("Target my weakest positions", value=False,
                              help="Bias the players you try to acquire toward your thinnest spots (weighted by your strategy).")
    weak_positions = [pos for pos, s in weak if s["grade"] in ("C", "D", "F")][:2]
    if target_weak and weak_positions:
        st.caption("Targeting: **" + ", ".join(weak_positions) + "**")
    elif target_weak:
        st.caption("No clear weak spots — you're balanced.")

_my_sorted = sorted(me.players, key=lambda x: x.value, reverse=True)
protect_labels = st.multiselect(
    "🔒 Protect (never trade away)", options=[f"{p.name} ({p.value:,})" for p in _my_sorted],
    default=[f"{p.name} ({p.value:,})" for p in _my_sorted[:3]],
    help="These players are locked and won't be offered in any suggested trade.",
)
_label_to_id = {f"{p.name} ({p.value:,})": p.player_id for p in _my_sorted}
protected_ids = {_label_to_id[l] for l in protect_labels if l in _label_to_id}
target_set = set(weak_positions) if (target_weak and weak_positions) else None

# ---- Best move across the whole league -----------------------------------
st.markdown("### ⭐ Your best moves right now")
st.caption("Ranked across every team by fit, fairness, and how well it fills your needs. Up to 5 assets per side.")
best = best_offer(me, teams, my_strategy, tolerance=tol, include_picks=include_picks,
                  target_positions=target_set, protected_ids=protected_ids, top_n=3,
                  slots=slots)
if best:
    for idea in best:
        trade_card(idea, best=True, partner_name=f"{idea['partner'].name} · {idea['partner'].bucket}")
else:
    st.info("No standout league-wide move at this tolerance — widen the slider or toggle picks on.")

# ---- Per-partner ideas ----------------------------------------------------
st.markdown("### Trade ideas by partner")
top_partners = [p for p in partners if p["complement"] >= 0.6][:4] or partners[:3]
any_ideas = False
for p in top_partners:
    ideas = suggest_trades(me, p["team"], my_strategy, tolerance=tol,
                           include_picks=include_picks, target_positions=target_set,
                           protected_ids=protected_ids, slots=slots)
    if not ideas:
        continue
    any_ideas = True
    st.markdown(f"**vs {p['team'].name}** &nbsp; {bucket_badge(p['team'].bucket)} "
                f"&nbsp;<span class='small'>fit {p['complement']*100:.0f}%</span>",
                unsafe_allow_html=True)
    for idea in ideas:
        trade_card(idea)
if not any_ideas:
    st.info("No clean value-fair swaps found at this tolerance — try widening the tolerance slider.")
