"""
🏏 "IPL Match Day": the small service used in every lab in this track.

A live T20-style match runs all the time. Fans watch the score and PREDICT THE NEXT BALL. Last over, everyone refreshes,
traffic spikes: exactly the kind of moment a platform must survive.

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
  BALL_SECONDS   seconds per ball, default 3 (a 20-over innings lasts 6 minutes)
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
# Fan-made and illustrative: real club and player names make it fun, but the squads are not official and every ball is simulated.
TEAMS = (
    {"code": "RCB", "name": "Royal Challengers Bengaluru", "color": "#d1202f", "accent": "#f2c230",
     "batters": ["Virat Kohli", "Faf du Plessis", "Rajat Patidar", "Glenn Maxwell", "Cameron Green", "Dinesh Karthik",
                 "Mahipal Lomror", "Anuj Rawat", "Karn Sharma", "Mohammed Siraj", "Yash Dayal"],
     "bowlers": ["Mohammed Siraj", "Yash Dayal", "Karn Sharma", "Glenn Maxwell", "Cameron Green"]},
    {"code": "CSK", "name": "Chennai Super Kings", "color": "#f5c400", "accent": "#0a5ba8",
     "batters": ["Ruturaj Gaikwad", "Rachin Ravindra", "Ajinkya Rahane", "Daryl Mitchell", "Shivam Dube", "Ravindra Jadeja",
                 "MS Dhoni", "Sameer Rizvi", "Deepak Chahar", "Tushar Deshpande", "Matheesha Pathirana"],
     "bowlers": ["Deepak Chahar", "Tushar Deshpande", "Matheesha Pathirana", "Ravindra Jadeja", "Daryl Mitchell"]},
)
COMMENTARY = {
    "dot": ["{b} lands it on a length, {s} defends. No run.", "Dot ball! {s} cannot get {b} away.", "{b} nails the yorker, {s} digs it out."],
    "single": ["{s} nudges it into the gap for a single.", "Quick single! {s} off {b}.", "{s} works it to deep square, one run."],
    "two": ["{s} places it in the gap and they come back for two.", "Good running! Two runs for {s}."],
    "four": ["FOUR! {s} drills {b} through the covers!", "FOUR! Cracking shot from {s}!", "FOUR! {s} pulls it to the fence, what timing!"],
    "six": ["SIX! {s} launches {b} into the stands!", "MAXIMUM! {s} sends it out of the ground!", "SIX! Helicopter shot from {s}, the crowd is on its feet!"],
    "wicket": ["OUT! {b} gets {s}! The crowd goes silent.", "WICKET! {s} holes out off {b}!", "BOWLED! {b} rattles the stumps, {s} has to go."],
}
OVERS = 20
BALLS = OVERS * 6                                   # 120 balls in an innings
RUNS = {"dot": 0, "single": 1, "two": 2, "four": 4, "six": 6}   # "wicket" scores nothing and falls a wicket
ODDS = (("dot", 32), ("single", 30), ("two", 8), ("four", 14), ("six", 8), ("wicket", 8))   # out of 100


def ball_outcome(match, innings, index):
    """What happened on ball `index` of `innings` in `match`. Always the same answer, on every Pod, forever."""
    roll = random.Random(f"{match}:{innings}:{index}").randrange(100)
    total = 0
    for outcome, weight in ODDS:
        total += weight
        if roll < total:
            return outcome
    return "dot"


def play(match, innings, last_index, target=None):
    """Replay the innings up to ball `last_index`. Returns (runs, wickets, balls_faced, recent_outcomes, ball_outcome_or_None)."""
    runs = wickets = faced = 0
    recent = []
    for index in range(last_index + 1):
        if wickets >= 10 or faced >= BALLS:
            break                                    # all out, or the overs are used up: no more balls
        outcome = ball_outcome(match, innings, index)
        faced += 1
        recent.append(outcome)
        if outcome == "wicket":
            wickets += 1
        else:
            runs += RUNS[outcome]
        if target is not None and runs >= target:
            break                                    # the chase is won
    return runs, wickets, faced, recent[-6:]


@lru_cache(maxsize=64)
def first_innings_total(match):
    return play(match, 1, BALLS - 1)[0]


def overs_text(faced):
    return f"{faced // 6}.{faced % 6}"


def crease(match, innings, last_index, batters, bowlers, target=None):
    """Replay the innings ball by ball to know WHO faced and WHO bowled. Pure function of (match, innings, last_index)."""
    stats = [[0, 0] for _ in batters]               # runs, balls per batter
    strike, other, nxt = 0, 1, 2
    faced = runs = wickets = 0
    events = []
    for index in range(last_index + 1):
        if wickets >= 10 or faced >= BALLS:
            break
        outcome = ball_outcome(match, innings, index)
        faced += 1
        stats[strike][1] += 1
        bowler = bowlers[((faced - 1) // 6) % len(bowlers)]
        text = random.Random(f"c:{match}:{innings}:{index}").choice(COMMENTARY[outcome]).format(s=batters[strike], b=bowler)
        events.append({"n_in_innings": index, "o": outcome, "over": f"{(faced - 1) // 6}.{(faced - 1) % 6 + 1}",
                       "batter": batters[strike], "bowler": bowler, "text": text})
        if outcome == "wicket":
            wickets += 1
            if nxt < len(batters):
                strike, nxt = nxt, nxt + 1
        else:
            r = RUNS[outcome]
            stats[strike][0] += r
            runs += r
            if r % 2:
                strike, other = other, strike
        if faced % 6 == 0:
            strike, other = other, strike
        if target is not None and runs >= target:
            break
    over_idx = faced // 6 if faced < BALLS else (faced - 1) // 6
    return {"strike": strike, "other": other, "stats": stats, "events": events[-6:],
            "bowler": bowlers[over_idx % len(bowlers)], "faced": faced}


def scoreboard(now=None):
    """The live scoreboard at time `now` (seconds). The same on every Pod that asks at the same moment."""
    now = time.time() if now is None else now
    ball_number = int(now // BALL_SECONDS)            # a single clock-driven counter for the whole match
    per_match = 2 * BALLS
    match, k = divmod(ball_number, per_match)
    innings = 1 if k < BALLS else 2
    index = k % BALLS
    first, second = (TEAMS[0], TEAMS[1]) if match % 2 == 0 else (TEAMS[1], TEAMS[0])   # the teams take turns to bat first
    bat, bowl = (first, second) if innings == 1 else (second, first)
    batting, bowling = bat["code"], bowl["code"]
    target = first_innings_total(match) + 1 if innings == 2 else None
    runs, wickets, faced, recent = play(match, innings, index, target)
    cr = crease(match, innings, index, bat["batters"], bowl["bowlers"], target)
    delivered = faced > 0 and (index < BALLS)
    last_ball = recent[-1] if recent and delivered else None
    over = wickets >= 10 or faced >= BALLS or (target is not None and runs >= target)
    if innings == 1:
        status = f"{batting} {'all out' if wickets >= 10 else 'batting first'}"
    elif runs >= target:
        status = f"{batting} won by {10 - wickets} wickets"
    elif over:
        status = f"{bowling} won by {target - 1 - runs} runs"
    else:
        status = f"{batting} need {target - runs} runs from {BALLS - faced} balls"
    base = ball_number - index
    balls = [dict(e, n=base + e.pop("n_in_innings")) for e in cr["events"]]
    st, ot = cr["strike"], cr["other"]
    return {
        "match": match + 1, "innings": innings, "batting": batting, "bowling": bowling,
        "batting_name": bat["name"], "bowling_name": bowl["name"], "batting_color": bat["color"], "bowling_color": bowl["color"],
        "runs": runs, "wickets": wickets, "over": overs_text(faced), "target": target,
        "run_rate": round(runs * 6 / faced, 2) if faced else 0.0,
        "required_rate": round((target - runs) * 6 / (BALLS - faced), 2) if target and not over and faced < BALLS else None,
        "striker": {"name": bat["batters"][st], "runs": cr["stats"][st][0], "balls": cr["stats"][st][1]},
        "non_striker": {"name": bat["batters"][ot], "runs": cr["stats"][ot][0], "balls": cr["stats"][ot][1]},
        "bowler": cr["bowler"], "balls": balls,
        "last_balls": recent, "last_ball": last_ball, "innings_over": over,
        "ball_number": ball_number, "next_ball_in_ms": int((BALL_SECONDS - now % BALL_SECONDS) * 1000),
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
<title>IPL Match Day</title>
<style>
:root{--bg:#0a0f1f;--card:#131a33;--card2:#1a2344;--ink:#f4f6ff;--mute:#93a0c8;--line:#26305c;--gold:#ffc83d;--red:#ff4d5e;--green:#2ee59d;--blue:#4da3ff;--purple:#b57bff;--a:#d1202f;--b:#f5c400}
*{box-sizing:border-box}
body{margin:0;background:radial-gradient(1200px 600px at 50% -10%,#1d2a6b 0%,var(--bg) 60%);color:var(--ink);font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;min-height:100vh}
main{max-width:760px;margin:0 auto;padding:14px 14px 40px}
header{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px}
h1{font-size:1.25rem;margin:0;letter-spacing:.5px}
.live{display:inline-flex;align-items:center;gap:6px;font-weight:700;font-size:.8rem;color:var(--red)}
.live i{width:9px;height:9px;border-radius:50%;background:var(--red);animation:pulse 1.2s infinite}
@keyframes pulse{0%{box-shadow:0 0 0 0 #ff4d5e99}100%{box-shadow:0 0 0 10px #ff4d5e00}}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:14px 16px;margin:12px 0}
.vs{display:flex;align-items:center;justify-content:space-between;color:var(--mute);font-size:.85rem;margin-bottom:8px}
.board{display:flex;align-items:center;gap:14px}
.badge{width:58px;height:58px;border-radius:50%;display:grid;place-items:center;font-weight:900;font-size:1.05rem;color:#111;border:3px solid #fff3;flex:none}
.score{font-size:2.8rem;font-weight:900;line-height:1}
.score small{font-size:1.1rem;color:var(--mute);font-weight:600;margin-left:6px}
.chips{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}
.chip{background:var(--card2);border:1px solid var(--line);border-radius:999px;padding:3px 10px;font-size:.78rem;color:var(--mute)}
.chip b{color:var(--ink)}
.status{margin-top:10px;font-weight:700;color:var(--gold)}
.players{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:10px}
.pl{background:var(--card2);border-radius:12px;padding:8px 10px;font-size:.9rem}
.pl small{display:block;color:var(--mute);font-size:.72rem}
.pl .on{color:var(--gold)}
.over{display:flex;gap:8px;margin-top:10px;align-items:center;flex-wrap:wrap}
.ball{width:34px;height:34px;border-radius:50%;display:grid;place-items:center;font-weight:800;background:#2a345f;transition:.3s}
.ball.four{background:var(--blue);color:#06142b}.ball.six{background:var(--purple);color:#1a0836}.ball.wicket{background:var(--red)}
.ball.single,.ball.two{background:#3a4a86}
.ball.new{animation:pop .5s}@keyframes pop{0%{transform:scale(.3)}70%{transform:scale(1.25)}100%{transform:scale(1)}}
h2{font-size:1rem;margin:0 0 8px}
.pred{display:grid;grid-template-columns:repeat(auto-fit,minmax(104px,1fr));gap:8px}
.pred button{border:0;border-radius:14px;padding:12px 6px;background:var(--card2);color:var(--ink);font-size:.95rem;cursor:pointer;border:1px solid var(--line);transition:.15s}
.pred button span{display:block;font-size:1.5rem}
.pred button em{display:block;font-style:normal;color:var(--gold);font-weight:800;font-size:.8rem}
.pred button:hover:not(:disabled){transform:translateY(-2px);border-color:var(--gold)}
.pred button:disabled{opacity:.45;cursor:not-allowed}
.pred button.picked{outline:3px solid var(--gold);opacity:1}
.timer{height:8px;background:var(--card2);border-radius:99px;overflow:hidden;margin:10px 0 4px}
.timer div{height:100%;width:100%;background:linear-gradient(90deg,var(--green),var(--gold));transform-origin:left}
.msg{min-height:1.5em;font-weight:700}
.me{display:flex;justify-content:space-between;gap:10px;align-items:center;flex-wrap:wrap}
.pts{font-size:2rem;font-weight:900;color:var(--gold)}
.lvl{color:var(--mute);font-size:.85rem}
.bar{height:6px;background:var(--card2);border-radius:99px;margin-top:6px;overflow:hidden}.bar div{height:100%;background:var(--gold);width:0;transition:.5s}
input{background:var(--card2);border:1px solid var(--line);color:var(--ink);border-radius:10px;padding:7px 10px;width:150px}
.feed{list-style:none;padding:0;margin:0}
.feed li{padding:7px 0;border-bottom:1px solid var(--line);font-size:.9rem;display:flex;gap:10px}
.feed li:last-child{border:0}.feed .ov{color:var(--mute);min-width:34px}
.feed li.six{color:var(--purple);font-weight:700}.feed li.four{color:var(--blue);font-weight:700}.feed li.wicket{color:var(--red);font-weight:700}
footer{color:var(--mute);font-size:.75rem;text-align:center;margin-top:18px;line-height:1.6}
.shake{animation:shake .5s}@keyframes shake{20%{transform:translateX(-8px)}40%{transform:translateX(8px)}60%{transform:translateX(-5px)}80%{transform:translateX(5px)}}
canvas{position:fixed;inset:0;pointer-events:none;z-index:9}
</style>
<body><canvas id=fx></canvas><main id=app>
<header><h1>🏏 IPL Match Day</h1><span class=live><i></i>LIVE</span></header>

<section class=card id=boardcard>
  <div class=vs><span id=vs>loading…</span><span id=inn></span></div>
  <div class=board>
    <div class=badge id=badge>—</div>
    <div><div class=score id=score>—</div>
      <div class=chips><span class=chip>Overs <b id=ov>0.0</b></span><span class=chip>Run rate <b id=crr>0</b></span><span class=chip id=rrrchip hidden>Need <b id=rrr></b> an over</span></div></div>
  </div>
  <div class=status id=status></div>
  <div class=players>
    <div class=pl><small>🏏 on strike</small><b class=on id=st>—</b> <span id=sts></span></div>
    <div class=pl><small>🏏 at the other end</small><b id=ns>—</b> <span id=nss></span></div>
    <div class=pl style="grid-column:1/3"><small>🎯 bowling now</small><b id=bw>—</b></div>
  </div>
  <div class=over id=balls></div>
</section>

<section class=card>
  <h2>🔮 Predict the next ball</h2>
  <div class=pred id=pred>__BUTTONS__</div>
  <div class=timer><div id=bar></div></div>
  <div class=msg id=msg>Pick what you think happens next. Rarer = more points!</div>
</section>

<section class=card>
  <div class=me>
    <div><div class=pts id=pts>0</div><div class=lvl id=lvl>Gully Cricketer</div></div>
    <div style="text-align:right"><div class=lvl>🔥 streak <b id=streak>0</b> · best <b id=best>0</b></div>
    <div style="margin-top:6px"><input id=fan maxlength=14 placeholder="your name (optional)"></div></div>
  </div>
  <div class=bar><div id=lbar></div></div>
</section>

<section class=card><h2>🎙️ Commentary</h2><ul class=feed id=feed></ul></section>

<footer>version <span id=v>…</span><br>
Fan-made practice app for learning Kubernetes. Not affiliated with the IPL, RCB or CSK. Squads are illustrative and every ball is simulated.
<br>Refresh a few times: different Pods serve you, but the scoreboard is identical. That is the platform working. 🚀</footer>
</main>
<script>
const $=id=>document.getElementById(id);
const E={dot:'⚪',single:'1️⃣',two:'2️⃣',four:'🔵',six:'🚀',wicket:'💥'};
const CH={dot:'·',single:'1',two:'2',four:'4',six:'6',wicket:'W'};
const LEVELS=[[0,'Gully Cricketer'],[50,'Club Player'],[150,'Ranji Regular'],[300,'India Cap 🧢'],[600,'Orange Cap 🟠'],[1000,'Match Day GOAT 🐐']];
const ls=(k,d)=>{try{return localStorage.getItem(k)??d}catch(e){return d}}, ss=(k,v)=>{try{localStorage.setItem(k,v)}catch(e){}};
let pts=+ls('pts',0),streak=+ls('streak',0),best=+ls('best',0),pending=null,deadline=Date.now()+3000,seen=0,last=null;
$('fan').value=ls('fan','');$('fan').onchange=()=>ss('fan',$('fan').value);
function level(){let i=0;LEVELS.forEach((l,j)=>{if(pts>=l[0])i=j});const nx=LEVELS[i+1];$('lvl').textContent=LEVELS[i][1]+(nx?' · next at '+nx[0]:'');$('lbar').style.width=(nx?(pts-LEVELS[i][0])/(nx[0]-LEVELS[i][0])*100:100)+'%'}
function me(){$('pts').textContent=pts;$('streak').textContent=streak;$('best').textContent=best;level()}
function draw(s){
  last=s;
  document.documentElement.style.setProperty('--a',s.batting_color);
  $('badge').textContent=s.batting;$('badge').style.background=s.batting_color;$('badge').style.color=s.batting==='CSK'?'#111':'#fff';
  $('vs').textContent=s.batting_name+' vs '+s.bowling_name;$('inn').textContent='Innings '+s.innings+' of 2';
  $('score').innerHTML=s.runs+'/'+s.wickets+'<small>('+s.over+')</small>';
  $('ov').textContent=s.over;$('crr').textContent=s.run_rate.toFixed(2);
  $('rrrchip').hidden=s.required_rate==null;if(s.required_rate!=null)$('rrr').textContent=s.required_rate.toFixed(2);
  $('status').textContent=s.status;
  $('st').textContent=s.striker.name+' *';$('sts').textContent=s.striker.runs+' ('+s.striker.balls+')';
  $('ns').textContent=s.non_striker.name;$('nss').textContent=s.non_striker.runs+' ('+s.non_striker.balls+')';
  $('bw').textContent=s.bowler;
  const bs=s.balls;$('balls').innerHTML=bs.map(b=>'<div class="ball '+b.o+(b.n>seen&&seen?' new':'')+'">'+CH[b.o]+'</div>').join('');
  $('feed').innerHTML=bs.slice().reverse().map(b=>'<li class="'+b.o+'"><span class=ov>'+b.over+'</span><span>'+b.text+'</span></li>').join('');
  const newest=bs.length?bs[bs.length-1]:null;
  if(newest&&seen&&newest.n>seen){if(newest.o==='six')boom(120);else if(newest.o==='four')boom(50);else if(newest.o==='wicket'){$('app').classList.remove('shake');void $('app').offsetWidth;$('app').classList.add('shake')}}
  if(newest)seen=Math.max(seen,newest.n);else if(!seen)seen=s.ball_number;
  if(pending){
    const hit=bs.find(b=>b.n===pending.ball);
    if(hit){const ok=hit.o===pending.outcome;
      if(ok){pts+=pending.points;streak++;best=Math.max(best,streak);boom(ok&&hit.o==='six'?160:90);$('msg').textContent='✅ Correct! '+hit.o.toUpperCase()+' +'+pending.points+(streak>2?'  🔥 '+streak+' in a row!':'')}
      else{streak=0;$('msg').textContent='❌ It was a '+hit.o+'. '+hit.text}
      ss('pts',pts);ss('streak',streak);ss('best',best);me();unlock()}
    else if(s.ball_number>pending.ball){$('msg').textContent='That ball was not bowled (innings break). Predict again!';unlock()}
  }
  deadline=Date.now()+s.next_ball_in_ms;
  clearTimeout(draw.t);draw.t=setTimeout(tick,s.next_ball_in_ms+150);
}
function unlock(){pending=null;document.querySelectorAll('#pred button').forEach(b=>{b.disabled=false;b.classList.remove('picked')})}
function tick(){fetch('/api/score').then(r=>r.json()).then(draw).catch(()=>{$('status').textContent='scoreboard unavailable, retrying…';clearTimeout(draw.t);draw.t=setTimeout(tick,2000)})}
function predict(o){
  if(pending)return;
  fetch('/predict?outcome='+o+'&fan='+encodeURIComponent($('fan').value||'anonymous'),{method:'POST'}).then(r=>r.text().then(t=>{
    if(!r.ok){$('msg').textContent='⚠️ The server said '+r.status+' (that is what a bad release looks like). Try again.';return}
    const j=JSON.parse(t);pending={outcome:o,ball:j.for_ball,points:j.points_if_right};
    document.querySelectorAll('#pred button').forEach(b=>{b.disabled=true;if(b.dataset.o===o)b.classList.add('picked')});
    $('msg').textContent='🔒 Locked: '+o.toUpperCase()+' (+'+j.points_if_right+'). The bowler is running in…';
  })).catch(()=>{$('msg').textContent='⚠️ Could not reach the server. Try again.'});
}
function frame(){const left=Math.max(0,deadline-Date.now());$('bar').style.transform='scaleX('+Math.min(1,left/3000)+')';requestAnimationFrame(frame)}
const cv=$('fx'),cx=cv.getContext('2d');let ps=[];
function size(){cv.width=innerWidth;cv.height=innerHeight}size();addEventListener('resize',size);
function boom(n){const cols=['#ffc83d','#ff4d5e','#4da3ff','#b57bff','#2ee59d'];for(let i=0;i<n;i++)ps.push({x:innerWidth/2,y:innerHeight/3,vx:(Math.random()-.5)*14,vy:Math.random()*-12-2,c:cols[i%5],l:90+Math.random()*40});if(ps.length===n)anim()}
function anim(){cx.clearRect(0,0,cv.width,cv.height);ps=ps.filter(p=>p.l-->0);ps.forEach(p=>{p.x+=p.vx;p.y+=p.vy;p.vy+=.35;cx.fillStyle=p.c;cx.fillRect(p.x,p.y,6,9)});if(ps.length)requestAnimationFrame(anim)}
fetch('/api/info').then(r=>r.json()).then(i=>$('v').textContent=i.version+' · served by '+i.hostname);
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
