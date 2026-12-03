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
TEAMS = ("Royal Rockets", "Super Strikers")        # made-up teams: no real club or player is used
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


def scoreboard(now=None):
    """The live scoreboard at time `now` (seconds). The same on every Pod that asks at the same moment."""
    now = time.time() if now is None else now
    ball_number = int(now // BALL_SECONDS)            # a single clock-driven counter for the whole match
    per_match = 2 * BALLS
    match, k = divmod(ball_number, per_match)
    innings = 1 if k < BALLS else 2
    index = k % BALLS
    batting, bowling = (TEAMS[0], TEAMS[1]) if innings == 1 else (TEAMS[1], TEAMS[0])
    target = first_innings_total(match) + 1 if innings == 2 else None
    runs, wickets, faced, recent = play(match, innings, index, target)
    delivered = faced > 0 and (index < BALLS)
    last_ball = recent[-1] if recent and delivered else None
    over = wickets >= 10 or faced >= BALLS or (target is not None and runs >= target)
    if innings == 1:
        status = f"{batting} {'all out' if wickets >= 10 else 'batting'}"
    elif runs >= target:
        status = f"{batting} won by {10 - wickets} wickets"
    elif over:
        status = f"{bowling} won by {target - 1 - runs} runs"
    else:
        status = f"{batting} need {target - runs} runs from {BALLS - faced} balls"
    return {
        "match": match + 1, "innings": innings, "batting": batting, "bowling": bowling,
        "runs": runs, "wickets": wickets, "over": overs_text(faced), "target": target,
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


def page():
    """The live page. The prediction buttons are built from PREDICTIONS, so a new outcome in the code is a new button."""
    buttons = " ".join(f'<button onclick="predict(\'{o}\')">{o} (+{p})</button>' for o, p in PREDICTIONS.items())
    return f"""<!doctype html><meta charset=utf-8><title>IPL Match Day</title>
<body style="font-family:system-ui;max-width:36rem;margin:2rem auto;padding:0 1rem">
<h1>\U0001F3CF IPL Match Day</h1><p id=v></p>
<div id=board style="border:2px solid #444;border-radius:8px;padding:.6rem 1rem;margin:.6rem 0">
<div id=score style="font-size:2rem;font-weight:700">loading...</div>
<div id=status></div><div id=balls style="font-size:1.4rem;letter-spacing:.2rem;margin-top:.3rem"></div></div>
<p><b>Predict the next ball:</b><br>{buttons}</p>
<p id=points>Your points: 0</p>
<pre id=out>Click a prediction.</pre>
<script>
let pts = +(localStorage.getItem('pts') || 0), pending = null;
const chip = o => ({{dot:'\\u00b7', single:'1', two:'2', four:'4', six:'6', wicket:'W'}}[o] || '?');
function draw(s) {{
  score.textContent = s.batting + ' ' + s.runs + '/' + s.wickets + ' (' + s.over + ')';
  status.textContent = 'Match ' + s.match + ', innings ' + s.innings + ': ' + s.status;
  balls.textContent = s.last_balls.map(chip).join(' ');
  if (pending && s.ball_number >= pending.ball) {{
    const hit = s.last_ball === pending.outcome;
    if (hit) {{ pts += pending.points; localStorage.setItem('pts', pts); }}
    out.textContent = (hit ? 'Correct! ' + pending.outcome + ' +' + pending.points : 'Not this time: it was ' + (s.last_ball || 'no ball'));
    points.textContent = 'Your points: ' + pts; pending = null;
  }}
}}
function tick() {{ fetch('/api/score').then(r => r.json()).then(draw).catch(() => status.textContent = 'scoreboard unavailable'); }}
function predict(o) {{
  fetch('/predict?outcome=' + o, {{method: 'POST'}}).then(r => r.text().then(t => {{
    out.textContent = r.status + ' ' + t;
    if (r.ok) {{ const j = JSON.parse(t); pending = {{outcome: o, ball: j.for_ball, points: j.points_if_right}}; }}
  }}));
}}
fetch('/api/info').then(r => r.json()).then(i => v.textContent = 'version ' + i.version + ' \\u00b7 served by ' + i.hostname);
tick(); setInterval(tick, 1000);
</script>""".encode()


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
