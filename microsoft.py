#!/usr/bin/env python3
"""Microsoft's public status, recorded as it changes.

Microsoft does not run a Statuspage, and its public status keeps no history:

  status.cloud.microsoft/api/posts/m365Consumer   consumer services (Outlook.com, Teams free, ...)
  status.cloud.microsoft/api/posts/mac            Microsoft 365 admin center: Microsoft posts here
                                                  when admins cannot reach Service health, i.e.
                                                  during wide enterprise incidents
  status.cloud.microsoft/api/posts/ppac           Power Platform admin center, same idea
  status.cloud.microsoft/api/posts/azure          Azure, one summary post
  azure.status.microsoft/en-us/status/feed/       Azure RSS, one item per active incident

Each of them shows only the state at this moment. So the record here starts on
the day collection started and is only as fine as the collection schedule: a
change that came and went between two runs is not seen. AuthoredDateTime and
the RSS pubDate are Microsoft's own times; seen_at is ours.

Tenant-level Microsoft 365 incidents (the admin center's Service health) are
not public and are not here.

  python microsoft.py collect
"""
import html, json, os, re, sys, time
import xml.etree.ElementTree as ET
import urllib.request

import collect

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "providers")
POSTS = {
    "m365-consumer": "https://status.cloud.microsoft/api/posts/m365Consumer",
    "m365-admin-center": "https://status.cloud.microsoft/api/posts/mac",
    "power-platform-admin-center": "https://status.cloud.microsoft/api/posts/ppac",
    "azure": "https://status.cloud.microsoft/api/posts/azure",
}
AZURE_RSS = "https://azure.status.microsoft/en-us/status/feed/"
STATE, LOG = "microsoft_state.json", "microsoft.jsonl"


def text_of(raw):
    """Post bodies are HTML fragments; keep the words."""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))).strip()


def posts(source, data):
    """{key: entry} for one endpoint. None when the read failed or looks wrong,
    so a broken read never reads as 'everything is fine'."""
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list) or not data:
        return None
    out = {}
    for p in data:
        if not isinstance(p, dict) or not p.get("Status"):
            return None
        key = f"{source}:{p.get('ServiceWorkloadName') or source}"
        out[key] = {"name": p.get("ServiceDisplayName") or source, "status": p["Status"],
                    "title": text_of(p.get("Title")), "message": text_of(p.get("Message")),
                    "authored_at": p.get("AuthoredDateTime")}
    return out


def rss_items(xml_text):
    """{key: entry} for the Azure RSS. An empty channel is a valid answer: no
    active incident. Unparseable text is None."""
    if not xml_text:
        return None
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None
    channel = root.find("channel")
    if channel is None:
        return None
    out = {}
    for it in channel.findall("item"):
        guid = (it.findtext("guid") or it.findtext("link") or it.findtext("title") or "").strip()
        if guid:
            out[f"azure-rss:{guid}"] = {"name": "Azure", "status": "active",
                                        "title": text_of(it.findtext("title")),
                                        "message": text_of(it.findtext("description")),
                                        "authored_at": it.findtext("pubDate"), "link": it.findtext("link")}
    return out


SAME = ("status", "title", "message")


def changes(state, source, current, now):
    """Rows for what differs from the last read of this source, and the new state.
    A key that disappears (an Azure incident leaving the feed) is recorded as gone."""
    if current is None:
        return []
    known = state.get(source, {})
    rows = []
    for key, entry in current.items():
        before = known.get(key)
        if before is None or any(before.get(f) != entry.get(f) for f in SAME):
            rows.append({"seen_at": now, "source": source, "key": key, **entry,
                         "before": before and {f: before.get(f) for f in SAME}})
    for key in known.keys() - current.keys():
        rows.append({"seen_at": now, "source": source, "key": key, "name": known[key].get("name"),
                     "status": "gone", "title": known[key].get("title"), "message": "",
                     "authored_at": None, "before": {f: known[key].get(f) for f in SAME}})
    state[source] = {k: {f: v.get(f) for f in SAME + ("name",)} for k, v in current.items()}
    return rows


def fetch_text(url, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=collect.UA), timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except Exception:
            time.sleep(1 + i)
    return None


def run(now):
    """One collection. Returns the number of sources that could not be read."""
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, STATE)
    state = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            state = json.load(fh)
    reads = {s: posts(s, collect.fetch(u)) for s, u in POSTS.items()}
    reads["azure-rss"] = rss_items(fetch_text(AZURE_RSS))
    rows = []
    for source, current in reads.items():
        rows += changes(state, source, current, now)
    if rows:
        with open(os.path.join(OUT, LOG), "a", encoding="utf-8", newline="\n") as fh:
            fh.write(collect.to_jsonl(rows))
    collect.write_atomic(path, json.dumps(state, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
    failed = sorted(s for s, c in reads.items() if c is None)
    print(f"microsoft: {len(rows)} changes" + (f", not read: {', '.join(failed)}" if failed else ""))
    return len(failed)


if __name__ == "__main__":
    if sys.argv[1:] != ["collect"]:
        sys.exit(__doc__)
    sys.exit(1 if run(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())) else 0)
