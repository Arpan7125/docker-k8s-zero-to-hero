"""Unit + HTTP tests for IPL Match Day. Run:  python3 -m unittest discover -s tests -v  (from the app folder)"""
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app  # noqa: E402

app.log = lambda *args, **kwargs: None  # keep test output readable


def call(base, path, method="GET"):
    req = urllib.request.Request(base + path, method=method, data=b"" if method == "POST" else None)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


class MatchTests(unittest.TestCase):
    """The match is a pure function of the clock: this is what lets every Pod show the SAME scoreboard with no shared state."""

    def test_same_moment_same_scoreboard(self):
        self.assertEqual(app.scoreboard(1_700_000_000.0), app.scoreboard(1_700_000_000.0))

    def test_scoreboard_is_pinned(self):
        # A golden value: if someone changes the match algorithm, two versions of the app would disagree about the score.
        s = app.scoreboard(1_700_000_000.0)
        self.assertEqual((s["match"], s["innings"], s["runs"], s["wickets"], s["over"]), (4722223, 1, 52, 3, "4.3"))
        self.assertEqual(s["last_balls"], ["four", "single", "wicket", "single", "dot", "single"])

    def test_every_ball_of_a_match_obeys_the_rules(self):
        step = app.BALL_SECONDS
        match_start = 1000 * app.BALLS * step          # the start of some match
        last = None
        for n in range(app.BALLS):
            s = app.scoreboard(match_start + n * step + 0.1)
            self.assertLessEqual(s["wickets"], 10)
            self.assertGreaterEqual(s["runs"], 0)
            self.assertEqual(s["innings"], 1)
            if last:
                self.assertGreaterEqual(s["runs"], last["runs"])      # runs never go backwards
                self.assertGreaterEqual(s["wickets"], last["wickets"])
            last = s
        self.assertTrue(last["innings_over"] or last["over"] == "19.5")
        self.assertEqual(sum(last["over_runs"]), last["runs"])       # the runs-per-over chart adds up to the score

    def test_outcomes_follow_the_odds(self):
        n = 20000
        counts = {}
        for i in range(n):
            o = app.ball_outcome(1, 1, i)
            counts[o] = counts.get(o, 0) + 1
        for outcome, weight in app.ODDS:
            self.assertAlmostEqual(counts[outcome] / n * 100, weight, delta=2.0)

    def test_odds_add_up_to_100(self):
        self.assertEqual(sum(w for _, w in app.ODDS), 100)


class ServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        app.CHAOS.update(error_rate=0.0, latency_ms=0)

    def test_health_endpoints(self):
        for p in ("/healthz", "/readyz"):
            self.assertEqual(call(self.base, p)[0], 200)

    def test_score_endpoint(self):
        status, body = call(self.base, "/api/score")
        self.assertEqual(status, 200)
        s = json.loads(body)
        for key in ("match", "innings", "batting", "runs", "wickets", "over", "last_balls", "ball_number", "status"):
            self.assertIn(key, s)

    def test_page_shows_version_line_and_a_button_per_outcome(self):
        status, body = call(self.base, "/")
        self.assertEqual(status, 200)
        self.assertIn("served by", body)
        for outcome in app.PREDICTIONS:
            self.assertIn(f"predict('{outcome}')", body)

    def test_prediction_ok_and_counted(self):
        status, body = call(self.base, "/predict?outcome=six&fan=Asha", "POST")
        self.assertEqual(status, 200)
        j = json.loads(body)
        self.assertEqual(j["points_if_right"], 15)
        self.assertEqual(j["fan"], "Asha")
        self.assertIn('predictions_total{outcome="six"}', call(self.base, "/metrics")[1])

    def test_unknown_outcome_is_400(self):
        # "two" is a real result on the field but NOT on the prediction menu yet: the exercise in the Ship It style (add it, test first)
        self.assertEqual(call(self.base, "/predict?outcome=two", "POST")[0], 400)
        self.assertEqual(call(self.base, "/predict?outcome=sixer", "POST")[0], 400)

    def test_unknown_path_uses_other_label(self):
        self.assertEqual(call(self.base, "/nope/123")[0], 404)
        self.assertIn('path="other"', call(self.base, "/metrics")[1])

    def test_metrics_format(self):
        call(self.base, "/api/info")
        text = call(self.base, "/metrics")[1]
        for needle in ("# TYPE http_requests_total counter", "http_request_duration_seconds_bucket", "app_info{version="):
            self.assertIn(needle, text)

    def test_chaos_makes_predictions_fail_then_reset_heals(self):
        self.assertEqual(call(self.base, "/chaos?error_rate=1", "POST")[0], 200)
        self.assertEqual(call(self.base, "/predict", "POST")[0], 500)
        self.assertEqual(call(self.base, "/api/score")[0], 200)       # the scoreboard stays up: only predictions fail
        self.assertEqual(call(self.base, "/chaos/reset", "POST")[0], 200)
        self.assertEqual(call(self.base, "/predict", "POST")[0], 200)

    def test_chaos_rejects_garbage(self):
        self.assertEqual(call(self.base, "/chaos?error_rate=abc", "POST")[0], 400)

    def test_health_is_never_broken_by_chaos(self):
        call(self.base, "/chaos?error_rate=1", "POST")
        self.assertEqual(call(self.base, "/healthz")[0], 200)


