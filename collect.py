#!/usr/bin/env python3
"""Collect every incident Atlassian has published, across all of its status pages.

Two modes.

Full (default) rebuilds from scratch: the v2 API for recent incidents plus the
deeper history.json archive, back as far as it goes.

Incremental (--incremental) keeps what is already in incidents.jsonl and re-reads
only the v2 feeds. It is what the scheduled job runs. Its real purpose is not speed:
it is that a status page can be edited after the fact, and an incident can be
withdrawn. Each run compares what a page says now against what it said before and
appends any difference to changes.jsonl. Git keeps the rest - the record of what
was published cannot be quietly revised once it is in the commit history.

Why this exists: Atlassian does not have one status page. It has 20 live ones
split by product, plus status.atlassian.com, which still resolves but has no
components and no incident since March 2025. A partner whose customer reports a
broken API has no single place to look. This builds that place.

Everything here is public: Statuspage v2 endpoints, no credentials, no probing
of anyone's site.

Usage:  python collect.py [--hosts-only] [--max-pages N] [--check-times]
Output: incidents.jsonl  (one incident per line)
        hosts.json       (the status pages found, with component counts)
"""
import datetime, json, re, sys, os, time, urllib.request, urllib.error
import concurrent.futures as cf

UA = {"User-Agent": "atlassian-status-index/0.1 (public Statuspage API reader)"}
OUT = os.path.dirname(os.path.abspath(__file__))

# Subdomains probed for a Statuspage. Unknown ones simply 404 and are dropped,
# so adding a guess here is cheap and wrong guesses are self-correcting.
CANDIDATES = """status jira jira-software jira-service-management jira-work-management
jira-product-discovery jira-align confluence bitbucket trello opsgenie statuspage compass
atlas loom rovo guard developer marketplace admin analytics bamboo crowd fisheye sourcetree
halp forge access identity jsm jpd jwm team-central mercury focus talent""".split()


