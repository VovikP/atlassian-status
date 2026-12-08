"""Regenerates test/parity.json from the Python reference (providers.verdict).
Run from anywhere:  python forge-jsm/test/gen_parity.py
The JS tests read the JSON and need no Python."""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, ROOT)
import providers, report  # noqa: E402

H = "www.githubstatus.com"
def inc(id, created, resolved=None, status="resolved", started=None, left=None, name="Degraded", host=H, **kw):
    r = {"host": host, "id": id, "name": name, "status": status, "created_at": created,
         "started_at": started, "resolved_at": resolved, "left_feed_at": left, "shortlink": "https://stspg.io/" + id}
    r.update(kw)
    return {k: v for k, v in r.items() if v is not None}

COV = {H: {"from": "2026-01-01T00:00:00Z", "to": "2026-12-08T00:00:00Z"}}
LONG = inc("long", "2026-03-01T00:00:00.000Z", "2026-03-20T00:00:00.000Z")  # 19 days -> margin capped 14
cases = [
  ("overlap -> INCIDENT OPEN", "2026-11-20T10:00", "2026-11-20T10:00", None,
   [inc("a", "2026-11-20T09:00:00.000Z", "2026-11-20T11:00:00.000Z")], COV),
  ("incident created exactly LAG after end", "2026-11-20T10:00", "2026-11-20T10:00", None,
   [inc("a", "2026-11-20T12:00:00.000Z", "2026-11-20T13:00:00.000Z")], COV),
  ("incident created 1s after LAG", "2026-11-20T10:00", "2026-11-20T10:00", None,
   [inc("a", "2026-11-20T12:00:01.000Z", "2026-11-20T13:00:00.000Z")], COV),
  ("resolved exactly LAG before start", "2026-11-20T10:00", "2026-11-20T10:00", None,
   [inc("a", "2026-11-20T06:00:00.000Z", "2026-11-20T08:00:00.000Z")], COV),
  ("resolved 1s before lo", "2026-11-20T10:00", "2026-11-20T10:00", None,
   [inc("a", "2026-11-20T06:00:00.000Z", "2026-11-20T07:59:59.000Z")], COV),
  ("about matches name -> MATCH", "2026-11-20T10:00", "2026-11-20T11:00", "actions",
   [inc("a", "2026-11-20T09:00:00.000Z", "2026-11-20T11:00:00.000Z", name="Actions delayed")], COV),
  ("about matches update body only", "2026-11-20T10:00", "2026-11-20T11:00", "ACTIONS",
   [inc("a", "2026-11-20T09:00:00.000Z", "2026-11-20T11:00:00.000Z", updates=[{"body": "GitHub Actions queue"}])], COV),
  ("about not mentioned -> NOT IN FEED", "2026-11-20T10:00", "2026-11-20T11:00", "actions",
   [inc("a", "2026-11-20T09:00:00.000Z", "2026-11-20T11:00:00.000Z", name="Webhooks")], COV),
  ("other host ignored -> NOT IN FEED", "2026-11-20T10:00", "2026-11-20T10:00", None,
   [inc("a", "2026-11-20T09:00:00.000Z", "2026-11-20T11:00:00.000Z", host="status.openai.com")], COV),
  ("open incident, no resolved_at, ends at cov.to", "2026-12-01T10:00", "2026-12-01T10:00", None,
   [inc("a", "2026-11-20T09:00:00.000Z", status="investigating")], COV),
  ("open incident left_feed_at before window", "2026-12-01T10:00", "2026-12-01T10:00", None,
   [inc("a", "2026-11-20T09:00:00.000Z", status="monitoring", left="2026-11-21T00:00:00Z")], COV),
  ("postmortem status without resolved_at: end = opened", "2026-11-25T10:00", "2026-11-25T10:00", None,
   [inc("a", "2026-11-20T09:00:00.000Z", status="postmortem")], COV),
  ("started_at earlier than created_at", "2026-11-20T04:00", "2026-11-20T04:00", None,
   [inc("a", "2026-11-20T09:00:00.000Z", "2026-11-20T11:00:00.000Z", started="2026-11-20T03:00:00.000Z")], COV),
  ("resolved before opened is swapped", "2026-11-20T10:00", "2026-11-20T10:00", None,
   [inc("a", "2026-11-20T11:00:00.000Z", "2026-11-20T09:00:00.000Z")], COV),
  ("offset timestamps (-04:00)", "2026-11-20T10:00", "2026-11-20T10:00", None,
   [inc("a", "2026-11-20T05:00:00.000-04:00", "2026-11-20T07:30:00.000-04:00")], COV),
  ("empty feed inside coverage -> NOT IN FEED", "2026-11-20T10:00", "2026-11-20T10:00", None, [], COV),
  ("host not in coverage -> NO DATA", "2026-11-20T10:00", "2026-11-20T10:00", None, [], {}),
  ("before coverage start -> NO DATA", "2026-01-03T10:00", "2026-01-03T10:00", None, [], COV),
  ("lo == from+7d boundary -> NOT IN FEED", "2026-01-08T02:00", "2026-01-08T02:00", None, [], COV),
  ("lo 1s before from+7d -> NO DATA", "2026-01-08T01:59:59", "2026-01-08T01:59:59", None, [], COV),
  ("margin grows to 14d with a long incident", "2026-03-30T10:00", "2026-03-30T10:00", None,
   [inc("x", "2026-06-01T00:00:00.000Z", "2026-06-01T01:00:00.000Z")] + [LONG],
   {H: {"from": "2026-03-20T00:00:00Z", "to": "2026-12-08T00:00:00Z"}}),
  ("margin 14d: past it -> NOT IN FEED", "2026-04-04T00:00", "2026-04-04T00:00", None, [LONG],
   {H: {"from": "2026-03-20T00:00:00Z", "to": "2026-12-08T00:00:00Z"}}),
  ("after last collection -> NO DATA", "2026-12-08T00:00", "2026-12-08T00:00", None, [], COV),
  ("hi == last boundary -> NOT IN FEED", "2026-12-07T22:00", "2026-12-07T22:00", None, [], COV),
  ("hi 1s after last -> NO DATA", "2026-12-07T22:00:01", "2026-12-07T22:00:01", None, [], COV),
  ("multi-hour window, several incidents", "2026-11-20T10:00", "2026-11-20T14:00", None,
   [inc("a", "2026-11-20T09:00:00.000Z", "2026-11-20T09:30:00.000Z"),
    inc("b", "2026-11-20T15:30:00.000Z", "2026-11-20T16:00:00.000Z"),
    inc("c", "2026-11-20T16:30:00.000Z", "2026-11-20T17:00:00.000Z")], COV),
]
out = []
for name, s, e, about, incs, cov in cases:
    a, found, why = providers.verdict(H, report.parse_ts(s), report.parse_ts(e), about, incs, cov)
    out.append({"name": name, "host": H, "start": report.iso(report.parse_ts(s)), "end": report.iso(report.parse_ts(e)),
                "about": about, "incidents": incs, "cov": cov,
                "expected": {"answer": a, "ids": [i["id"] for i in found], "reason": why}})
with open(os.path.join(HERE, "parity.json"), "w", encoding="utf-8", newline="\n") as f:
    json.dump(out, f, indent=1, ensure_ascii=False)
print(len(out), "cases;", sorted({c["expected"]["answer"] for c in out}))
