"""Three times for one outage: dependents, shown time, writing time."""
import os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import clocks, dependents, lag, report  # noqa: E401,E402


def inc(id="a", name="Authentication degraded", shown="2026-11-23T15:19:00Z", written=None,
        resolved="2026-11-23T20:00:00Z", host="jira-software.status.atlassian.com", impact="major"):
    ups = [{"at": w, "status": "x", "body": "b"} for w in ([written] if written else [])]
    return {"host": host, "id": id, "name": name, "impact": impact, "created_at": shown,
            "started_at": shown, "resolved_at": resolved, "updates": ups}


def raw(body="Jira returns errors", created="2026-11-23T14:22:00Z", at="2026-11-23T14:21:00Z", **kw):
    return dict({"id": "x1", "name": "Issues", "impact": "minor", "created_at": created, "shortlink": "https://s",
                 "incident_updates": [{"created_at": "2026-11-23T16:00:00Z", "body": "Cause: GitHub"},
                                      {"created_at": at, "body": body}]}, **kw)


class WrittenAt(unittest.TestCase):
    def test_backdated_entry_uses_the_writing_time(self):
        self.assertEqual(report.iso(report.written_at(inc(written="2026-11-23T18:07:45Z"))), "2026-11-23T18:07:45Z")

    def test_no_updates_is_unknown_not_shown_time(self):
        self.assertIsNone(report.written_at(inc()))

    def test_lag_prefers_writing_time_and_falls_back(self):
        self.assertEqual(report.iso(lag.published(inc(written="2026-11-23T18:07:45Z"))), "2026-11-23T18:07:45Z")
        self.assertEqual(report.iso(lag.published(inc())), "2026-11-23T15:19:00Z")

    def test_backdated_counts_only_known_times(self):
        rows = [inc("a", written="2026-11-23T18:07:00Z"), inc("b", written="2026-11-23T15:20:00Z"), inc("c")]
        late, known = clocks.backdated(rows)
        self.assertEqual(([r["id"] for r, _ in late], known), (["a"], 2))


class Entry(unittest.TestCase):
    def test_only_the_first_update_decides(self):
        e = dependents.entry("h", "P", raw(), "now")
        self.assertEqual(e["platforms"], ["atlassian"])       # GitHub is named only later
        self.assertEqual(e["written_at"], "2026-11-23T14:21:00Z")

    def test_a_draft_counts_from_when_it_was_published(self):
        # incident.io, 23 Nov 2026: drafted 14:21:27, published 14:22:53
        ups = [{"created_at": "2026-11-23T14:21:27Z", "display_at": "2026-11-23T14:22:53Z", "body": "Jira errors"},
               {"created_at": "2026-11-23T21:08:16Z", "display_at": "2026-11-23T21:25:38Z", "body": "Resolved"}]
        self.assertEqual(dependents.entry("h", "P", raw(incident_updates=ups), "n")["written_at"], "2026-11-23T14:22:53Z")

    def test_a_backdated_display_time_is_ignored(self):
        ups = [{"created_at": "2026-04-15T15:21:37Z", "display_at": "2019-07-02T14:14:13Z", "body": "Jira errors"}]
        self.assertEqual(dependents.entry("h", "P", raw(incident_updates=ups), "n")["written_at"], "2026-04-15T15:21:37Z")

    def test_platform_only_in_title_is_not_enough(self):
        self.assertIsNone(dependents.entry("h", "P", raw("We are investigating", name="Jira errors"), "now"))

    def test_maintenance_and_empty_are_skipped(self):
        self.assertIsNone(dependents.entry("h", "P", raw(impact="maintenance"), "now"))
        self.assertIsNone(dependents.entry("h", "P", raw(incident_updates=[]), "now"))

    def test_html_is_stripped_and_words_are_whole(self):
        self.assertEqual(dependents.platforms_in("jirafication"), [])
        self.assertEqual(dependents.entry("h", "P", raw("<b>Bitbucket</b> down"), "n")["first_text"], "Bitbucket down")

    def test_hostile_text_is_flattened_and_bad_links_dropped(self):
        e = dependents.entry("h", "\x1b]0;x\x07P", raw("Jira &amp; <i>GitHub</i>\x1b[31m", name="T" * 900,
                                                      shortlink="javascript:alert(1)"), "n")
        self.assertEqual((e["first_text"], len(e["title"]), e["link"]), ("Jira & GitHub [31m", 200, None))
        self.assertNotIn("\x1b", e["page"])

    def test_one_malformed_incident_does_not_stop_the_rest(self):
        bad = [raw(incident_updates=[{"created_at": "garbage", "body": "Jira"}]), raw(created_at=5),
               raw(incident_updates=[{"created_at": "2026-01-01T00:00:00Z", "body": ["Jira"]}]), "text"]
        rows, skipped = dependents.entries("h", None, bad + [raw()], "n")
        self.assertEqual((len(rows), rows[0]["page"]), (1, "h"))
        self.assertGreaterEqual(skipped, 2)

    def test_stored_file_is_not_ignored_by_git(self):
        with open(os.path.join(HERE, "..", ".gitignore"), encoding="utf-8") as fh:
            self.assertNotIn("reports.jsonl", fh.read().split())

    def test_merge_never_rewrites_a_stored_row(self):
        old = dependents.entry("h", "P", raw(), "first run")
        new = dependents.entry("h", "P", raw("Jira, edited"), "second run")
        rows, added = dependents.merge([old], [new])
        self.assertEqual((rows, added), ([old], 0))


