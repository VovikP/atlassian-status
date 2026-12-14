"""A failed read must never look like an empty page. Run: python -m unittest discover tests"""
import json, os, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import collect, providers, report  # noqa: E402


def api(iid, created="2026-11-01T00:00:00Z", **kw):
    return {"id": iid, "name": "n", "created_at": created, "status": "resolved",
            "incident_updates": [{"created_at": created, "status": "resolved", "body": None}], **kw}


class Collect(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name
        for p in (mock.patch.object(collect, "OUT", self.d), mock.patch("builtins.print")):
            p.start()
            self.addCleanup(p.stop)

    def put(self, n, text):
        with open(os.path.join(self.d, n), "w", encoding="utf-8") as f:
            f.write(text)

    def get(self, n):
        with open(os.path.join(self.d, n), encoding="utf-8") as f:
            return f.read()

    def run_inc(self, feeds, now="2026-11-02T00:00:00Z"):
        with mock.patch.object(collect, "fetch", lambda url, *a: feeds.get(url.split("/")[2])):
            return collect.incremental([{"host": h} for h in feeds], now, create=True)

    def test_no_network_writes_nothing(self):
        self.put("hosts.json", '[{"host": "a"}]')
        self.put("incidents.jsonl", '{"host": "a", "id": "1"}\n')
        for args in ([], ["--incremental"], ["--hosts-only"]):
            with mock.patch.object(collect, "fetch", lambda *a: None), \
                    mock.patch.object(sys, "argv", ["collect.py"] + args):
                self.assertRaises(SystemExit, collect.main)
        self.assertEqual(self.get("hosts.json"), '[{"host": "a"}]')
        self.assertIn('"1"', self.get("incidents.jsonl"))

    def test_failed_page_keeps_its_state(self):
        self.run_inc({"a": {"incidents": [api("1")]}, "b": {"incidents": [api("2")]}})
        self.run_inc({"a": {"incidents": [api("1")]}, "b": None})
        self.assertEqual(json.loads(self.get("feed_state.json")), {"a": ["1"], "b": ["2"]})
        self.assertNotIn("left_feed_at", self.get("incidents.jsonl"))

    def test_dropped_incident_is_a_departure_and_return_clears_it(self):
        self.run_inc({"a": {"incidents": [api("1"), api("2")]}})
        self.run_inc({"a": {"incidents": [api("2")]}})
        self.assertIn("left_feed_at", self.get("incidents.jsonl"))
        self.run_inc({"a": {"incidents": [api("1"), api("2")]}})
        self.assertNotIn("left_feed_at", self.get("incidents.jsonl"))

    def test_suddenly_empty_feed_is_a_bad_read(self):
        self.run_inc({"a": {"incidents": [api("1")]}, "b": {"incidents": [api("2")]}})
        self.run_inc({"a": {"incidents": []}, "b": {"incidents": [api("2")]}})
        self.assertNotIn("left_feed_at", self.get("incidents.jsonl"))
        self.assertEqual(json.loads(self.get("feed_state.json"))["a"], ["1"])

    def test_history_row_upgraded_without_an_edit(self):
        self.put("incidents.jsonl", json.dumps({"host": "a", "id": "1", "source": "history",
                                                "created_at": "2026-11-01T00:00:00Z", "first_seen": "t"}) + "\n")
        self.run_inc({"a": {"incidents": [api("1", resolved_at="2026-11-01T01:00:00Z")]}})
        row = json.loads(self.get("incidents.jsonl"))
        self.assertEqual((row["source"], row["resolved_at"], row["first_seen"]), ("v2", "2026-11-01T01:00:00Z", "t"))
        self.assertFalse(os.path.exists(os.path.join(self.d, "changes.jsonl")))

    def test_odd_records_are_skipped_not_fatal(self):
        self.run_inc({"a": {"incidents": [api("1"), {"id": "2"}, "x", {"created_at": "t"},
                                          {"id": "3", "created_at": "2026-11-01T00:00:00Z", "components": [{}]}]}})
        self.assertEqual(json.loads(self.get("feed_state.json")), {"a": ["1", "3"]})

    def test_all_failed_writes_nothing(self):
        self.assertRaises(SystemExit, self.run_inc, {"a": None, "b": {"error": "x"}})
        self.assertEqual(os.listdir(self.d), [])

    def test_unchanged_run_is_byte_identical(self):
        feeds = {"a": {"incidents": [api("1")]}}
        self.run_inc(feeds)
        one = self.get("incidents.jsonl"), self.get("feed_state.json")
        self.run_inc(feeds, "2026-11-03T00:00:00Z")
        self.assertEqual(one, (self.get("incidents.jsonl"), self.get("feed_state.json")))

    def test_edit_is_logged(self):
        self.run_inc({"a": {"incidents": [api("1")]}})
        self.run_inc({"a": {"incidents": [api("1", name="edited")]}})
        self.assertEqual(json.loads(self.get("changes.jsonl"))["fields"], ["name"])

    def test_missing_known_host_is_kept(self):
        self.put("hosts.json", '[{"host": "b"}]')
        got = collect.keep_known([{"host": "a"}], os.path.join(self.d, "hosts.json"))
        self.assertEqual([h["host"] for h in got], ["a", "b"])

    def test_full_merge_keeps_marks_and_never_downgrades(self):
        old = {("a", "1"): {"host": "a", "id": "1", "source": "v2", "resolved_at": "x", "first_seen": "t"},
               ("a", "2"): {"host": "a", "id": "2", "source": "v2"}}
        rows, changes = collect.merge_full(
            old, [{"host": "a", "id": "1", "source": "history", "resolved_at": None}], "now")
        out = {r["id"]: r for r in rows}
        self.assertEqual((out["1"]["resolved_at"], out["1"]["first_seen"]), ("x", "t"))
        self.assertIn("2", out)
        self.assertEqual(changes, [])

    def test_full_merge_logs_edits(self):
        old = {("a", "1"): {"host": "a", "id": "1", "source": "v2", "name": "old", "first_seen": "t"}}
        rows, changes = collect.merge_full(old, [{"host": "a", "id": "1", "source": "v2", "name": "new"}], "now")
        self.assertEqual([c["fields"] for c in changes], [["name"]])
        self.assertEqual((rows[0]["name"], rows[0]["first_seen"], rows[0]["last_changed"]), ("new", "t", "now"))


H = "www.githubstatus.com"
COV = {H: {"from": "2026-11-01T00:00:00Z", "to": "2026-11-30T00:00:00Z"}}


def ask(start, end, incidents=(), about=None, cov=COV):
    return providers.verdict(H, report.parse_ts(start), report.parse_ts(end), about, incidents, cov)[0]


def row(**kw):
    return {"host": H, "id": "1", "name": "Delays", "created_at": "2026-11-10T10:00:00.000Z",
            "resolved_at": "2026-11-10T14:00:00.000Z", "components": ["Actions"], "updates": [], **kw}


class Verdict(unittest.TestCase):
    def test_published(self):
        self.assertEqual(ask("2026-11-10T11:00", "2026-11-10T12:00", [row()]), "INCIDENT OPEN")

    def test_not_published_inside_coverage(self):
        self.assertEqual(ask("2026-11-12T11:00", "2026-11-12T12:00", [row()]), "NOT IN FEED")

    def test_outside_coverage_is_no_data(self):
        self.assertEqual(ask("2026-10-30T11:00", "2026-10-30T12:00"), "NO DATA")
        self.assertEqual(ask("2026-11-29T23:00", "2026-11-29T23:30"), "NO DATA")
        self.assertEqual(ask("2026-11-12T11:00", "2026-11-12T12:00", cov={}), "NO DATA")

    def test_about_looks_at_components_and_updates(self):
        w = ("2026-11-10T11:00", "2026-11-10T12:00")
        self.assertEqual(ask(*w, [row()], "actions"), "MATCH")
        self.assertEqual(ask(*w, [row()], "copilot"), "NOT IN FEED")
        self.assertEqual(ask(*w, [row(updates=[{"body": "Copilot slow"}])], "copilot"), "MATCH")

    def test_still_open_incident_counts_later(self):
        r = row(resolved_at=None, status="investigating")
        self.assertEqual(ask("2026-11-20T11:00", "2026-11-20T12:00", [r]), "INCIDENT OPEN")

    def test_left_feed_while_open_ends_there(self):
        r = row(resolved_at=None, status="investigating", left_feed_at="2026-11-12T00:00:00Z")
        self.assertEqual(ask("2026-11-11T11:00", "2026-11-11T12:00", [r]), "INCIDENT OPEN")
        self.assertEqual(ask("2026-11-25T11:00", "2026-11-25T12:00", [r]), "NOT IN FEED")

    def test_coverage_edge_allows_for_long_incidents(self):
        three_days = row(created_at="2026-11-20T00:00:00Z", resolved_at="2026-11-23T00:00:00Z")
        self.assertEqual(ask("2026-11-03T11:00", "2026-11-03T12:00", [three_days]), "NO DATA")
        self.assertEqual(ask("2026-11-05T11:00", "2026-11-05T12:00", [three_days]), "NO DATA")
        self.assertEqual(ask("2026-11-09T11:00", "2026-11-09T12:00", [three_days]), "NOT IN FEED")

    def test_resolved_before_opened_is_swapped(self):
        r = row(created_at="2026-11-10T14:50:30Z", resolved_at="2026-11-10T14:07:00Z")
        self.assertEqual(report.span(r), (report.inc_ts("2026-11-10T14:07:00Z"), report.inc_ts("2026-11-10T14:50:30Z")))
        self.assertEqual(ask("2026-11-10T14:20", "2026-11-10T14:30", [r]), "INCIDENT OPEN")

    def test_other_service_ignored(self):
        self.assertEqual(ask("2026-11-10T11:00", "2026-11-10T12:00", [row(host="x")]), "NOT IN FEED")


class Coverage(unittest.TestCase):
    def res(self, prev, cur):
        return {"read": {H}, "previous": {H: prev}, "current": {H: cur},
                "rows": [row(id=i, created_at=f"2026-11-0{i}T00:00:00Z") for i in cur]}

    def test_overlap_extends(self):
        out = providers.update_coverage(dict(COV), self.res(["1", "2"], ["2", "3"]), "2026-12-01T00:00:00Z")
        self.assertEqual(out[H], {"from": "2026-11-01T00:00:00Z", "to": "2026-12-01T00:00:00Z"})

    def test_no_overlap_restarts(self):
        out = providers.update_coverage(dict(COV), self.res(["1"], ["4", "5"]), "2026-12-01T00:00:00Z")
        self.assertEqual(out[H]["from"], "2026-11-04T00:00:00Z")

    def test_unread_page_is_untouched(self):
        r = {"read": set(), "previous": {}, "current": {}, "rows": []}
        self.assertEqual(providers.update_coverage(dict(COV), r, "2026-12-01T00:00:00Z"), COV)


class Components(unittest.TestCase):
    def step(self, state, status):
        s = {"components": [{"id": "1", "name": "Admin", "status": status}]}
        return [(r["before"], r["after"]) for r in providers.component_changes(state, H, s, "t")]

    def test_only_changes_are_recorded(self):
        st = {}
        self.assertEqual(self.step(st, "operational"), [])
        self.assertEqual(self.step(st, "degraded_performance"), [("operational", "degraded_performance")])
        self.assertEqual(self.step(st, "degraded_performance"), [])
        self.assertEqual(self.step(st, "operational"), [("degraded_performance", "operational")])

    def test_already_broken_on_first_read_is_recorded(self):
        self.assertEqual(self.step({}, "major_outage"), [(None, "major_outage")])

    def test_failed_read_keeps_state(self):
        st = {H: {"1": "major_outage"}}
        self.assertEqual(providers.component_changes(st, H, None, "t"), [])
        self.assertEqual(st, {H: {"1": "major_outage"}})


class Query(unittest.TestCase):
    def test_since_is_utc(self):
        import query
        r = {"created_at": "2026-06-30T22:00:00.000-05:00"}
        self.assertGreaterEqual(report.span(r)[0], query.since_ts("2026-07"))
        self.assertEqual(query.utc(r)[:16], "2026-07-01T03:00")
        self.assertIsNone(query.since_ts("July"))


if __name__ == "__main__":
    unittest.main()


class HistoryTimestamps(unittest.TestCase):
    """history.json prints local time on some pages; it must land as real UTC."""

    def test_utc_kept(self):
        raw = "Sep <var data-var='date'>11</var>, <var data-var='time'>07:46</var> UTC"
        self.assertEqual(collect.parse_history_ts(raw, 2024), "2024-09-11T07:46:00Z")

    def test_trello_est_converted(self):
        raw = ("Dec <var data-var='date'>6</var>, <var data-var='time'>15:06</var> - "
               "<var data-var='time'>15:44</var> EST")
        self.assertEqual(collect.parse_history_ts(raw, 2016), "2016-12-06T20:06:00Z")

    def test_edt_crosses_midnight(self):
        raw = "Jul <var data-var='date'>31</var>, <var data-var='time'>22:30</var> EDT"
        self.assertEqual(collect.parse_history_ts(raw, 2019), "2019-08-01T02:30:00Z")

    def test_unknown_zone_is_none(self):
        self.assertIsNone(collect.parse_history_ts("Jan 2, 10:00 PST", 2020))


class HistoryVsApi(unittest.TestCase):
    """history.json times must match the v2 feed where both list an incident."""

    MONTHS = [{"year": 2026, "incidents": [
        {"code": "ky3rq11sgjts", "timestamp": "Nov <var data-var='date'>23</var>, "
         "<var data-var='time'>11:08</var> - <var data-var='time'>15:47</var> EST"},
        {"code": "only-in-history", "timestamp": "Nov 20, 09:00 EST"},
    ]}]

    def test_offset_feed_time_matches(self):
        api = [{"id": "ky3rq11sgjts", "created_at": "2026-11-23T11:08:23.403-05:00"}]
        self.assertEqual(collect.time_mismatches("t", api, self.MONTHS), (1, []))

    def test_wrong_zone_is_reported(self):
        # What the pre-fix parser stored: Eastern clock time labelled as UTC.
        api = [{"id": "ky3rq11sgjts", "created_at": "2026-11-23T11:08:23Z"}]
        checked, bad = collect.time_mismatches("t", api, self.MONTHS)
        self.assertEqual((checked, [b[0] for b in bad]), (1, ["ky3rq11sgjts"]))

    def test_unknown_zone_is_reported(self):
        months = [{"year": 2026, "incidents": [{"code": "x", "timestamp": "Nov 23, 11:08 PST"}]}]
        api = [{"id": "x", "created_at": "2026-11-23T19:08:00Z"}]
        self.assertEqual(len(collect.time_mismatches("t", api, months)[1]), 1)
