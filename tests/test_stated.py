"""The vendor's stated window against the times its page shows."""
import os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import stated  # noqa: E402


def inc(id="a", created="2026-12-01T10:00:00.000Z", resolved="2026-12-01T10:30:00.000Z",
        first=None, body="Between 09:00 and 11:00 UTC it failed."):
    return {"id": id, "name": "x", "created_at": created, "resolved_at": resolved,
            "updates": [{"at": resolved, "status": "resolved", "body": body},
                        {"at": first or created, "status": "investigating", "body": "Looking."}]}


def row(id="a", start="2026-12-01T09:00Z", end="2026-12-01T11:00Z", **kw):
    return dict({"id": id, "start": start, "end": end}, **kw)


class Compare(unittest.TestCase):
    def test_stated_and_shown_lengths(self):
        c = stated.compare(row(), inc())
        self.assertEqual((c["late"], c["stated"], c["shown"], c["after_end"]), (60, 120, 30, False))

    def test_late_uses_first_update_not_the_time_shown(self):
        c = stated.compare(row(), inc(first="2026-12-01T12:00:00.000Z", resolved="2026-12-01T12:00:00.000Z"))
        self.assertEqual(c["late"], 180)
        self.assertTrue(c["after_end"])

    def test_posted_already_closed_has_no_shown_length(self):
        c = stated.compare(row(), inc(resolved="2026-12-01T10:00:00.000Z"))
        self.assertIsNone(c["shown"])

    def test_no_stated_window(self):
        c = stated.compare(row(start=None, end=None), inc())
        self.assertIsNone(c["late"])
        self.assertIsNone(c["stated"])


class Totals(unittest.TestCase):
    def test_duplicate_and_week_long_windows_are_left_out(self):
        rows = [row(), row(same_as="a"), row(start="2026-11-01T09:00Z")]
        t = stated.totals([(r, stated.compare(r, inc())) for r in rows])
        self.assertEqual((t["outages"], t["stated_hours"], t["shown_hours"]), (1, 2.0, 0.5))

    def test_duplicate_posted_earlier_sets_the_lateness(self):
        a = (row(), stated.compare(row(), inc(first="2026-12-01T10:00:00.000Z")))
        b = (row("b", same_as="a"), stated.compare(row(), inc(first="2026-12-01T09:20:00.000Z")))
        self.assertEqual(stated.totals([a, b])["late_median"], 20)


class Problems(unittest.TestCase):
    def test_quote_left_only_in_another_incident_is_reported(self):
        q = "Between 09:00 and 11:00 UTC it failed."
        incs = [inc(body="Between 08:00 and 11:00 UTC it failed."), inc(id="b")]
        self.assertEqual(len(stated.problems([row(quote=q), row("b", quote=q)], incs)), 1)
        self.assertEqual(stated.problems([row(quote=q, quote_in="b"), row("b", quote=q)], incs), [])

    def test_new_incident_and_changed_quote_are_reported(self):
        out = stated.problems([row(quote="Between 08:00 and 11:00 UTC it failed.")], [inc(), inc(id="b")])
        self.assertEqual([x.split()[0] for x in out], ["b", "a"])

    def test_quote_with_markup_in_the_record_still_matches(self):
        r = row(quote="Between 09:00 and 11:00 UTC it failed.")
        self.assertEqual(stated.problems([r], [inc(body="Between 09:00 and<br />11:00 UTC it failed.")]), [])


if __name__ == "__main__":
    unittest.main()