def write_atomic(path, text):
    """Replace a file in one step, so an interrupted run never leaves half of it."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(tmp, path)


def to_jsonl(rows):
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


MONTHS = {m: n for n, m in enumerate(
    "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), start=1)}


def parse_history_ts(raw, year):
    """history.json dates are HTML fragments and carry no year.

    They look like: "Sep <var data-var='date'>11</var>, <var ...>07:46</var> UTC"
    and sometimes a range, "Apr 10, 00:30 - 01:30 UTC". The year lives on the
    enclosing month object, so it has to be passed in. Returns an ISO-8601
    UTC string, or None if the shape is unfamiliar - never a half-parsed guess.

    Most pages print UTC, but Trello's prints US Eastern time ("... EST" or
    "... EDT"). The zone label at the end is converted, not ignored; an
    unknown label gives None.
    """
    if not raw or not year:
        return None
    text = re.sub(r"<[^>]+>", "", raw).strip()
    m = re.match(r"([A-Z][a-z]{2})\s+(\d{1,2}),\s*(\d{2}):(\d{2})", text)
    if not m or m.group(1) not in MONTHS:
        return None
    zone = re.search(r"\b([A-Z]{3,4})$", text)
    offset = HISTORY_ZONES.get(zone.group(1)) if zone else None
    if offset is None:
        return None
    mon, day, hh, mm = MONTHS[m.group(1)], int(m.group(2)), int(m.group(3)), int(m.group(4))
    try:
        local = datetime.datetime(int(year), mon, day, hh, mm)
    except (TypeError, ValueError):
        return None
    return (local - datetime.timedelta(hours=offset)).strftime("%Y-%m-%dT%H:%M:00Z")


# Zone labels seen at the end of history.json timestamps, as hours from UTC.
HISTORY_ZONES = {"UTC": 0, "GMT": 0, "EST": -5, "EDT": -4}


def fetch(url, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            time.sleep(1 + i)
        except Exception:
            time.sleep(1 + i)
    return None


def discover():
    def probe(sub):
        host = f"{sub}.status.atlassian.com"
        d = fetch(f"https://{host}/api/v2/summary.json")
        if not d:
            return None
        return {"host": host,
                "name": d["page"]["name"],
                "components": len(d.get("components", [])),
                "page_id": d["page"]["id"]}
    found = []
    with cf.ThreadPoolExecutor(16) as ex:
        for r in ex.map(probe, CANDIDATES):
            if r:
                found.append(r)
    # Distinct pages only: access./guard. are the same page under two names.
    seen, uniq = set(), []
    for h in sorted(found, key=lambda x: x["host"]):
        if h["page_id"] in seen:
            h["alias_of"] = next(u["host"] for u in uniq if u["page_id"] == h["page_id"])
        else:
            seen.add(h["page_id"])
        uniq.append(h)
    return uniq


def incidents_for(host, max_pages):
    """Recent incidents from the v2 API, then the deeper /history.json archive.

    The two overlap; de-duplication is by incident id, and the v2 record wins
    because it carries the update timeline that history.json omits.
    """
    by_id = {}
    d = fetch(f"https://{host}/api/v2/incidents.json")
    for i in (d or {}).get("incidents", []):
        rec = v2_record(host, i)
        if rec:
            by_id[rec["id"]] = rec
    page, empty_pages = 1, 0
    while page <= max_pages and empty_pages < 2:
        h = fetch(f"https://{host}/history.json?page={page}")
        months = (h or {}).get("months", [])
        got = 0
        for m in months:
            year = m.get("year")
            for i in m.get("incidents", []):
                got += 1
                if i["code"] in by_id:
                    continue
                by_id[i["code"]] = {
                    "host": host, "id": i["code"], "name": i.get("name"),
                    "impact": i.get("impact"), "status": "resolved",
                    "created_at": parse_history_ts(i.get("timestamp"), year),
                    "started_at": parse_history_ts(i.get("timestamp"), year),
                    "resolved_at": None, "shortlink": None,
                    "components": [], "updates": [],
                    "raw_timestamp": i.get("timestamp"), "source": "history",
                }
        empty_pages = empty_pages + 1 if got == 0 else 0
        page += 1
    return list(by_id.values())


def utc_minute(ts):
    """An ISO time in UTC, to the minute. Feeds keep the page's own offset
    (Trello and Shopify -05:00/-04:00, Xendit +07:00), so strings cannot be
    compared as they are."""
    t = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if t.tzinfo is None:
        t = t.replace(tzinfo=datetime.timezone.utc)
    return t.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M")


def time_mismatches(host, v2_rows, months):
    """Incidents whose history.json time disagrees with the v2 API time.

    The v2 feed carries a real UTC timestamp; history.json carries a local
    clock reading with a zone label. Where both list the same incident the two
    must agree to the minute, so any gap means parse_history_ts read the zone
    wrong, as it did for Trello before 14 Dec 2026. Returns
    (checked, [(id, history_time, v2_time, raw_timestamp)]).
    """
    api = {r["id"]: r["created_at"] for r in v2_rows if r.get("created_at")}
    checked, bad = 0, []
    for m in months or []:
        for i in m.get("incidents", []):
            want = api.get(i.get("code"))
            if not want:
                continue
            checked += 1
            got = parse_history_ts(i.get("timestamp"), m.get("year"))
            if got is None or utc_minute(got) != utc_minute(want):
                bad.append((i["code"], got, want, i.get("timestamp")))
    return checked, bad


def check_times(hosts):
    """Compare history.json page 1 with the v2 feed on every page; 1 on any gap."""
    failed = 0
    for h in hosts:
        host = h["host"]
        rows = v2_only(host)
        hist = fetch(f"https://{host}/history.json?page=1")
        if rows is None or not isinstance(hist, dict):
            print(f"::warning::{host}: could not read both feeds, times not checked")
            continue
        checked, bad = time_mismatches(host, rows, hist.get("months"))
        print(f"  {host:<46} {checked} compared, {len(bad)} wrong")
        for code, got, want, raw in bad:
            failed += 1
            print(f"::error::{host} {code}: history gives {got}, API gives {want} (raw {raw!r})")
    return 1 if failed else 0


def fingerprint(rec):
    """The parts of an incident whose change is worth recording.

    Deliberately excludes first_seen/last_seen, which change every run, and
    excludes ordering of components, which the API does not guarantee.
    """
    return {
        "name": rec.get("name"),
        "impact": rec.get("impact"),
        "status": rec.get("status"),
        "started_at": rec.get("started_at"),
        "resolved_at": rec.get("resolved_at"),
        "components": sorted(rec.get("components") or []),
        "updates": [(u["at"], u["status"], u["body"]) for u in rec.get("updates") or []],
    }


def load_existing(path):
    if not os.path.exists(path):
        return {}
    out = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                r = json.loads(line)
                out[(r["host"], r["id"])] = r
    return out


def incremental(hosts, now, out=None, create=False):
    """Re-read the v2 feeds, merge into the existing file, log what changed."""
    out = out or OUT
    inc_path = os.path.join(out, "incidents.jsonl")
    chg_path = os.path.join(out, "changes.jsonl")
    existing = load_existing(inc_path)
    if not existing and not create:
        sys.exit("incidents.jsonl is empty - run a full collect first")

    state_path = os.path.join(out, "feed_state.json")
    previous = {}
    if os.path.exists(state_path):
        with open(state_path, encoding="utf-8") as fh:
            previous = json.load(fh)

    fresh, read, failed = {}, set(), []
    with cf.ThreadPoolExecutor(8) as ex:
        futs = {ex.submit(v2_only, h["host"]): h["host"] for h in hosts}
        for f in cf.as_completed(futs):
            got = f.result()
            if got is None or (not got and previous.get(futs[f])):
                failed.append(futs[f])
                continue
            read.add(futs[f])
            for r in got:
                fresh[(r["host"], r["id"])] = r

    for h in sorted(failed):
        print(f"::warning::{h}: feed could not be read, its stored data is unchanged")
    if not read:
        sys.exit("no feed could be read - nothing written")

    changes, added = [], 0
    for key, new in fresh.items():
        old = existing.get(key)
        if old is None:
            new["first_seen"] = now
            existing[key] = new
            added += 1
            continue
        old.pop("left_feed_at", None)
        if old.get("source") != "v2":
            existing[key] = {**old, **new}
            continue
        before, after = fingerprint(old), fingerprint(new)
        if before != after:
            changed = sorted(k for k in after if before.get(k) != after.get(k))
            changes.append({"at": now, "host": key[0], "id": key[1],
                            "fields": changed, "before": before, "after": after})
            old.update({k: new[k] for k in
                        ("name", "impact", "status", "started_at", "resolved_at",
                         "components", "updates")})
            old["last_changed"] = now

    # An incident present in a feed before and absent now is worth a line of its
    # own. It may simply have aged past the 50-item window, so this is recorded
    # as an observation, never asserted as a withdrawal.
    # Feed membership is tracked in a small separate file rather than as a
    # timestamp on every incident. A per-incident "last seen" changes on every
    # run, so every commit rewrote all ~720 v2 rows and a real edit would have
    # been buried in noise. This file changes only when an incident actually
    # enters or leaves a feed.
    current = {h: [] for h in read}
    for host, iid in fresh:
        current.setdefault(host, []).append(iid)
    current = {h: sorted(ids) for h, ids in sorted(current.items())}
    departed = 0
    for host, ids in previous.items():
        if host not in current:
            continue          # a failed fetch is not a departure
        gone = set(ids) - set(current[host])
        for iid in gone:
            rec = existing.get((host, iid))
            if rec is not None and not rec.get("left_feed_at"):
                rec["left_feed_at"] = now
                departed += 1
    # A page that failed this time keeps its last known membership.
    state = {**previous, **current}

    rows = sorted(existing.values(), key=lambda r: (r.get("created_at") or "", r["host"]))
    # changes first: if the run dies here the edit is logged twice, not lost
    if changes:
        with open(chg_path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(to_jsonl(changes))
    write_atomic(inc_path, to_jsonl(rows))
    write_atomic(state_path, json.dumps(state, indent=1, sort_keys=True) + "\n")

    print(f"incidents: {len(rows)} total, {added} new")
    print(f"edits to already-published incidents: {len(changes)}")
    print(f"incidents that left a feed: {departed}")
    for c in changes[:10]:
        print(f"  {c['host'].split('.')[0]:<24} {c['id']}  changed: {', '.join(c['fields'])}")
    return {"read": read, "previous": previous, "current": current, "rows": rows}


def v2_record(host, i):
    if not isinstance(i, dict) or not i.get("id") or not i.get("created_at"):
        return None
    return {
        "host": host, "id": i["id"], "name": i.get("name") or "",
        "impact": i.get("impact"), "status": i.get("status"),
        "created_at": i.get("created_at"), "started_at": i.get("started_at"),
        "resolved_at": i.get("resolved_at"), "shortlink": i.get("shortlink"),
        "components": [c.get("name") or "" for c in i.get("components") or [] if isinstance(c, dict)],
        "updates": [{"at": u.get("created_at"), "status": u.get("status"),
                     "body": " ".join((u.get("body") or "").split())}
                    for u in i.get("incident_updates") or [] if isinstance(u, dict)],
        "source": "v2",
    }


def v2_only(host):
    """Records in a page's feed, or None if the feed could not be read.

    None and [] must stay different: an unread feed is not an empty one.
    """
    d = fetch(f"https://{host}/api/v2/incidents.json")
    if not isinstance(d, dict) or not isinstance(d.get("incidents"), list):
        return None
    return [r for r in (v2_record(host, i) for i in d["incidents"]) if r]


def keep_known(hosts, path):
    """Add back pages seen before that did not answer this time."""
    if not os.path.exists(path):
        return hosts
    with open(path, encoding="utf-8") as fh:
        known = json.load(fh)
    seen = {h["host"] for h in hosts}
    missing = [h for h in known if h["host"] not in seen]
    for h in missing:
        print(f"warning: {h['host']} did not answer, keeping its last known entry")
    return sorted(hosts + missing, key=lambda h: h["host"])


def merge_full(existing, rows, now):
    """Full rebuild laid over what is stored: (rows, edits to log).

    Nothing stored is dropped, a v2 row is never downgraded to a history row,
    and an edit to a v2 row is logged exactly as the incremental run logs it.
    """
    out, changes = dict(existing), []
    for r in rows:
        key = (r["host"], r["id"])
        old = out.get(key)
        if old is None:
            out[key] = r
        elif old.get("source") != "v2":
            out[key] = {**old, **r}
        elif r["source"] == "v2":
            before, after = fingerprint(old), fingerprint(r)
            merged = {**old, **r}
            if before != after:
                changes.append({"at": now, "host": key[0], "id": key[1],
                                "fields": sorted(k for k in after if before.get(k) != after.get(k)),
                                "before": before, "after": after})
                merged["last_changed"] = now
            out[key] = merged
    return list(out.values()), changes


def main():
    max_pages = 40
    if "--max-pages" in sys.argv:
        max_pages = int(sys.argv[sys.argv.index("--max-pages") + 1])

    hosts = discover()
    if not hosts:
        sys.exit("no status page answered - nothing written")
    hosts_path = os.path.join(OUT, "hosts.json")
    hosts = keep_known(hosts, hosts_path)
    live = [h for h in hosts if "alias_of" not in h]
    if "--check-times" in sys.argv:
        sys.exit(check_times(live))
    write_atomic(hosts_path, json.dumps(hosts, indent=1))
    print(f"status pages: {len(hosts)} probed hostnames, {len(live)} distinct pages")
    if "--hosts-only" in sys.argv:
        return

    if "--incremental" in sys.argv:
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        incremental(live, now)
        return

    rows = []
    with cf.ThreadPoolExecutor(8) as ex:
        futs = {ex.submit(incidents_for, h["host"], max_pages): h["host"] for h in live}
        for f in cf.as_completed(futs):
            got = f.result()
            rows += got
            print(f"  {futs[f]:<46} {len(got)} incidents")

    if not rows:
        sys.exit("no incident could be read - nothing written")
    inc_path = os.path.join(OUT, "incidents.jsonl")
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    rows, changes = merge_full(load_existing(inc_path), rows, now)
    rows.sort(key=lambda r: (r.get("created_at") or ""))
    if changes:
        with open(os.path.join(OUT, "changes.jsonl"), "a", encoding="utf-8", newline="\n") as fh:
            fh.write(to_jsonl(changes))
        print(f"edits to already-published incidents: {len(changes)}")
    write_atomic(inc_path, to_jsonl(rows))

    dated = [r["created_at"][:10] for r in rows if r.get("created_at")]
    print(f"\ntotal incidents: {len(rows)}")
    if dated:
        print(f"range: {min(dated)} .. {max(dated)}")


if __name__ == "__main__":
    main()
