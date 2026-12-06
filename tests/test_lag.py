"""Lag between the first public sign of trouble and the declared incident."""
import os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import lag  # noqa: E402

SEEN = "2026-11-23T14:25:00Z"


def inc(host, created, started=None, name="Authentication service degraded."):
    return {"host": host, "name": name, "created_at": created,
            "started_at": started or created, "resolved_at": None, "updates": []}


def case(**kw):
    c = {"date": "2026-11-23", "service": "Atlassian", "first_seen": SEEN, "source": "https://x"}
    c.update(kw)
    return c


class Lag(unittest.TestCase):
    def test_lag_uses_publish_time_not_backdated_start(self):
        # started_at backdated to before first_seen would show no delay at all
        rows = [inc("confluence.status.atlassian.com", "2026-11-23T15:19:45.000Z",
                    started="2026-11-23T14:00:00.000Z")]
        (page, found, verdict), = lag.rows_for(case(atlassian=["confluence"]), rows, [], {}, None)
        self.assertIs(found, rows[0])
        self.assertEqual(verdict, "54 min")

    def test_earliest_incident_in_window_wins(self):
        rows = [inc("developer.status.atlassian.com", "2026-11-23T18:00:00.000Z"),
                inc("developer.status.atlassian.com", "2026-11-23T16:08:23.000Z")]
        (_, found, verdict), = lag.rows_for(case(atlassian=["developer"]), rows, [], {}, None)
        self.assertEqual(found["created_at"], "2026-11-23T16:08:23.000Z")
        self.assertEqual(verdict, "1 h 43 min")

    def test_other_page_and_outside_window_ignored(self):
        rows = [inc("jira-software.status.atlassian.com", "2026-11-23T15:00:00.000Z"),
                inc("confluence.status.atlassian.com", "2026-11-26T15:00:00.000Z")]
        last = lag.report.inc_ts("2026-12-06T00:00:00Z")
        (_, found, verdict), = lag.rows_for(case(atlassian=["confluence"]), rows, [], {}, last)
        self.assertIsNone(found)
        self.assertEqual(verdict, "not declared within 48 h")

    def test_recent_case_is_no_data_not_silence(self):
        (_, found, verdict), = lag.rows_for(case(atlassian=["confluence"]), [], [], {},
                                            lag.report.inc_ts("2026-11-24T00:00:00Z"))
        self.assertEqual(verdict, "no data yet")

    def test_about_filters_unrelated_incident(self):
        rows = [inc("www.githubstatus.com", "2026-11-23T15:00:00.000Z", name="Copilot degraded"),
                inc("www.githubstatus.com", "2026-11-23T16:00:00.000Z", name="Release downloads failing")]
        c = case(provider="github", about="release")
        (_, found, verdict), = lag.rows_for(c, [], rows, {}, None)
        self.assertEqual(found["name"], "Release downloads failing")
        self.assertEqual(verdict, "1 h 35 min")

    def test_provider_without_coverage_is_no_data(self):
        (_, found, verdict), = lag.rows_for(case(provider="github"), [], [], {}, None)
        self.assertEqual(verdict, "no data")

    def test_provider_covered_and_empty_is_not_declared(self):
        cov = {"www.githubstatus.com": {"from": "2026-11-01T00:00:00Z", "to": "2026-12-01T00:00:00Z"}}
        (_, found, verdict), = lag.rows_for(case(provider="github"), [], [], cov, None)
        self.assertEqual(verdict, "not declared within 48 h")

    def test_fmt_lag(self):
        self.assertEqual(lag.fmt_lag(lag.timedelta(minutes=959)), "15 h 59 min")
        self.assertEqual(lag.fmt_lag(lag.timedelta(minutes=-30)), "-30 min")


if __name__ == "__main__":
    unittest.main()
