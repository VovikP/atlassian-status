#!/usr/bin/env python3
"""What services that depend on a big platform wrote about it, and when.

  python dependents.py collect

When Jira or GitHub breaks, the services built on them often say so on their
own status pages. This reads the public Statuspage feeds in
dependents/hosts.json and keeps every incident whose FIRST update mentions a
platform we also hold (see PLATFORMS). Nothing else from those feeds is stored.

Two times are kept, because they can differ:

  shown_at    the time the page displays (created_at), which can be set by hand
  written_at  when the first update went public: its created_at, or its
              display_at if that is later (see published_at)

Only the first update is read for the platform's name. Titles and later updates
can name a cause that was not known yet at the time.

A mention is not an accusation ("sign-in with GitHub", "not related to Jira"),
and an accusation is not proof: many entries turn out to be the author's own bug. clocks.py compares them with what the platform declared, and
dependents/labels.jsonl holds human-checkable verdicts.
"""
import argparse, html, json, os, re, sys, time
from concurrent.futures import ThreadPoolExecutor

import collect
import report

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "dependents")
EXCERPT = 300
TITLE = 200
PLATFORMS = {
    "atlassian": r"\b(atlassian|jira|confluence|bitbucket)\b",
    "github": r"\bgithub\b",
    "cloudflare": r"\bcloudflare\b",
    "openai": r"\bopen ?ai\b",
    "claude": r"\b(anthropic|claude)\b",
}


def platforms_in(text):
    return [p for p, rx in PLATFORMS.items() if re.search(rx, text, re.I)]


def clean(text, limit):
    """Plain one-line text. These are 138 strangers' feeds: no markup, no control codes."""
    text = re.sub(r"<[^>]+>", " ", html.unescape(text if isinstance(text, str) else ""))
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())[:limit]


def published_at(inc, at):
    """When the update created at `at` went public, as far as the feed says.

    On pages hosted by incident.io, created_at is when the draft was started and
    display_at when it was published, some minutes later. But display_at can also
    be backdated by hand (Calendly shows one from 2019), so it only counts when
    it is the later of the two.
    """
    shown = [u["display_at"] for u in inc.get("incident_updates") or []
             if isinstance(u, dict) and u.get("created_at") == at and u.get("display_at")]
    return max([report.inc_ts(at)] + [report.inc_ts(s) for s in shown])


def entry(host, page, inc, now):
    """The stored row for one incident, or None if it names no platform."""
    rec = collect.v2_record(host, inc)
    if not rec or rec["impact"] == "maintenance":
        return None
    updates = [u for u in rec["updates"] if u["at"]]
    if not updates:
        return None
    first = min(updates, key=lambda u: report.inc_ts(u["at"]))
    text = clean(first["body"], None)
    named = platforms_in(text)
    if not named:
        return None
    link = rec["shortlink"]
    return {"host": host, "id": rec["id"], "page": clean(page, TITLE) or host, "platforms": named,
            "title": clean(rec["name"], TITLE), "impact": rec["impact"],
            "shown_at": report.iso(report.inc_ts(rec["created_at"])),
            "written_at": report.iso(published_at(inc, first["at"])),
            "first_text": text[:EXCERPT],
            "link": link if isinstance(link, str) and re.match(r"https?://", link) else None,
            "first_seen_at": now}


def read_host(host):
    """(page name, incidents), or None when the feed could not be read."""
    d = collect.fetch(f"https://{host}/api/v2/incidents.json", tries=2)
    if not isinstance(d, dict) or not isinstance(d.get("incidents"), list):
        return None
    page = d.get("page")
    return page.get("name") if isinstance(page, dict) else None, d["incidents"]


def entries(host, page, incidents, now):
    """(rows, number skipped). One malformed incident must not stop the other pages."""
    rows, skipped = [], 0
    for inc in incidents:
        try:
            row = entry(host, page, inc, now)
        except (AttributeError, KeyError, TypeError, ValueError):
            skipped += 1
            continue
        if row:
            rows.append(row)
    return rows, skipped


def merge(known, fresh):
    """Add new rows. A row already stored is never rewritten: it is what we saw first."""
    have = {(r["host"], r["id"]) for r in known}
    added = [r for r in fresh if (r["host"], r["id"]) not in have]
    rows = sorted(known + added, key=lambda r: (r["written_at"], r["host"], r["id"]))
    return rows, len(added)


def cmd_collect(_):
    with open(os.path.join(OUT, "hosts.json"), encoding="utf-8") as fh:
        hosts = json.load(fh)
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with ThreadPoolExecutor(8) as pool:
        feeds = list(pool.map(read_host, hosts))
    fresh, skipped = [], 0
    for host, feed in zip(hosts, feeds):
        if feed:
            rows, bad = entries(host, feed[0], feed[1], now)
            fresh += rows
            skipped += bad
    path = os.path.join(OUT, "reports.jsonl")
    known = report.load_jsonl(path) if os.path.exists(path) else []
    rows, added = merge(known, fresh)
    if added:
        collect.write_atomic(path, collect.to_jsonl(rows))
    missing = [h for h, feed in zip(hosts, feeds) if not feed]
    print(f"read {len(hosts) - len(missing)} of {len(hosts)} pages, {added} new, {len(rows)} stored, {skipped} malformed")
    if missing:
        print("not read: " + ", ".join(missing))
    if len(missing) > len(hosts) // 2:
        sys.exit("more than half of the pages could not be read")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("collect").set_defaults(fn=cmd_collect)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
