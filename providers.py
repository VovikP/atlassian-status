#!/usr/bin/env python3
"""The same question as report.py, for services other than Atlassian.

  python providers.py collect
  python providers.py check --service github --start 2026-11-20T10:00 --end 2026-11-20T14:00
  python providers.py check --service openai --start ... --end ... --about responses

Only public Statuspage v2 endpoints are read. The answers:

  MATCH              an incident mentioning --about was open during the window
  INCIDENT OPEN      some incident was open; without --about the subject is unknown
  NOT IN FEED        we hold the feed for the whole window and nothing matches
  NO DATA            we do not hold the feed for the whole window

NOT IN FEED does not mean the provider said nothing. A page can turn a component
yellow without creating an incident: on 15 September 2026 users saw Shopify's page
do that, and the feed has no trace of it. So collect also records component status
changes, but it sees only what is showing at the moment it runs.

None of these measures whether the service worked.
"""
import argparse, json, os, sys, time
from datetime import datetime, timedelta, timezone

import collect
import report

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "providers")
SERVICES = {
    "github": "www.githubstatus.com",
    "cloudflare": "www.cloudflarestatus.com",
    "openai": "status.openai.com",
    "claude": "status.claude.com",
    "vercel": "www.vercel-status.com",
    "hubspot": "status.hubspot.com",
    "discord": "discordstatus.com",
    "zoom": "status.zoom.us",
    "digitalocean": "status.digitalocean.com",
    "shopify": "www.shopifystatus.com",
    # Asked for by PuzariCloud (14 Dec 2026), whose probes saw a Figma 404 window
    "figma": "status.figma.com",
    # Gulf and Southeast Asia: Saudi e-commerce platform, Indonesian/Philippine payments
    "zid": "status.zid.sa",
    "xendit": "status.xendit.co",
    # Gulf, Southeast and East Asia (added 14.12.2026, feeds checked live)
    "tabby": "www.tabby-status.com",
    "omise": "status.omise.co",
    "kintone": "status.kintone.com",
    "sansan": "status.services.sansan.com",
    "tosspayments": "status.tosspayments.com",
}
OPEN = ("investigating", "identified", "monitoring")


def update_coverage(cov, result, now):
    """Per page: since when, and until when, the record has no known hole."""
    for host in result["read"]:
        ids = set(result["current"].get(host, []))
        before = set(result["previous"].get(host, []))
        old = cov.get(host)
        if old and (ids & before or not before):
            cov[host] = {"from": old["from"], "to": now}
            continue
        # First read, or nothing left from the last one: incidents may have
        # scrolled past unseen, so coverage starts again at the oldest row.
        created = [r["created_at"] for r in result["rows"] if r["host"] == host and r["id"] in ids]
        start = report.iso(min(report.inc_ts(c) for c in created)) if created else now
        cov[host] = {"from": start, "to": now}
    return cov