class PlayersAndCommentary(unittest.TestCase):
    def test_real_teams_and_named_players(self):
        for now in (1_700_000_000.0, 1_700_000_000.0 + 3 * 130, 1_700_000_000.0 + 3 * 250):
            s = app.scoreboard(now)
            self.assertEqual({s["batting"], s["bowling"]}, {"RCB", "CSK"})
            squads = {t["code"]: t for t in app.TEAMS}
            bat, bowl = squads[s["batting"]], squads[s["bowling"]]
            self.assertIn(s["striker"]["name"], bat["batters"])
            self.assertIn(s["non_striker"]["name"], bat["batters"])
            self.assertNotEqual(s["striker"]["name"], s["non_striker"]["name"])
            self.assertIn(s["bowler"], bowl["bowlers"])

    def test_commentary_is_deterministic_and_mentions_the_players(self):
        a, b = app.scoreboard(1_700_000_000.0), app.scoreboard(1_700_000_000.5)
        self.assertEqual(a["balls"], b["balls"])
        for ball in a["balls"]:
            self.assertIn(ball["o"], app.PREDICTIONS | {"two": 2})
            self.assertTrue(ball["batter"] in ball["text"] or ball["bowler"] in ball["text"])

    def test_each_ball_has_a_global_number_that_matches_the_clock(self):
        s = app.scoreboard(1_700_000_000.0)
        self.assertEqual(s["balls"][-1]["n"], s["ball_number"])

    def test_rcb_always_bat_at_home_with_kohli_opening(self):
        for m in range(50):
            s = app.scoreboard(m * app.BALLS * app.BALL_SECONDS + 0.1)
            self.assertEqual((s["batting"], s["bowling"]), ("RCB", "CSK"))
            self.assertEqual(s["balls"][0]["batter"], "Virat Kohli")          # Kohli faces the first ball
            self.assertIn("Bengaluru", s["venue"])

    def test_dhoni_stumps_a_batter_in_almost_every_innings(self):
        hit = 0
        for m in range(300):
            r = app.replay(m, app.BALLS - 1)
            if any(e["kind"] == "stumped" and e["fielder"] == "MS Dhoni" and e["bowler"] == "Ravindra Jadeja" for e in r["events"]):
                hit += 1
        self.assertGreaterEqual(hit, 285)                              # the moment the crowd waits for, in 95%+ of matches

    def test_the_star_is_not_dismissed_cheaply(self):
        for m in range(300):
            r = app.replay(m, app.BALLS - 1)
            first_out = next((e for e in r["events"] if e["o"] == "wicket" and e["batter"] == "Virat Kohli"), None)
            if first_out:
                kohli_runs = sum(x["r"] for x in r["events"] if x["batter"] == "Virat Kohli" and x["i"] < first_out["i"])
                self.assertGreaterEqual(kohli_runs, 40)

    def test_fall_of_wickets_lists_every_wicket(self):
        s = app.scoreboard(1_700_000_000.0 + app.BALL_SECONDS * 60)
        self.assertEqual(len(s["fall_of_wickets"]), s["wickets"])

    def test_page_has_a_button_per_outcome_and_the_version_line(self):
        html = app.page().decode()
        for outcome in app.PREDICTIONS:
            self.assertIn(f'data-o="{outcome}"', html)
        self.assertIn("served by", html)
        self.assertNotIn("__BUTTONS__", html)


if __name__ == "__main__":
    unittest.main()
