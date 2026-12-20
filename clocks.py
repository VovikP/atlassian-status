#!/usr/bin/env python3
"""Three times for one outage: who wrote about it, and when.

  python clocks.py                                  # Atlassian, this year
  python clocks.py --platform github --since 2026-10-13
  python clocks.py --to-label                       # candidates without two verdicts
  python clocks.py --backdated                      # entries written long after the time they show

  1. dependent   a service built on the platform wrote that it was failing
  2. shown       the time the platform's page displays
  3. written     when the platform's first surviving update was written

A candidate is a dependent's entry (dependents.py) written while nothing
matching was declared. It is only a candidate: the author may be describing
their own bug. Two people or models read each one without seeing the other's
answer and write a verdict to dependents/labels.jsonl:

  first        the platform's failure, declared later (give the incident in "event")
  undeclared   blamed on the platform, and no declaration of it was found
  declared     the platform had already declared it
  own          the author's own fault, or somebody else's
  unclear      the text does not say enough

Only candidates where both verdicts agree are counted as confirmed. Even then
"undeclared" means "not found in this record", not "hidden".

Entries written while some other incident was open ("during") are not read, so
real cases among them are missed. The confirmed numbers are a lower bound.
"""
import argparse, json, os, sys
from collections import Counter, defaultdict
from datetime import timedelta

import dependents
import lag
import providers
import report

HERE = os.path.dirname(os.path.abspath(__file__))
LABELS = os.path.join(dependents.OUT, "labels.jsonl")
VERDICTS = ("first", "undeclared", "declared", "own", "unclear")
AHEAD = timedelta(hours=3)        # how far ahead of a declaration still counts as a candidate pair
SAME = timedelta(minutes=15)      # copies of one event on several pages
BACKDATED = timedelta(minutes=10)
UNKNOWN_END = timedelta(hours=6)


def events(rows):
    """Join copies of one incident posted on DIFFERENT pages. Maintenance is skipped."""
    out = []
    for r in sorted((r for r in rows if r.get("impact") != "maintenance" and r.get("created_at")),
                    key=lag.published):
        written, shown = lag.published(r), report.inc_ts(r["created_at"])
        end = report.inc_ts(r["resolved_at"]) if r.get("resolved_at") else written + UNKNOWN_END
        key, name = f"{r['host']}/{r['id']}", " ".join((r["name"] or "").lower().split())
        twin = next((e for e in reversed(out[-20:])
                     if " ".join((e["name"] or "").lower().split()) == name
                     and written - e["written"] <= SAME
                     and not any(k.startswith(r["host"] + "/") for k in e["keys"])), None)
        if twin:
            twin["keys"].append(key)
            twin["shown"], twin["end"] = min(twin["shown"], shown), max(twin["end"], end)
        else:
            out.append({"keys": [key], "name": r["name"], "impact": r.get("impact"),
                        "written": written, "shown": shown, "end": end})
    return out


def place(entry, evs, covered_from, covered_to=None):
    """Where a dependent's entry falls: (status, event or None).

    before    an event was declared within AHEAD after it
    during    it was written while a declared event was open
    none      neither
    no data   our record of the platform does not cover that time
    """
    t = report.inc_ts(entry["written_at"])
    if (covered_from and t < covered_from) or (covered_to and t > covered_to):
        return "no data", None
    later = [e for e in evs if t < e["written"] <= t + AHEAD]
    if later:
        return "before", later[0]
    openings = [e for e in evs if e["written"] <= t <= e["end"]]
    if openings:
        return "during", openings[-1]
    return "none", None


def load_platform(platform):
    """(incidents, start of coverage, end of coverage) for a platform."""
    if platform == "atlassian":
        # The same job reads Atlassian and then the other services, so their
        # last reading is also the last time Atlassian was looked at.
        ends = [report.inc_ts(c["to"]) for c in providers.load_coverage().values()]
        return report.load_jsonl(os.path.join(HERE, "incidents.jsonl")), None, max(ends, default=None)
    host = providers.SERVICES[platform]
    rows = [r for r in report.load_jsonl(os.path.join(providers.OUT, "incidents.jsonl")) if r["host"] == host]
    cov = providers.load_coverage().get(host)
    return (rows, report.inc_ts(cov["from"]), report.inc_ts(cov["to"])) if cov else (rows, None, None)


