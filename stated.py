#!/usr/bin/env python3
"""When the outage ran, in the vendor's own later words, next to what its page shows.

  python stated.py            # table and totals for GitHub
  python stated.py --check    # incidents without a row, quotes no longer in the text

GitHub often replaces the text of a closed incident days later. The new text
gives the real start and end; the incident's own times stay as they were.
stated/github.jsonl holds those times, read by hand, with the sentence they
come from:

  start, end   the window the vendor states (null when it states none)
  quote        the sentence it was read from
  edited_at    last change to the closing text, when over an hour after it was posted
  same_as      the same outage under a second incident; counted once, from the earlier post
  quote_in     the incident whose text holds the quote, when it is not this one
  note         anything that needed judgement

"stated" is the vendor's account, not a measurement. An incident that was
already closed when first posted shows no duration, so it is left out of the
comparison of lengths.
"""
import argparse, json, os, re, statistics, sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
HOST = "www.githubstatus.com"
TABLE = os.path.join(HERE, "stated", "github.jsonl")
RECORD = os.path.join(HERE, "providers", "incidents.jsonl")
LONG = 24 * 60 * 7  # a window over a week would swamp every total


def ts(s):
    return datetime.fromisoformat(re.sub(r"\.\d+", "", s).replace("Z", "+00:00"))


def minutes(a, b):
    return (ts(b) - ts(a)).total_seconds() / 60


def plain(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def load(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def compare(row, inc):
    """Minutes for one incident; None where the vendor or the page gives nothing."""
    first = min((u["at"] for u in inc["updates"]), key=ts)
    out = {"late": None, "stated": None, "shown": None, "after_end": False}
    if row["start"]:
        out["late"] = minutes(row["start"], first)
    if row["start"] and row["end"]:
        out["stated"] = minutes(row["start"], row["end"])
        out["after_end"] = ts(first) > ts(row["end"])
    if inc.get("resolved_at") and ts(inc["resolved_at"]) > ts(inc["created_at"]):
        out["shown"] = minutes(inc["created_at"], inc["resolved_at"])
    return out


def totals(pairs):
    """pairs: (row, comparison). Duplicates and week-long windows are left out."""
    # the vendor's first word on an outage may sit in the duplicate
    dup = {}
    for r, c in pairs:
        if r.get("same_as") and c["late"] is not None:
            dup.setdefault(r["same_as"], []).append(c)
    pairs = [(r, dict(c, late=min([c["late"]] + [d["late"] for d in dup.get(r["id"], [])]),
                      after_end=c["after_end"] and all(d["after_end"] for d in dup.get(r["id"], [])))
              if c["late"] is not None else c) for r, c in pairs]
    use = [(r, c) for r, c in pairs if not r.get("same_as") and c["late"] is not None
           and not (c["stated"] and c["stated"] > LONG)]
    late = [c["late"] for _, c in use]
    both = [c for _, c in use if c["stated"] is not None and c["shown"] is not None]
    return {
        "outages": len(use),
        "late_median": statistics.median(late) if late else None,
        "late_over_60": sum(x > 60 for x in late),
        "posted_after_end": sum(c["after_end"] for _, c in use),
        "compared": len(both),
        "stated_longer": sum(c["stated"] > c["shown"] for c in both),
        "stated_hours": sum(c["stated"] for c in both) / 60,
        "shown_hours": sum(c["shown"] for c in both) / 60,
    }


def problems(rows, incidents):
    known = {r["id"]: r for r in rows}
    texts = {i["id"]: " ".join(plain(u["body"]) for u in i["updates"]) for i in incidents}
    out = [f"{i['id']}  no row yet: {i['name']}" for i in incidents if i["id"] not in known]
    for r in rows:
        if r["id"] not in texts:
            out.append(f"{r['id']}  not in the record")
        elif r.get("quote") and r["quote"] not in texts.get(r.get("quote_in", r["id"]), ""):
            out.append(f"{r['id']}  the quoted sentence has changed, read it again")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    incidents = [i for i in load(RECORD) if i["host"] == HOST and i["impact"] != "maintenance"]
    rows = load(TABLE)
    if a.check:
        found = problems(rows, incidents)
        print("\n".join(found) if found else "every incident has a row and every quote still stands")
        return 1 if found else 0
    by_id = {i["id"]: i for i in incidents}
    pairs = [(r, compare(r, by_id[r["id"]])) for r in rows if r["id"] in by_id]
    n = lambda x: "-" if x is None else f"{x:.0f}"
    print("incident      stated start       late  stated  shown  edited      name")
    for r, c in pairs:
        print(f"{r['id']}  {r['start'] or '-':17}  {n(c['late']):>4}  {n(c['stated']):>6}  {n(c['shown']):>5}"
              f"  {(r.get('edited_at') or '-')[:10]:10}  {by_id[r['id']]['name'][:60]}")
    t = totals(pairs)
    print(f"\n{t['outages']} outages with a stated start (minutes above)"
          f"\nfirst post came a median {n(t['late_median'])} min after it; over an hour in {t['late_over_60']};"
          f" after the outage had ended in {t['posted_after_end']}"
          f"\nof {t['compared']} with both lengths, the stated one is longer in {t['stated_longer']}:"
          f" {t['stated_hours']:.1f} h stated, {t['shown_hours']:.1f} h shown")
    return 0


if __name__ == "__main__":
    sys.exit(main())
