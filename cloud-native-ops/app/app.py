"""
🏏 "IPL Match Day": the small service used in every lab in this track.

A live T20 innings runs all the time: RCB bat at home in Bengaluru (Kohli and the middle order), CSK bowl, Dhoni keeps.
Fans watch the score and PREDICT THE NEXT BALL. Last over, everyone refreshes, traffic spikes: exactly the kind of
moment a platform must survive.

Standard library only (no pip install), so it builds in seconds and runs anywhere.
It is deliberately a *good citizen* of a production platform:

  * GET  /                 a tiny live page: scoreboard + "predict the next ball" buttons
  * GET  /api/score        the live scoreboard (the SAME on every Pod: it is computed from the clock, no shared state)
  * GET|POST /predict?outcome=six&fan=Asha   predict the next ball (counts toward the business metrics)
  * GET  /api/info         version, hostname, uptime, current chaos settings
  * GET  /healthz          liveness: the process is alive
  * GET  /readyz           readiness: ready for traffic
  * GET  /metrics          Prometheus metrics (requests, latency histogram, predictions, in-flight)
  * POST /chaos?error_rate=0.3&latency_ms=400   inject failures on purpose (incident practice!)
  * POST /chaos/reset      back to healthy

Why the score is the same on every Pod
  The match is a pure function of the wall clock: ball number n = floor(time / BALL_SECONDS), and the result of ball
  k of innings i of match m is always random.Random("m:i:k"). Three Pods, three different machines, one scoreboard.
  (State that must be SHARED, like a fan's total points, would need a database: here the browser keeps it.)

Observability built in
  METRICS  Prometheus text format on /metrics (hand-written, no client library needed)
  LOGS     one JSON object per line on stdout (easy for Loki / any log shipper)
  TRACES   if OTEL_EXPORTER_OTLP_ENDPOINT is set, each request sends one span (OTLP/HTTP JSON)

Configuration (environment variables)
  PORT           default 8080
  APP_VERSION    default 1.0.0
  BALL_SECONDS   seconds per ball, default 3 (a 20-over innings lasts 6 minutes, then the next match starts)
  OTEL_EXPORTER_OTLP_ENDPOINT   e.g. http://jaeger:4318   (empty = tracing off)
  SERVICE_NAME   default match-day
  CHAOS_ERROR_RATE / CHAOS_LATENCY_MS   start already "broken" (simulates a bad release)
"""

import json
import os
import random
import secrets
import signal
import socket
import threading
import time
import urllib.request
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

PORT = int(os.environ.get("PORT", "8080"))
APP_VERSION = os.environ.get("APP_VERSION", "1.0.0")
SERVICE_NAME = os.environ.get("SERVICE_NAME", "match-day")
OTLP = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "").rstrip("/")
BALL_SECONDS = float(os.environ.get("BALL_SECONDS", "3"))
HOSTNAME = socket.gethostname()
STARTED_AT = time.time()

# What a fan may predict for the NEXT ball, and the points a correct prediction earns (rarer = more points).
PREDICTIONS = {"dot": 5, "single": 5, "four": 10, "six": 15, "wicket": 20}
BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)

# ----------------------------------------------------------------- the match (a pure function of the clock)
# Played at home: RCB bat at the M. Chinnaswamy Stadium, Bengaluru, and CSK bowl. Fan-made and illustrative: real club and
# player names make it fun, but the squads are not official and every ball is simulated.
VENUE = "M. Chinnaswamy Stadium, Bengaluru"
TEAMS = (
    {"code": "RCB", "name": "Royal Challengers Bengaluru", "color": "#d1202f", "accent": "#f2c230",
     "batters": ["Virat Kohli", "Faf du Plessis", "Rajat Patidar", "Glenn Maxwell", "Cameron Green", "Dinesh Karthik",
                 "Mahipal Lomror", "Anuj Rawat", "Karn Sharma", "Mohammed Siraj", "Yash Dayal"]},
    {"code": "CSK", "name": "Chennai Super Kings", "color": "#f5c400", "accent": "#0a5ba8",
     "bowlers": ["Deepak Chahar", "Tushar Deshpande", "Matheesha Pathirana", "Ravindra Jadeja", "Daryl Mitchell"],
     "keeper": "MS Dhoni",
     "fielders": ["Ravindra Jadeja", "Ruturaj Gaikwad", "Shivam Dube", "Rachin Ravindra", "Ajinkya Rahane"]},
)
STAR = "Virat Kohli"             # the home crowd's favourite: he is only ever dismissed after a big score
SPINNER = "Ravindra Jadeja"
OVERS = 20
BALLS = OVERS * 6                                   # 120 balls in an innings
DHONI_WINDOW = set(range(20, 24)) | set(range(50, 54))   # 4th over (or the 9th, as a second chance): Jadeja bowls, Dhoni whips off the bails
RUNS = {"dot": 0, "single": 1, "two": 2, "four": 4, "six": 6}   # "wicket" scores nothing and falls a wicket
ODDS = (("dot", 31), ("single", 30), ("two", 8), ("four", 16), ("six", 10), ("wicket", 5))   # out of 100
COMMENTARY = {
    "dot": ["{b} lands it on a length, {s} defends. No run.", "Dot ball! {s} cannot get {b} away.", "{b} nails the yorker, {s} digs it out."],
    "single": ["{s} nudges it into the gap for a single.", "Quick single! {s} off {b}.", "{s} works it to deep square, one run."],
    "two": ["{s} places it in the gap and they come back for two.", "Good running! Two runs for {s}."],
    "four": ["FOUR! {s} drills {b} through the covers!", "FOUR! Cracking shot from {s}!", "FOUR! {s} pulls it to the fence, what timing!"],
    "six": ["SIX! {s} launches {b} into the stands!", "MAXIMUM! {s} sends it out of the ground!", "SIX! Helicopter shot from {s}, the crowd is on its feet!"],
    "not_out": ["Huge appeal against {s}... the umpire says NOT OUT! The Chinnaswamy breathes again!",
                "{b} thinks he has {s}! Review taken... missing the stumps, NOT OUT!"],
    "stumped": ["STUMPED! {s} dances down the track to {b} and MS Dhoni, lightning quick, whips off the bails! \U0001F9E4",
                "STUMPED! {s} misses, and MS Dhoni, faster than a blink, has the bails off!"],
    "caught": ["OUT! {s} skies it off {b}, {f} takes a sharp catch!", "OUT! {s} finds the fielder, {f} holds on!"],
    "caught_behind": ["CAUGHT BEHIND! {s} edges {b} and MS Dhoni takes it safely!"],
    "bowled": ["BOWLED! {b} rattles the stumps, {s} has to go.", "BOWLED! {s} is beaten, the stumps are shattered by {b}!"],
    "lbw": ["LBW! {b} traps {s} in front, the finger goes up."],
}
MILESTONE = {50: "\U0001F389 FIFTY for {s}! Chinnaswamy is on its feet!", 100: "\U0001F4AF HUNDRED for {s}! What an innings, Bengaluru is dancing!"}