class Place(unittest.TestCase):
    def setUp(self):
        self.evs = clocks.events([inc("a", written="2026-11-23T15:19:00Z"),
                                  inc("b", written="2026-11-23T15:20:00Z", host="rovo.status.atlassian.com"),
                                  inc("m", name="M", written="2026-11-23T14:30:00Z", impact="maintenance")])

    def at(self, t, cov=None):
        return clocks.place({"written_at": t}, self.evs, cov)[0]

    def test_copies_on_several_pages_are_one_event(self):
        self.assertEqual([len(e["keys"]) for e in self.evs], [2])

    def test_same_name_hours_later_is_another_event(self):
        evs = clocks.events([inc("a", written="2026-11-23T15:00:00Z"), inc("b", written="2026-11-23T18:00:00Z")])
        self.assertEqual(len(evs), 2)

    def test_same_page_repeats_stay_separate_and_spelling_does_not_split(self):
        j, r = "jira-software.status.atlassian.com", "rovo.status.atlassian.com"
        evs = clocks.events([inc("a", written="2026-11-23T10:00:00Z", host=j), inc("b", written="2026-11-23T10:10:00Z", host=j),
                             inc("c", name="authentication  degraded ", written="2026-11-23T10:11:00Z", host=r)])
        self.assertEqual(sorted(len(e["keys"]) for e in evs), [1, 2])

    def test_after_our_last_reading_is_no_data(self):
        end = report.inc_ts("2026-11-24T00:00:00Z")
        self.assertEqual(clocks.place({"written_at": "2026-11-25T00:00:00Z"}, self.evs, None, end)[0], "no data")

    def test_before_during_none_and_no_data(self):
        self.assertEqual(self.at("2026-11-23T14:21:00Z"), "before")
        self.assertEqual(self.at("2026-11-23T16:00:00Z"), "during")
        self.assertEqual(self.at("2026-11-23T12:00:00Z"), "none")
        self.assertEqual(self.at("2026-11-23T14:21:00Z", report.inc_ts("2026-12-01T00:00:00Z")), "no data")


class Verdicts(unittest.TestCase):
    def label(self, by, verdict, event=None):
        return {"host": "h", "id": "x", "by": by, "verdict": verdict, "event": event}

    def test_one_reader_is_not_enough(self):
        self.assertEqual(clocks.verdicts([self.label("a", "own")]), {})
        self.assertEqual(clocks.verdicts([self.label("a", "own"), self.label("a", "own")]), {})

    def test_agreement_and_disagreement(self):
        same = clocks.verdicts([self.label("a", "first", "p/1"), self.label("b", "first", "p/1")])
        self.assertEqual(same[("h", "x")], ("first", "p/1"))
        for other in (self.label("b", "first", "p/2"), self.label("b", "own")):
            got = clocks.verdicts([self.label("a", "first", "p/1"), other])
            self.assertEqual(got[("h", "x")][0], "disagree")

    def test_copies_of_one_event_count_as_the_same_answer(self):
        evs = [{"keys": ["p/1", "q/1"]}]
        got = clocks.verdicts([self.label("a", "first", "p/1"), self.label("b", "first", "q/1")], evs)
        self.assertEqual(got[("h", "x")], ("first", "p/1"))

    def test_first_without_an_event_is_an_error(self):
        with self.assertRaises(ValueError):
            clocks.verdicts([self.label("a", "first")])

    def test_typo_in_a_verdict_is_an_error(self):
        with self.assertRaises(ValueError):
            clocks.verdicts([self.label("a", "frist")])


if __name__ == "__main__":
    unittest.main()
