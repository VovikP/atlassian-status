#!/usr/bin/env python3
"""How long after the first public sign of trouble a status page declared it.

  python lag.py                    # table for every case in cases.jsonl
  python lag.py --markdown         # the same, as a Markdown table

Each line of cases.jsonl is one case someone can check:

  {"date": "2026-11-23", "service": "Atlassian", "first_seen": "2026-11-23T14:25:00Z",
   "source": "https://...", "atlassian": ["confluence", "developer"], "about": "auth"}

  first_seen  when the trouble was first visible in public, with a link in source
  atlassian   Atlassian status pages to look at (prefixes, as in report.py)
  provider    or one service from providers.py, e.g. "github"
  about       optional word the incident must mention

"Declared" is the moment the first update was written (report.written_at). Where
a row has no updates it is created_at. Never started_at, and not created_at when
we know better: both can be set by hand to an earlier time, which would hide the
very delay this measures. An incident counts if it was published from
two hours before first_seen to 48 hours after it.

What a row cannot tell you: that the incident found is the same failure. It is
the first one on that page, mentioning the word, in the window. Read it.
"""
import argparse, json, os, sys
from datetime import timedelta

import providers
import report

HERE = os.path.dirname(os.path.abspath(__file__))
BEFORE = timedelta(hours=2)
AFTER = timedelta(hours=48)


def published(inc):
    return report.written_at(inc) or report.inc_ts(inc["created_at"])


def first_declared(rows, first_seen, about, host_ok):
    """The earliest incident published in the window on an accepted host."""
    lo, hi = first_seen - BEFORE, first_seen + AFTER
    hits = [r for r in rows
            if r.get("created_at") and host_ok(r["host"])
            and lo <= published(r) <= hi
            and (not about or providers.mentions(r, about))]
    return min(hits, key=published) if hits else None


def fmt_lag(delta):
    minutes = int(delta.total_seconds() // 60)
    sign = "-" if minutes < 0 else ""
    minutes = abs(minutes)
    if minutes < 60:
        return f"{sign}{minutes} min"
    return f"{sign}{minutes // 60} h {minutes % 60:02d} min"


def rows_for(case, atlassian_rows, provider_rows, coverage, last_atlassian):
    """One result per page looked at: (page, incident or None, verdict)."""
    first_seen = report.parse_ts(case["first_seen"])
    about = case.get("about")
    out = []
    for page in case.get("atlassian", []):
        inc = first_declared(atlassian_rows, first_seen, about,
                             lambda h, p=page: h.startswith(p + "."))
        if inc:
            out.append((f"{page}.status.atlassian.com", inc, fmt_lag(published(inc) - first_seen)))
        elif last_atlassian and last_atlassian >= first_seen + AFTER:
            out.append((f"{page}.status.atlassian.com", None, "not declared within 48 h"))
        else:
            out.append((f"{page}.status.atlassian.com", None, "no data yet"))
    if case.get("provider"):
        host = providers.SERVICES[case["provider"]]
        inc = first_declared(provider_rows, first_seen, about, lambda h: h == host)
        cov = coverage.get(host)
        if inc:
            out.append((host, inc, fmt_lag(published(inc) - first_seen)))
        elif cov and report.inc_ts(cov["from"]) <= first_seen - BEFORE \
                and report.inc_ts(cov["to"]) >= first_seen + AFTER:
            out.append((host, None, "not declared within 48 h"))
        else:
            out.append((host, None, "no data"))
    return out


def last_collection(rows):
    stamps = [r.get("first_seen_at") or r.get("created_at") for r in rows]
    stamps = [report.inc_ts(s) for s in stamps if s]
    return max(stamps) if stamps else None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", default=os.path.join(HERE, "cases.jsonl"))
    ap.add_argument("--markdown", action="store_true")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    cases = report.load_jsonl(a.file)
    if not cases:
        sys.exit(f"no cases in {a.file}")
    atl = report.load_jsonl(os.path.join(HERE, "incidents.jsonl"))
    prov = report.load_jsonl(os.path.join(providers.OUT, "incidents.jsonl"))
    cov = providers.load_coverage()
    last_atl = last_collection(atl)

    if a.markdown:
        print("| Date | Service | First public sign (UTC) | Page | Declared (UTC) | Lag |")
        print("|---|---|---|---|---|---|")
    for case in cases:
        for page, inc, verdict in rows_for(case, atl, prov, cov, last_atl):
            declared = report.iso(published(inc)) if inc else "-"
            if a.markdown:
                seen = f"[{case['first_seen'][11:16]}]({case['source']})"
                print(f"| {case['date']} | {case['service']} | {seen} | {page} | {declared[11:16] or '-'} | {verdict} |")
            else:
                print(f"{case['date']}  {case['service']:<10} first {case['first_seen']}  {page}")
                print(f"    declared {declared}  lag {verdict}"
                      + (f"  \"{inc['name']}\"" if inc else ""))
    if not a.markdown:
        print("The incident found is the first one in the window, not proof of the same failure.")


if __name__ == "__main__":
    main()