def load_coverage():
    path = os.path.join(OUT, "coverage.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def component_changes(state, host, summary, now):
    """Rows for components whose status differs from the last one we saw."""
    if not isinstance(summary, dict) or not isinstance(summary.get("components"), list):
        return []
    known, rows = state.get(host, {}), []
    current = {c["id"]: c["status"] for c in summary["components"]
               if c.get("id") and c.get("status") and not c.get("group")}
    names = {c["id"]: c.get("name") for c in summary["components"] if c.get("id")}
    for cid, status in current.items():
        before = known.get(cid)
        if before != status and (before or status != "operational"):
            rows.append({"seen_at": now, "host": host, "id": cid, "name": names[cid],
                         "before": before, "after": status})
    state[host] = current
    return rows


def collect_components(now):
    path = os.path.join(OUT, "component_state.json")
    state = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            state = json.load(fh)
    rows = []
    for host in SERVICES.values():
        rows += component_changes(state, host, collect.fetch(f"https://{host}/api/v2/summary.json"), now)
    if rows:
        with open(os.path.join(OUT, "components.jsonl"), "a", encoding="utf-8", newline="\n") as fh:
            fh.write(collect.to_jsonl(rows))
    collect.write_atomic(path, json.dumps(state, indent=1, sort_keys=True) + "\n")
    print(f"component status changes: {len(rows)}")


def cmd_collect(_):
    os.makedirs(OUT, exist_ok=True)
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    hosts = [{"host": h} for h in SERVICES.values()]
    cov = load_coverage()
    result = collect.incremental(hosts, now, OUT, create=True)
    cov = update_coverage(cov, result, now)
    collect.write_atomic(os.path.join(OUT, "coverage.json"),
                         json.dumps(cov, indent=1, sort_keys=True) + "\n")
    missing = sorted(set(SERVICES.values()) - result["read"])
    collect_components(now)
    print(f"read {len(result['read'])} of {len(SERVICES)} services")
    if missing:
        sys.exit("not read: " + ", ".join(missing))


def mentions(inc, word):
    """Name, component or update text. Updates matter: OpenAI lists no components."""
    texts = [inc.get("name") or ""] + list(inc.get("components") or [])
    texts += [u["body"] for u in inc.get("updates") or []]
    return any(word.lower() in t.lower() for t in texts)


def end_of(inc, cov):
    """Resolution time; for an incident still open, the last time we saw it open."""
    opened, closed = report.span(inc)
    if closed:
        return closed
    if inc.get("status") in OPEN and inc["host"] in cov:
        last = report.inc_ts(inc.get("left_feed_at") or cov[inc["host"]]["to"])
        return max(opened, last)
    return opened


def margin(host, incidents):
    """How long before coverage starts an incident could have opened and still
    been open later: the longest one we hold for this service, at least a week.
    Coverage only promises every incident created after its start; across all
    pages one incident in a hundred runs longer than six days."""
    longest = timedelta(days=7)
    for inc in incidents:
        if inc["host"] == host:
            opened, closed = report.span(inc)
            if closed:
                longest = max(longest, min(closed - opened, timedelta(days=14)))
    return longest


def verdict(host, start, end, about, incidents, cov):
    """(answer, matching incidents, reason when there is no data)"""
    lo, hi = start - report.LAG, end + report.LAG
    found = []
    for inc in incidents:
        if inc["host"] != host or (about and not mentions(inc, about)):
            continue
        if report.span(inc)[0] <= hi and end_of(inc, cov) >= lo:
            found.append(inc)
    if found:
        return ("MATCH" if about else "INCIDENT OPEN"), found, None
    if host not in cov:
        return "NO DATA", [], "this service has not been collected yet"
    first, last = report.inc_ts(cov[host]["from"]), report.inc_ts(cov[host]["to"])
    if lo < first + margin(host, incidents):
        return "NO DATA", [], (f"the record starts {report.iso(first)}, and an incident opened "
                               "before that could still have been open")
    if hi > last:
        return "NO DATA", [], f"the last collection was {report.iso(last)}, run collect after the window"
    return "NOT IN FEED", [], None


def cmd_check(a):
    if a.end <= a.start:
        sys.exit("--end must be after --start")
    if a.end - a.start > timedelta(days=14):
        sys.exit("window longer than 14 days - split it")
    if a.start > datetime.now(timezone.utc):
        sys.exit("the window is in the future")
    host = SERVICES[a.service]
    rows = report.load_jsonl(os.path.join(OUT, "incidents.jsonl"))
    cov = load_coverage()
    answer, found, why = verdict(host, a.start, a.end, a.about, rows, cov)
    print(f"{answer}: {a.service} {report.iso(a.start)} -> {report.iso(a.end)}"
          + (f", about '{a.about}'" if a.about else "") + (f" ({why})" if why else ""))
    for inc in found:
        print(f"  {report.iso(report.span(inc)[0])} -> {report.iso(end_of(inc, cov))}  "
              f"{inc.get('status')}  {inc.get('impact') or '?'}  {inc['name']}")
        if inc.get("shortlink"):
            print(f"    {inc['shortlink']}")
    for c in report.load_jsonl(os.path.join(OUT, "components.jsonl")):
        if c["host"] == host and a.start - report.LAG <= report.inc_ts(c["seen_at"]) <= a.end + report.LAG:
            print(f"  component seen {c['seen_at']}: {c['name']}  {c['before'] or 'first read'} -> {c['after']}")
    if answer == "NOT IN FEED":
        print("The feed has no such incident. The page may still have shown a problem without one.")
    print(f"Source: https://{host}/api/v2/incidents.json, two hours of slack on each side.")
    print("An incident open at the same time is not proof of the same failure.")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("collect")
    c = sub.add_parser("check")
    c.add_argument("--service", required=True, choices=sorted(SERVICES))
    c.add_argument("--start", required=True, type=report.parse_ts, help="UTC, e.g. 2026-11-20T10:00")
    c.add_argument("--end", required=True, type=report.parse_ts, help="UTC")
    c.add_argument("--about", help="word the incident must mention, e.g. actions")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    cmd_collect(a) if a.cmd == "collect" else cmd_check(a)


if __name__ == "__main__":
    main()