def ball_outcome(match, innings, index):
    """What the dice say for ball `index` of `innings` in `match`. Always the same answer, on every Pod, forever."""
    roll = random.Random(f"{match}:{innings}:{index}").randrange(100)
    total = 0
    for outcome, weight in ODDS:
        total += weight
        if roll < total:
            return outcome
    return "dot"


def replay(match, last_index):
    """Replay RCB's innings ball by ball up to `last_index`. Everything on the page (score, batters, bowler, commentary,
    highlights) comes from this one function, so it can never disagree with itself, or with another Pod."""
    batters, bowlers = TEAMS[0]["batters"], TEAMS[1]["bowlers"]
    stats = [[0, 0] for _ in batters]                # runs, balls per batter
    strike, other, nxt = 0, 1, 2
    runs = wickets = faced = 0
    dhoni_done = False
    events = []
    for index in range(last_index + 1):
        if wickets >= 10 or faced >= BALLS:
            break                                    # all out, or the overs are used up: no more balls
        outcome = ball_outcome(match, 1, index)
        rnd = random.Random(f"c:{match}:{index}")
        bowler = bowlers[(faced // 6) % len(bowlers)]
        name = batters[strike]
        kind = fielder = None
        if not dhoni_done and index in DHONI_WINDOW and strike != 0 and bowler == SPINNER:
            outcome, kind, fielder, dhoni_done = "wicket", "stumped", TEAMS[1]["keeper"], True      # the moment everyone waits for
        elif outcome == "wicket" and strike == 0 and stats[0][0] < 40:
            outcome, kind = "dot", "not_out"          # the star survives a big appeal (review says not out)
        elif outcome == "wicket":
            spin = bowler == SPINNER
            kind = rnd.choices(["stumped", "caught", "bowled", "lbw"] if spin else ["caught_behind", "caught", "bowled", "lbw"],
                               [30, 45, 15, 10] if spin else [20, 45, 25, 10])[0]
            fielder = TEAMS[1]["keeper"] if kind in ("stumped", "caught_behind") else \
                rnd.choice([f for f in TEAMS[1]["fielders"] if f != bowler])
        faced += 1
        stats[strike][1] += 1
        before = stats[strike][0]
        scored = 0
        if outcome == "wicket":
            wickets += 1
        else:
            scored = RUNS[outcome]
            stats[strike][0] += scored
            runs += scored
        text = rnd.choice(COMMENTARY[kind or outcome]).format(s=name, b=bowler, f=fielder)
        milestone = next((m for m in MILESTONE if before < m <= stats[strike][0]), None)
        if milestone:
            text += " " + MILESTONE[milestone].format(s=name)
        events.append({"i": index, "o": outcome, "kind": kind, "r": scored, "over": f"{(faced - 1) // 6}.{(faced - 1) % 6 + 1}",
                       "batter": name, "bowler": bowler, "fielder": fielder, "text": text, "milestone": milestone,
                       "angle": rnd.randrange(360), "runs": runs, "wickets": wickets})
        if outcome == "wicket":
            if nxt < len(batters):
                strike, nxt = nxt, nxt + 1
        elif scored % 2:
            strike, other = other, strike
        if faced % 6 == 0:
            strike, other = other, strike
    over_idx = faced // 6 if faced < BALLS else (faced - 1) // 6
    return {"runs": runs, "wickets": wickets, "faced": faced, "events": events, "stats": stats, "strike": strike,
            "other": other, "bowler": bowlers[over_idx % len(bowlers)]}


def play(match, innings, last_index, target=None):
    """Replay the innings up to ball `last_index`. Returns (runs, wickets, balls_faced, recent_outcomes)."""
    r = replay(match, last_index)
    return r["runs"], r["wickets"], r["faced"], [e["o"] for e in r["events"]][-6:]


def overs_text(faced):
    return f"{faced // 6}.{faced % 6}"


def scoreboard(now=None):
    """The live scoreboard at time `now` (seconds). The same on every Pod that asks at the same moment."""
    now = time.time() if now is None else now
    ball_number = int(now // BALL_SECONDS)            # a single clock-driven counter for the whole match
    match, index = divmod(ball_number, BALLS)         # one RCB innings per match, then the next match begins
    bat, bowl = TEAMS
    r = replay(match, index)
    ev = r["events"]
    runs, wickets, faced = r["runs"], r["wickets"], r["faced"]
    delivered = bool(ev) and ev[-1]["i"] == index
    over = wickets >= 10 or faced >= BALLS
    if over:
        status = f"RCB {'all out for' if wickets >= 10 else 'finish on'} {runs}/{wickets}. Next match starts soon."
    else:
        status = f"RCB {runs}/{wickets}, projected {round(runs * 6 / faced * OVERS) if faced else 0}"
    base = match * BALLS
    over_runs = [0] * ((faced - 1) // 6 + 1 if faced else 0)
    for e in ev:
        over_runs[int(e["over"].split(".")[0])] += e["r"]
    st, ot = r["strike"], r["other"]
    stats = r["stats"]
    highlights = [{"n": base + e["i"], "over": e["over"], "o": e["o"], "kind": e["kind"], "milestone": e["milestone"], "text": e["text"]}
                  for e in ev if e["o"] in ("six", "four", "wicket") or e["milestone"]][-10:]
    fall = [{"n": base + e["i"], "over": e["over"], "kind": e["kind"], "batter": e["batter"], "bowler": e["bowler"],
             "fielder": e["fielder"], "text": e["text"], "score": f'{e["runs"]}/{e["wickets"]}'} for e in ev if e["o"] == "wicket"]
    return {
        "match": match + 1, "innings": 1, "venue": VENUE, "overs": OVERS,
        "batting": bat["code"], "bowling": bowl["code"], "batting_name": bat["name"], "bowling_name": bowl["name"],
        "batting_color": bat["color"], "bowling_color": bowl["color"], "keeper": bowl["keeper"],
        "runs": runs, "wickets": wickets, "over": overs_text(faced), "target": None,
        "run_rate": round(runs * 6 / faced, 2) if faced else 0.0,
        "projected": round(runs * 6 / faced * OVERS) if faced else 0,
        "striker": {"name": bat["batters"][st], "runs": stats[st][0], "balls": stats[st][1]},
        "non_striker": {"name": bat["batters"][ot], "runs": stats[ot][0], "balls": stats[ot][1]},
        "bowler": r["bowler"], "over_runs": over_runs, "highlights": highlights, "fall_of_wickets": fall,
        "balls": [dict(e, n=base + e["i"]) for e in ev[-6:]],
        "last_balls": [e["o"] for e in ev][-6:], "last_ball": ev[-1]["o"] if delivered else None, "innings_over": over,
        "ball_number": ball_number, "next_ball_in_ms": int((BALL_SECONDS - now % BALL_SECONDS) * 1000),
        "next_match_in_ms": int(((match + 1) * BALLS * BALL_SECONDS - now) * 1000),
        "status": status,
    }


# ----------------------------------------------------------------- state
LOCK = threading.Lock()
REQUESTS = {}        # (method, path, status) -> count
LATENCY = {}         # path -> {"buckets": [..], "sum": float, "count": int}
PREDICTED = {}       # outcome -> count
IN_FLIGHT = 0
CHAOS = {"error_rate": float(os.environ.get("CHAOS_ERROR_RATE", "0")), "latency_ms": int(os.environ.get("CHAOS_LATENCY_MS", "0"))}


def log(level, msg, **fields):
    """One JSON object per line: the format log shippers love."""
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + "Z", "level": level,
           "service": SERVICE_NAME, "version": APP_VERSION, "msg": msg}
    rec.update(fields)
    print(json.dumps(rec), flush=True)


def route_label(path):
    """Keep metric label values few: only known routes, never raw user input."""
    known = ("/", "/predict", "/api/score", "/api/info", "/healthz", "/readyz", "/metrics", "/chaos", "/chaos/reset")
    return path if path in known else "other"


def record(method, path, status, seconds):
    with LOCK:
        REQUESTS[(method, path, status)] = REQUESTS.get((method, path, status), 0) + 1
        h = LATENCY.setdefault(path, {"buckets": [0] * len(BUCKETS), "sum": 0.0, "count": 0})
        for i, upper in enumerate(BUCKETS):
            if seconds <= upper:
                h["buckets"][i] += 1
        h["sum"] += seconds
        h["count"] += 1


def render_metrics():
    out = []
    add = out.append
    add("# HELP app_info Static information about this build (value is always 1).")
    add("# TYPE app_info gauge")
    add(f'app_info{{version="{APP_VERSION}",service="{SERVICE_NAME}"}} 1')
    add("# HELP app_start_time_seconds Unix time the process started.")
    add("# TYPE app_start_time_seconds gauge")
    add(f"app_start_time_seconds {STARTED_AT:.0f}")
    with LOCK:
        add("# HELP http_requests_total Requests handled, by method, route and status code.")
        add("# TYPE http_requests_total counter")
        for (m, p, s), n in sorted(REQUESTS.items()):
            add(f'http_requests_total{{method="{m}",path="{p}",status="{s}"}} {n}')
        add("# HELP http_request_duration_seconds Request latency in seconds.")
        add("# TYPE http_request_duration_seconds histogram")
        for p, h in sorted(LATENCY.items()):
            for upper, n in zip(BUCKETS, h["buckets"]):
                add(f'http_request_duration_seconds_bucket{{path="{p}",le="{upper}"}} {n}')
            add(f'http_request_duration_seconds_bucket{{path="{p}",le="+Inf"}} {h["count"]}')
            add(f'http_request_duration_seconds_sum{{path="{p}"}} {h["sum"]:.6f}')
            add(f'http_request_duration_seconds_count{{path="{p}"}} {h["count"]}')
        add("# HELP predictions_total Predictions made, by outcome (a business metric).")
        add("# TYPE predictions_total counter")
        for outcome, n in sorted(PREDICTED.items()):
            add(f'predictions_total{{outcome="{outcome}"}} {n}')
        add("# HELP http_requests_in_flight Requests being handled right now.")
        add("# TYPE http_requests_in_flight gauge")
        add(f"http_requests_in_flight {IN_FLIGHT}")
        add("# HELP chaos_error_rate Injected failure rate (0 to 1).")
        add("# TYPE chaos_error_rate gauge")
        add(f"chaos_error_rate {CHAOS['error_rate']}")
        add("# HELP chaos_latency_ms Injected extra latency in milliseconds.")
        add("# TYPE chaos_latency_ms gauge")
        add(f"chaos_latency_ms {CHAOS['latency_ms']}")
    return "\n".join(out) + "\n"


def send_span(name, trace_id, span_id, start, end, status, attrs):
    """Fire-and-forget OTLP/HTTP JSON span. Tracing must never break the app."""
    if not OTLP:
        return

    def attr(k, v):
        return {"key": k, "value": {"stringValue": str(v)}}
    body = {"resourceSpans": [{
        "resource": {"attributes": [attr("service.name", SERVICE_NAME), attr("service.version", APP_VERSION),
                                    attr("host.name", HOSTNAME)]},
        "scopeSpans": [{"scope": {"name": "match-day"}, "spans": [{
            "traceId": trace_id, "spanId": span_id, "name": name, "kind": 2,
            "startTimeUnixNano": str(int(start * 1e9)), "endTimeUnixNano": str(int(end * 1e9)),
            "attributes": [attr(k, v) for k, v in attrs.items()],
            "status": {"code": 2 if status >= 500 else 1}}]}]}]}

    def post():
        try:
            req = urllib.request.Request(OTLP + "/v1/traces", json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=2).read()
        except Exception:
            pass
    threading.Thread(target=post, daemon=True).start()


# The whole page lives in this one file on purpose: the image build ships app.py + Dockerfile and nothing else.
PAGE = r"""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>IPL Match Day · RCB vs CSK</title>
<style>
:root{--bg:#07090f;--card:#121726;--card2:#1a2136;--ink:#f5f6fb;--mute:#8f9ab8;--line:#262e4a;--red:#e8283a;--gold:#ffc83d;--green:#2ee59d;--blue:#4da3ff;--purple:#b57bff;--csk:#f5c400}
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;background:radial-gradient(1000px 520px at 50% -8%,#4a0f19 0%,var(--bg) 62%) fixed;color:var(--ink);font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;min-height:100vh}
main{max-width:1040px;margin:0 auto;padding:12px 14px 48px;display:grid;gap:14px;grid-template-columns:1fr}
@media(min-width:900px){main{grid-template-columns:1.15fr .85fr}.wide{grid-column:1/3}}
.card{background:linear-gradient(180deg,var(--card),#0f1422);border:1px solid var(--line);border-radius:18px;padding:14px 16px;position:relative;overflow:hidden}
h2{font-size:.78rem;letter-spacing:.12em;text-transform:uppercase;color:var(--mute);margin:0 0 10px;font-weight:700}
.top{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.brand{font-weight:900;letter-spacing:.06em;color:#fff;font-size:1.15rem;text-shadow:0 2px 14px #e8283a88}.brand small{display:block;font-weight:600;color:var(--mute);font-size:.7rem;letter-spacing:.14em}
.pills{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.pill{display:inline-flex;gap:6px;align-items:center;background:var(--card2);border:1px solid var(--line);border-radius:999px;padding:4px 10px;font-size:.74rem;color:var(--mute)}
.live{color:#ff6475;font-weight:800}.live i,.cdot{width:8px;height:8px;border-radius:50%;background:#ff4d5e;display:inline-block;animation:pulse 1.3s infinite}
.cdot{background:var(--green);animation:none}.cdot.bad{background:var(--red);animation:pulse 1s infinite}
@keyframes pulse{0%{box-shadow:0 0 0 0 #ff4d5e88}100%{box-shadow:0 0 0 9px #ff4d5e00}}
.hero{background:linear-gradient(135deg,#7d0f1e 0%,#c01e2f 45%,#150a0d 100%);border-color:#ff6b7b55}
.hero .vs{display:flex;justify-content:space-between;font-size:.8rem;opacity:.9;gap:8px;flex-wrap:wrap}
.board{display:flex;align-items:center;gap:18px;margin-top:12px;flex-wrap:wrap}
.badge{width:74px;height:74px;border-radius:50%;display:grid;place-items:center;font-weight:900;font-size:1.25rem;background:radial-gradient(circle at 30% 25%,#ffdf7a,#e0a400);color:#3a0008;border:3px solid #fff5;flex:none;box-shadow:0 6px 24px #0008}
.score{font-size:clamp(2.6rem,9vw,4rem);font-weight:900;line-height:1;font-variant-numeric:tabular-nums}
.score small{font-size:1.2rem;font-weight:600;opacity:.8;margin-left:8px}
.stats{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
.stat{background:#0006;border-radius:10px;padding:5px 10px;font-size:.78rem}.stat b{font-size:.95rem}
.status{margin-top:10px;font-weight:700;color:#ffe29a}
.banner{position:absolute;inset:0;display:grid;place-items:center;pointer-events:none;font-weight:900;font-size:clamp(2.2rem,9vw,4.2rem);text-align:center;line-height:1.05;opacity:0;text-shadow:0 6px 30px #000;padding:10px}
.banner.show{animation:ban 2.2s ease}@keyframes ban{0%{opacity:0;transform:scale(.4)}12%{opacity:1;transform:scale(1.08)}20%{transform:scale(1)}80%{opacity:1}100%{opacity:0;transform:scale(1.06)}}
.banner small{display:block;font-size:.4em;font-weight:700;letter-spacing:.05em;margin-top:6px}
.players{display:grid;gap:8px}
.pl{display:flex;align-items:center;gap:10px;background:var(--card2);border-radius:14px;padding:8px 10px}
.av{width:42px;height:42px;border-radius:50%;display:grid;place-items:center;font-weight:800;background:linear-gradient(135deg,#d1202f,#7d0f1e);flex:none;border:2px solid #fff3}
.av.csk{background:linear-gradient(135deg,#f5c400,#c79400);color:#2a2100}
.pl .n{font-weight:700}.pl small{color:var(--mute);display:block;font-size:.72rem}
.pl .r{margin-left:auto;text-align:right;font-variant-numeric:tabular-nums}.pl .r b{font-size:1.15rem}
.tag{font-size:.65rem;background:var(--gold);color:#3a2a00;border-radius:6px;padding:1px 6px;margin-left:6px;font-weight:800;vertical-align:middle}
.onstrike{outline:2px solid var(--gold)}
.over{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.ball{width:36px;height:36px;border-radius:50%;display:grid;place-items:center;font-weight:800;background:#2b3558;transition:.3s}
.ball.four{background:var(--blue);color:#06142b}.ball.six{background:var(--purple);color:#1a0836}.ball.wicket{background:var(--red)}
.ball.new{animation:pop .5s}@keyframes pop{0%{transform:scale(.2)}70%{transform:scale(1.3)}100%{transform:scale(1)}}
.field{position:relative;width:100%;max-width:340px;aspect-ratio:1;margin:0 auto}
.field svg{width:100%;height:100%;display:block}
#flyball{position:absolute;left:50%;top:50%;width:14px;height:14px;margin:-7px;border-radius:50%;background:radial-gradient(circle at 35% 30%,#ff8a8a,#c20000);box-shadow:0 0 12px #ff4d5e;opacity:0}
.chart{display:flex;align-items:flex-end;gap:4px;height:96px}
.bar{flex:1;background:linear-gradient(180deg,#ff5a6b,#8f1424);border-radius:5px 5px 0 0;min-height:3px;position:relative;transition:height .5s}
.bar span{position:absolute;top:-16px;left:0;right:0;text-align:center;font-size:.62rem;color:var(--mute)}
.axis{display:flex;gap:4px;color:var(--mute);font-size:.6rem;margin-top:4px}.axis i{flex:1;text-align:center;font-style:normal}
.feed{list-style:none;margin:0;padding:0;max-height:420px;overflow:auto}
.feed li{display:flex;gap:10px;padding:9px 0;border-bottom:1px solid var(--line);font-size:.92rem}
.feed li.new{animation:slide .4s}
@keyframes slide{from{opacity:0;transform:translateY(-8px)}}
.feed .ov{color:var(--mute);min-width:34px;font-variant-numeric:tabular-nums}
.feed li.six{color:var(--purple);font-weight:700}.feed li.four{color:var(--blue);font-weight:700}.feed li.wicket{color:#ff6475;font-weight:700}
.hl{display:grid;gap:8px}.hl div{background:var(--card2);border-left:4px solid var(--blue);border-radius:10px;padding:8px 10px;font-size:.88rem}
.hl .wicket{border-color:var(--red)}.hl .six{border-color:var(--purple)}.hl .dhoni{border-color:var(--csk);background:linear-gradient(90deg,#3b3000,var(--card2))}
.pred{display:grid;grid-template-columns:repeat(auto-fit,minmax(96px,1fr));gap:8px}
.pred button{border-radius:14px;padding:12px 6px;background:var(--card2);color:var(--ink);font-size:.95rem;cursor:pointer;border:1px solid var(--line);transition:.15s;font-weight:600}
.pred button span{display:block;font-size:1.6rem}.pred button em{display:block;font-style:normal;color:var(--gold);font-weight:800;font-size:.8rem}
.pred button:hover:not(:disabled){transform:translateY(-3px);border-color:var(--gold)}
.pred button:disabled{opacity:.4;cursor:not-allowed}.pred button.picked{outline:3px solid var(--gold);opacity:1}
.ringwrap{display:flex;align-items:center;gap:14px;margin-top:12px}
.ring{width:64px;height:64px;flex:none}.ring circle{fill:none;stroke-width:7}.ring .bg{stroke:var(--card2)}.ring .fg{stroke:var(--gold);stroke-linecap:round;transform:rotate(-90deg);transform-origin:50% 50%}
.ring text{fill:var(--ink);font-weight:800;font-size:15px}
.msg{font-weight:700;min-height:2.6em}
.me{display:flex;justify-content:space-between;gap:10px;align-items:center;flex-wrap:wrap}
.pts{font-size:2.2rem;font-weight:900;color:var(--gold);font-variant-numeric:tabular-nums}.lvl{color:var(--mute);font-size:.85rem}
.lbar{height:6px;background:var(--card2);border-radius:99px;margin-top:8px;overflow:hidden}.lbar div{height:100%;background:var(--gold);width:0;transition:.6s}
input{background:var(--card2);border:1px solid var(--line);color:var(--ink);border-radius:10px;padding:8px 10px;width:160px}
.noise{height:10px;background:var(--card2);border-radius:99px;overflow:hidden}.noise div{height:100%;width:8%;background:linear-gradient(90deg,var(--green),var(--gold),var(--red));transition:width .4s}
footer{grid-column:1/-1;color:var(--mute);font-size:.74rem;text-align:center;line-height:1.7}
.shake{animation:shake .5s}@keyframes shake{20%{transform:translateX(-8px)}40%{transform:translateX(8px)}60%{transform:translateX(-5px)}80%{transform:translateX(5px)}}
canvas{position:fixed;inset:0;pointer-events:none;z-index:9}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
</style>
<body><canvas id=fx></canvas><main id=app>

<div class="wide top">
  <div class=brand>🏏 IPL MATCH DAY<small>NAMMA BENGALURU · EE SALA CUP NAMDE</small></div>
  <div class=pills>
    <span class="pill live"><i></i> LIVE</span>
    <span class=pill><span class=cdot id=conn></span><span id=connt>connected</span></span>
    <span class=pill title="Which Pod answered you">🖥️ <span id=pod>…</span></span>
  </div>
</div>

<section class="card hero wide" id=hero>
  <div class=vs><span id=vs>RCB vs CSK</span><span id=venue></span></div>
  <div class=board>
    <div class=badge>RCB</div>
    <div><div class=score id=score>0/0</div>
      <div class=stats><span class=stat>Overs <b id=ov>0.0</b></span><span class=stat>Run rate <b id=crr>0.00</b></span><span class=stat>Projected <b id=proj>0</b></span></div></div>
  </div>
  <div class=status id=status>loading…</div>
  <div class=banner id=banner></div>
</section>

<section class=card>
  <h2>On the field</h2>
  <div class=field><svg viewBox="0 0 300 300" aria-hidden=true>
    <defs><radialGradient id=g><stop offset=0 stop-color="#2f8f4a"/><stop offset=1 stop-color="#1d6b34"/></radialGradient></defs>
    <circle cx=150 cy=150 r=140 fill=url(#g) stroke="#fff6" stroke-width=3 stroke-dasharray="6 5"/>
    <circle cx=150 cy=150 r=70 fill=none stroke="#fff3" stroke-width=1.5 stroke-dasharray="3 4"/>
    <rect x=141 y=100 width=18 height=100 rx=3 fill="#cfae7a"/>
    <g stroke="#fff" stroke-width=2><path d="M146 100v-6M150 100v-6M154 100v-6M146 200v6M150 200v6M154 200v6"/></g>
    <text x=150 y=18 text-anchor=middle fill="#ffffffaa" font-size=10>Chinnaswamy</text></svg>
    <div id=flyball></div></div>
  <div style="margin-top:12px"><div class=lvl style="display:flex;justify-content:space-between"><span>🔊 Chinnaswamy noise</span><span id=db>60 dB</span></div><div class=noise><div id=noise></div></div></div>
</section>

<section class=card>
  <h2>At the crease</h2>
  <div class=players>
    <div class="pl onstrike"><div class=av id=sta>K</div><div><span class=n id=stn>—</span><span class=tag id=stt hidden>CROWD FAVOURITE</span><small>on strike 🏏</small></div><div class=r><b id=str>0</b> <small id=stb></small></div></div>
    <div class=pl><div class=av id=nsa>F</div><div><span class=n id=nsn>—</span><small>other end</small></div><div class=r><b id=nsr>0</b> <small id=nsb></small></div></div>
    <div class=pl><div class="av csk" id=bwa>B</div><div><span class=n id=bwn>—</span><small>bowling · CSK</small></div><div class=r><small>🧤 keeper</small><b id=kp style="font-size:.85rem">MS Dhoni</b></div></div>
  </div>
  <div style="margin-top:12px"><h2 style="margin-bottom:6px">This over · <span id=orr>0</span> runs</h2><div class=over id=balls></div></div>
</section>

<section class=card>
  <h2>Runs per over</h2>
  <div class=chart id=chart></div><div class=axis id=axis></div>
</section>

<section class=card>
  <h2>🧤 Fall of wickets</h2>
  <div class=hl id=fow><div>No wickets yet. Kohli is cruising.</div></div>
</section>

<section class="card wide">
  <h2>🔮 Predict the next ball</h2>
  <div class=pred id=pred>__BUTTONS__</div>
  <div class=ringwrap>
    <svg class=ring viewBox="0 0 64 64"><circle class=bg cx=32 cy=32 r=27 /><circle class=fg id=ring cx=32 cy=32 r=27 stroke-dasharray="169.6" stroke-dashoffset="0"/><text id=sec x=32 y=38 text-anchor=middle>3</text></svg>
    <div class=msg id=msg>Pick what happens next. Rarer = more points!</div>
  </div>
  <div class=me style="margin-top:12px">
    <div><div class=pts id=pts>0</div><div class=lvl id=lvl>Gully Cricketer</div></div>
    <div style="text-align:right"><div class=lvl>🔥 streak <b id=streak>0</b> · best <b id=best>0</b></div>
      <div style="margin-top:6px"><input id=fan maxlength=14 placeholder="your name (optional)"></div></div>
  </div>
  <div class=lbar><div id=lbar></div></div>
</section>

<section class=card>
  <h2>⭐ Highlights</h2>
  <div class=hl id=hl></div>
</section>

<section class=card>
  <h2>🎙️ Live commentary</h2>
  <ul class=feed id=feed aria-live=polite></ul>
</section>

<footer>version <span id=v>…</span><br>
Fan-made practice app for learning Kubernetes. Not affiliated with the IPL, RCB or CSK. Squads are illustrative and every ball is simulated.<br>
Refresh a few times: different Pods serve you, but the scoreboard is identical. That is the platform working. 🚀</footer>
</main>
<script>
const $=id=>document.getElementById(id), RM=matchMedia('(prefers-reduced-motion: reduce)').matches;
const CH={dot:'·',single:'1',two:'2',four:'4',six:'6',wicket:'W'};
const LEVELS=[[0,'Gully Cricketer'],[50,'Club Player'],[150,'Ranji Regular'],[300,'India Cap 🧢'],[600,'Orange Cap 🟠'],[1000,'Match Day GOAT 🐐']];
const ls=(k,d)=>{try{return localStorage.getItem(k)??d}catch(e){return d}}, ss=(k,v)=>{try{localStorage.setItem(k,v)}catch(e){}};
let pts=+ls('pts',0),streak=+ls('streak',0),best=+ls('best',0),pending=null,deadline=Date.now()+3000,seen=0,noise=8,shown=0,errs=0,lastMatch=0;
$('fan').value=ls('fan','');$('fan').onchange=()=>ss('fan',$('fan').value);
const ini=n=>n.split(' ').map(w=>w[0]).slice(0,2).join('');
function level(){let i=0;LEVELS.forEach((l,j)=>{if(pts>=l[0])i=j});const nx=LEVELS[i+1];$('lvl').textContent=LEVELS[i][1]+(nx?' · next at '+nx[0]:'');$('lbar').style.width=(nx?(pts-LEVELS[i][0])/(nx[0]-LEVELS[i][0])*100:100)+'%'}
function me(){$('pts').textContent=pts;$('streak').textContent=streak;$('best').textContent=best;level()}
function count(el,to){const from=+el.dataset.v||0;el.dataset.v=to;if(RM||from===to){el.textContent=to;return}const t0=performance.now();(function s(t){const k=Math.min(1,(t-t0)/500);el.textContent=Math.round(from+(to-from)*k);if(k<1)requestAnimationFrame(s)})(t0)}
function banner(html,color){const b=$('banner');b.innerHTML=html;b.style.color=color||'#fff';b.classList.remove('show');void b.offsetWidth;b.classList.add('show')}
function ballFly(e){
  if(RM)return;const f=$('flyball'),box=f.parentElement.getBoundingClientRect(),R=box.width/2;
  const a=e.angle*Math.PI/180, d={four:.97,six:1.2,two:.5,single:.3,dot:.08,wicket:.0}[e.o]||.1;
  f.style.opacity=1;
  const dx=Math.cos(a)*R*d, dy=Math.sin(a)*R*d, lift=e.o==='six'?-R*.55:e.o==='four'?-R*.1:0;
  f.animate([{transform:'translate(0,0) scale(1)',opacity:1},{transform:`translate(${dx/2}px,${dy/2+lift}px) scale(${e.o==='six'?2.2:1.3})`,opacity:1,offset:.5},{transform:`translate(${dx}px,${dy}px) scale(1)`,opacity:e.o==='wicket'?0:.9}],{duration:e.o==='dot'?350:1100,easing:'cubic-bezier(.2,.7,.3,1)'}).onfinish=()=>f.style.opacity=0;
}
function react(e){
  ballFly(e);
  const bump={six:55,four:35,wicket:60,two:8,single:5,dot:1}[e.o]||1;noise=Math.min(100,noise+bump);
  if(e.kind==='stumped'){banner('STUMPED! 🧤<small>MS Dhoni whips off the bails!</small>','#ffd84a');boom(110,['#f5c400','#fff','#0a5ba8']);}
  else if(e.o==='wicket'){banner('OUT!<small>'+e.batter+' b '+e.bowler+'</small>','#ff6475');$('app').classList.remove('shake');void $('app').offsetWidth;$('app').classList.add('shake')}
  else if(e.milestone){banner((e.milestone===100?'HUNDRED! 💯':'FIFTY! 🎉')+'<small>'+e.batter+'</small>','#ffd84a');boom(200)}
  else if(e.o==='six'){banner('SIX!<small>'+e.batter+'</small>','#c9a0ff');boom(120)}
  else if(e.o==='four'){banner('FOUR!<small>'+e.batter+'</small>','#7fc0ff');boom(45)}
  else if(e.kind==='not_out'){banner('NOT OUT!<small>'+e.batter+' survives the review</small>','#7dffc7')}
}
function draw(s){
  errs=0;$('conn').className='cdot';$('connt').textContent='live';
  if(s.match!==lastMatch){if(lastMatch){banner('NEW MATCH!<small>RCB are batting again</small>','#ffe29a')}lastMatch=s.match;seen=0;shown=0}
  $('vs').textContent=s.batting_name+' vs '+s.bowling_name+' · Match '+s.match;$('venue').textContent='📍 '+s.venue;
  $('score').innerHTML='<span id=r>0</span>/<span id=w>0</span><small>('+s.over+')</small>';$('r').dataset.v=shown;count($('r'),s.runs);$('w').textContent=s.wickets;shown=s.runs;
  $('ov').textContent=s.over;$('crr').textContent=s.run_rate.toFixed(2);$('proj').textContent=s.projected;
  $('status').textContent=s.innings_over?s.status+' (in '+Math.max(0,Math.ceil(s.next_match_in_ms/1000))+'s)':s.status;
  const st=s.striker,ns=s.non_striker;
  $('sta').textContent=ini(st.name);$('stn').textContent=st.name;$('stt').hidden=st.name!=='Virat Kohli';$('str').textContent=st.runs;$('stb').textContent='('+st.balls+') SR '+(st.balls?Math.round(st.runs*100/st.balls):0);
  $('nsa').textContent=ini(ns.name);$('nsn').textContent=ns.name;$('nsr').textContent=ns.runs;$('nsb').textContent='('+ns.balls+') SR '+(ns.balls?Math.round(ns.runs*100/ns.balls):0);
  $('bwa').textContent=ini(s.bowler);$('bwn').textContent=s.bowler;$('kp').textContent=s.keeper;
  const bs=s.balls,cur=s.over.split('.')[0];
  $('balls').innerHTML=bs.map(b=>'<div class="ball '+b.o+(b.n>seen&&seen?' new':'')+'" title="'+b.over+'">'+CH[b.o]+'</div>').join('');
  $('orr').textContent=s.over_runs.length?s.over_runs[s.over_runs.length-1]:0;
  const mx=Math.max(12,...s.over_runs);
  $('chart').innerHTML=s.over_runs.map((r,i)=>'<div class=bar style="height:'+Math.max(3,r/mx*100)+'%"><span>'+r+'</span></div>').join('');
  $('axis').innerHTML=s.over_runs.map((r,i)=>'<i>'+(i+1)+'</i>').join('');
  $('feed').innerHTML=bs.slice().reverse().map(b=>'<li class="'+(b.kind==='stumped'?'wicket':b.o)+(b.n>seen&&seen?' new':'')+'"><span class=ov>'+b.over+'</span><span>'+b.text+'</span></li>').join('');
  $('fow').innerHTML=s.fall_of_wickets.length?s.fall_of_wickets.map(f=>'<div class="'+(f.kind==='stumped'?'dhoni':'wicket')+'"><b>'+f.score+'</b> · '+f.over+' · '+f.batter+(f.kind==='stumped'?' <b>st 🧤 MS Dhoni</b> b '+f.bowler:f.kind==='caught'||f.kind==='caught_behind'?' c '+f.fielder+' b '+f.bowler:f.kind==='lbw'?' lbw b '+f.bowler:' b '+f.bowler)+'</div>').join(''):'<div>No wickets yet. Kohli is cruising.</div>';
  $('hl').innerHTML=s.highlights.slice().reverse().map(h=>'<div class="'+(h.kind==='stumped'?'dhoni':h.o)+'"><b>'+h.over+'</b> '+h.text+'</div>').join('')||'<div>The first big moment is coming…</div>';
  const nw=bs.length?bs[bs.length-1]:null;
  if(nw&&seen&&nw.n>seen)react(nw);
  if(nw)seen=Math.max(seen,nw.n);else if(!seen)seen=s.ball_number;
  if(pending){
    const hit=bs.find(b=>b.n===pending.ball);
    if(hit){const ok=hit.o===pending.outcome;
      if(ok){pts+=pending.points;streak++;best=Math.max(best,streak);boom(90);$('msg').textContent='✅ Correct! '+hit.o.toUpperCase()+' +'+pending.points+(streak>2?'  🔥 '+streak+' in a row!':'')}
      else{streak=0;$('msg').textContent='❌ It was a '+(hit.kind==='not_out'?'NOT OUT':hit.o)+'. '+hit.text}
      ss('pts',pts);ss('streak',streak);ss('best',best);me();unlock()}
    else if(s.ball_number>pending.ball){$('msg').textContent='That ball was not bowled. Predict again!';unlock()}
  }
  deadline=Date.now()+s.next_ball_in_ms;clearTimeout(draw.t);draw.t=setTimeout(tick,Math.max(200,s.next_ball_in_ms+120));
}
function unlock(){pending=null;document.querySelectorAll('#pred button').forEach(b=>{b.disabled=false;b.classList.remove('picked')})}
function tick(){fetch('/api/score').then(r=>{if(!r.ok)throw 0;return r.json()}).then(draw).catch(()=>{errs++;$('conn').className='cdot bad';$('connt').textContent='reconnecting…';clearTimeout(draw.t);draw.t=setTimeout(tick,Math.min(8000,1000*errs))})}
function predict(o){
  if(pending)return;
  fetch('/predict?outcome='+o+'&fan='+encodeURIComponent($('fan').value||'anonymous'),{method:'POST'}).then(r=>r.text().then(t=>{
    if(!r.ok){$('msg').textContent='⚠️ The server said '+r.status+' (that is what a bad release looks like). Try again.';return}
    const j=JSON.parse(t);pending={outcome:o,ball:j.for_ball,points:j.points_if_right};
    document.querySelectorAll('#pred button').forEach(b=>{b.disabled=true;if(b.dataset.o===o)b.classList.add('picked')});
    $('msg').textContent='🔒 Locked: '+o.toUpperCase()+' (+'+j.points_if_right+'). The bowler is running in…';
  })).catch(()=>{$('msg').textContent='⚠️ Could not reach the server. Try again.'});
}
function frame(){const left=Math.max(0,deadline-Date.now());$('ring').style.strokeDashoffset=169.6*(1-Math.min(1,left/3000));$('sec').textContent=Math.ceil(left/1000);
  noise=Math.max(8,noise-.25);$('noise').style.width=noise+'%';$('db').textContent=Math.round(60+noise*.6)+' dB';requestAnimationFrame(frame)}
const cv=$('fx'),cx=cv.getContext('2d');let ps=[];
function size(){cv.width=innerWidth;cv.height=innerHeight}size();addEventListener('resize',size);
function boom(n,cols){if(RM)return;cols=cols||['#ffc83d','#ff4d5e','#4da3ff','#b57bff','#2ee59d'];for(let i=0;i<n;i++)ps.push({x:innerWidth/2,y:innerHeight/3,vx:(Math.random()-.5)*15,vy:Math.random()*-13-2,c:cols[i%cols.length],l:90+Math.random()*40});if(ps.length===n)anim()}
function anim(){cx.clearRect(0,0,cv.width,cv.height);ps=ps.filter(p=>p.l-->0);ps.forEach(p=>{p.x+=p.vx;p.y+=p.vy;p.vy+=.35;cx.fillStyle=p.c;cx.fillRect(p.x,p.y,6,9)});if(ps.length)requestAnimationFrame(anim);else cx.clearRect(0,0,cv.width,cv.height)}
fetch('/api/info').then(r=>r.json()).then(i=>{$('v').textContent=i.version+' · served by '+i.hostname;$('pod').textContent=i.hostname}).catch(()=>{});
me();tick();frame();
</script></html>
"""
EMOJI = {"dot": "\u26aa", "single": "1\ufe0f\u20e3", "four": "\U0001F535", "six": "\U0001F680", "wicket": "\U0001F4A5"}


def page():
    """The live page (page.html). The prediction buttons are built from PREDICTIONS, so a new outcome in the code is a new button."""
    buttons = "".join(f'<button data-o="{o}" onclick="predict(\'{o}\')"><span>{EMOJI.get(o, "?")}</span>{o}<em>+{p}</em></button>'
                      for o, p in PREDICTIONS.items())
    return PAGE.replace("__BUTTONS__", buttons).encode()


class Handler(BaseHTTPRequestHandler):
    server_version = "match-day"

    def log_message(self, *args):  # we log ourselves, as JSON
        pass

    def reply(self, status, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else (json.dumps(body) + "\n" if ctype == "application/json" else body).encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        return status

    def handle_any(self):
        global IN_FLIGHT
        url = urlparse(self.path)
        path, q = url.path, {k: v[0] for k, v in parse_qs(url.query).items()}
        label = route_label(path)
        trace_id = (self.headers.get("X-Trace-Id") or secrets.token_hex(16))[:32]
        span_id = secrets.token_hex(8)
        start = time.time()
        with LOCK:
            IN_FLIGHT += 1
        try:
            status = self.dispatch(self.command, path, q)
        except Exception as exc:  # never crash the server on one bad request
            log("error", "unhandled error", error=str(exc), path=label, trace_id=trace_id)
            status = self.reply(500, {"error": "internal error"})
        finally:
            with LOCK:
                IN_FLIGHT -= 1
        end = time.time()
        if label != "/metrics":
            record(self.command, label, status, end - start)
            level = "error" if status >= 500 else "info"
            log(level, "request", method=self.command, path=label, status=status,
                duration_ms=round((end - start) * 1000, 1), trace_id=trace_id)
            send_span(f"{self.command} {label}", trace_id, span_id, start, end, status,
                      {"http.method": self.command, "http.route": label, "http.status_code": status})

    def chaos(self):
        """Apply injected latency and failures. Returns an error status or None."""
        if CHAOS["latency_ms"]:
            time.sleep(CHAOS["latency_ms"] / 1000.0)
        if random.random() < CHAOS["error_rate"]:
            return self.reply(500, {"error": "chaos: injected failure"})
        return None

    def dispatch(self, method, path, q):
        if path == "/metrics":
            return self.reply(200, render_metrics(), "text/plain; version=0.0.4")
        if path == "/healthz":
            return self.reply(200, {"status": "alive"})
        if path == "/readyz":
            return self.reply(200, {"status": "ready"})
        if path == "/chaos" and method == "POST":
            try:
                rate = min(max(float(q.get("error_rate", CHAOS["error_rate"])), 0.0), 1.0)
                lat = min(max(int(q.get("latency_ms", CHAOS["latency_ms"])), 0), 5000)
            except ValueError:
                return self.reply(400, {"error": "error_rate must be 0..1 and latency_ms an integer"})
            CHAOS.update(error_rate=rate, latency_ms=lat)
            log("warn", "chaos configured", **CHAOS)
            return self.reply(200, CHAOS)
        if path == "/chaos/reset" and method == "POST":
            CHAOS.update(error_rate=0.0, latency_ms=0)
            log("info", "chaos reset")
            return self.reply(200, CHAOS)
        if path == "/":
            return self.reply(200, page(), "text/html; charset=utf-8")
        if path == "/api/info":
            return self.reply(200, {"service": SERVICE_NAME, "version": APP_VERSION, "hostname": HOSTNAME,
                                    "uptime_seconds": int(time.time() - STARTED_AT), "chaos": CHAOS})
        if path == "/api/score":
            return self.reply(200, scoreboard())
        if path == "/predict" and method in ("GET", "POST"):
            failed = self.chaos()
            if failed:
                return failed
            outcome = q.get("outcome", "six")
            if outcome not in PREDICTIONS:
                return self.reply(400, {"error": f"unknown outcome, choose one of {sorted(PREDICTIONS)}"})
            with LOCK:
                PREDICTED[outcome] = PREDICTED.get(outcome, 0) + 1
            return self.reply(200, {"ok": True, "outcome": outcome, "for_ball": scoreboard()["ball_number"] + 1,
                                    "points_if_right": PREDICTIONS[outcome], "fan": q.get("fan", "anonymous"),
                                    "served_by": HOSTNAME})
        return self.reply(404, {"error": "not found"})

    do_GET = do_POST = handle_any


class Server(ThreadingHTTPServer):
    daemon_threads = False  # on shutdown, wait for in-flight requests to finish (graceful, for rolling updates)


def main():
    log("info", "starting", port=PORT, tracing=bool(OTLP))
    server = Server(("0.0.0.0", PORT), Handler)
    # PID 1 in a container ignores SIGTERM unless we handle it: without this, `docker stop` waits 10s then kills.
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=server.shutdown).start())
    server.serve_forever()
    server.server_close()
    log("info", "stopped gracefully")


if __name__ == "__main__":
    main()