def verdicts(labels, evs=()):
    """(host, id) -> the agreed verdict and event, "disagree", or missing if fewer than two readers.

    Readers may point at different copies of one event; evs lets those agree.
    """
    same = {k: e["keys"][0] for e in evs for k in e["keys"]}
    by = defaultdict(dict)
    for l in labels:
        if l["verdict"] not in VERDICTS:
            raise ValueError(f"unknown verdict {l['verdict']!r} for {l['host']}/{l['id']}")
        if l["verdict"] == "first" and not l.get("event"):
            raise ValueError(f"\"first\" needs an event: {l['host']}/{l['id']}")
        by[(l["host"], l["id"])][l["by"]] = l
    out = {}
    for key, readers in by.items():
        if len(readers) < 2:
            continue
        pairs = {(l["verdict"], same.get(l["event"], l["event"]) if l["verdict"] == "first" else None)
                 for l in readers.values()}
        out[key] = pairs.pop() if len(pairs) == 1 else ("disagree", None)
    return out


def lead(entry, agreed, evs):
    """Time between a confirmed "first" entry and the declaration it was linked to."""
    event = next((e for e in evs if agreed[1] in e["keys"]), None)
    return (event["written"] - report.inc_ts(entry["written_at"]), event) if event else (None, None)


def backdated(rows):
    """Incidents whose first update was written more than BACKDATED after the time shown."""
    known = [(r, report.written_at(r)) for r in rows if r.get("impact") != "maintenance"]
    known = [(r, w) for r, w in known if w]
    return [(r, w) for r, w in known if w - report.inc_ts(r["created_at"]) > BACKDATED], len(known)


def cmd_backdated():
    rows = report.load_jsonl(os.path.join(HERE, "incidents.jsonl")) \
        + report.load_jsonl(os.path.join(providers.OUT, "incidents.jsonl"))
    late, n = backdated(rows)
    total = Counter(r["host"] for r in rows if r.get("impact") != "maintenance" and report.written_at(r))
    print(f"{len(late)} of {n} incidents with known writing times were written more than "
          f"{int(BACKDATED.total_seconds() // 60)} minutes after the time they show\n")
    for host, k in Counter(r["host"] for r, _ in late).most_common():
        print(f"  {k:3d} of {total[host]:3d}  {host}")
    print("\nWriting up a short problem after it ended is normal. The point is only that\n"
          "the time on the page is then not the time customers were told.")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--platform", choices=sorted(dependents.PLATFORMS), default="atlassian")
    ap.add_argument("--since", default="2026-01-01")
    ap.add_argument("--to-label", action="store_true")
    ap.add_argument("--backdated", action="store_true")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if a.backdated:
        return cmd_backdated()

    since = report.inc_ts(a.since)
    rows, covered_from, covered_to = load_platform(a.platform)
    evs = events(rows)
    entries = [e for e in report.load_jsonl(os.path.join(dependents.OUT, "reports.jsonl"))
               if a.platform in e["platforms"] and report.inc_ts(e["written_at"]) >= since]
    placed = [(e, *place(e, evs, covered_from, covered_to)) for e in entries]
    agreed = verdicts(report.load_jsonl(LABELS), evs)
    candidates = [p for p in placed if p[1] in ("before", "none")]

    if a.to_label:
        for e, status, near in candidates:
            if (e["host"], e["id"]) not in agreed:
                print(json.dumps({"host": e["host"], "id": e["id"], "page": e["page"], "title": e["title"],
                                  "written_at": e["written_at"], "first_text": e["first_text"], "link": e["link"],
                                  "next_event": near and {"event": near["keys"][0], "name": near["name"],
                                                          "written_at": report.iso(near["written"])}},
                                 ensure_ascii=False))
        return

    n_events = sum(e["written"] >= since for e in evs)
    print(f"{a.platform} since {a.since}: {n_events} declared events, {len(entries)} mentions by dependents")
    print("  " + ", ".join(f"{k} {v}" for k, v in Counter(s for _, s, _ in placed).items()))
    got = Counter(agreed[(e["host"], e["id"])][0] for e, _, _ in candidates if (e["host"], e["id"]) in agreed)
    print(f"  candidates {len(candidates)}, read twice {sum(got.values())}: "
          + (", ".join(f"{k} {v}" for k, v in got.most_common()) or "none yet"))
    print("\nWrote first (both readers agree)")
    for e, _, _ in candidates:
        v = agreed.get((e["host"], e["id"]))
        if v and v[0] == "first":
            ahead, event = lead(e, v, evs)
            if event and ahead > timedelta(0):
                print(f"  {e['written_at']}  {e['page']}: {e['title']}\n"
                      f"      {lag.fmt_lag(ahead)} before \"{event['name']}\"  {e['link'] or ''}")
    print("\nBlamed on the platform, no declaration found (both readers agree)")
    for e, _, _ in candidates:
        if agreed.get((e["host"], e["id"]), ("",))[0] == "undeclared":
            print(f"  {e['written_at']}  {e['page']}: {e['title']}  {e['link'] or ''}")


if __name__ == "__main__":
    main()
