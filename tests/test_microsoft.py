"""Microsoft's status keeps no history: only changes we saw are the record."""
import os, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import microsoft  # noqa: E402

OK = {"ServiceDisplayName": "Outlook.com", "ServiceWorkloadName": "Exchange", "Status": "Operational",
      "Title": "", "Message": "", "AuthoredDateTime": "0001-01-01T00:00:00+00:00"}
RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>Azure Status</title>{}</channel></rss>"""
ITEM = "<item><guid>abc</guid><title>Azure Front Door - Mitigated</title><link>https://x</link>" \
       "<description>&lt;p&gt;Starting at 14:00 UTC&lt;/p&gt;</description><pubDate>Wed, 16 Dec 2026 14:10:00 Z</pubDate></item>"


def step(state, source, current):
    return [(r["key"], r["before"] and r["before"]["status"], r["status"])
            for r in microsoft.changes(state, source, current, "t")]


class Parse(unittest.TestCase):
    def test_list_and_single_post(self):
        self.assertEqual(list(microsoft.posts("m365-consumer", [OK])), ["m365-consumer:Exchange"])
        one = microsoft.posts("azure", {"Status": "Available", "Message": "<div>No issues&nbsp;now</div>"})
        self.assertEqual(one["azure:azure"]["message"], "No issues now")

    def test_failed_or_odd_read_is_none(self):
        for bad in (None, [], "m is not a valid service name.", [{"Title": "no status"}]):
            self.assertIsNone(microsoft.posts("x", bad))

    def test_rss_empty_channel_means_no_incident(self):
        self.assertEqual(microsoft.rss_items(RSS.format("")), {})
        self.assertIsNone(microsoft.rss_items("<html>error"))
        self.assertIsNone(microsoft.rss_items(None))

    def test_rss_item(self):
        it = microsoft.rss_items(RSS.format(ITEM))["azure-rss:abc"]
        self.assertEqual((it["title"], it["message"]), ("Azure Front Door - Mitigated", "Starting at 14:00 UTC"))
        self.assertEqual(it["authored_at"], "Wed, 16 Dec 2026 14:10:00 Z")


class Changes(unittest.TestCase):
    def test_only_changes_are_recorded(self):
        st, src = {}, "m365-consumer"
        bad = dict(OK, Status="ServiceDegradation", Title="Users can't send mail")
        self.assertEqual(step(st, src, microsoft.posts(src, [OK])), [("m365-consumer:Exchange", None, "Operational")])
        self.assertEqual(step(st, src, microsoft.posts(src, [OK])), [])
        self.assertEqual(step(st, src, microsoft.posts(src, [bad])),
                         [("m365-consumer:Exchange", "Operational", "ServiceDegradation")])
        self.assertEqual(step(st, src, microsoft.posts(src, [bad])), [])

    def test_failed_read_keeps_state(self):
        st = {"azure": {"azure:azure": {"status": "Degraded"}}}
        self.assertEqual(step(st, "azure", None), [])
        self.assertEqual(st["azure"]["azure:azure"]["status"], "Degraded")

    def test_incident_leaving_rss_is_recorded(self):
        st = {}
        step(st, "azure-rss", microsoft.rss_items(RSS.format(ITEM)))
        self.assertEqual(step(st, "azure-rss", microsoft.rss_items(RSS.format(""))),
                         [("azure-rss:abc", "active", "gone")])


class Run(unittest.TestCase):
    def test_partial_failure_writes_what_was_read(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(microsoft, "OUT", d), \
                mock.patch("builtins.print"), \
                mock.patch.object(microsoft.collect, "fetch", lambda u: [OK] if "Consumer" in u else None), \
                mock.patch.object(microsoft, "fetch_text", lambda u: RSS.format("")):
            self.assertEqual(microsoft.run("t"), 3)
            with open(os.path.join(d, microsoft.LOG), encoding="utf-8") as fh:
                self.assertEqual(len(fh.readlines()), 1)


if __name__ == "__main__":
    unittest.main()
