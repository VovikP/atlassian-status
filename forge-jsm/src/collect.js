// Live collection of vendor incidents (scheduled trigger). No @forge/* imports: fetchText, kvs and now are injected.
// Port of collect.v2_record / collect.v2_only: same URL, same row format as providers/incidents.jsonl, so
// match.verdict works on it unchanged. Only vendor status pages are contacted; nothing from any ticket is involved.
const crypto = require("crypto");
const m = require("./match");
const { slim, liveMetaKey, liveIncKey } = require("./panel");

const HOSTS = Object.values(m.SERVICES); // the 12 hosts of providers.SERVICES
const MAX_FEED_BYTES = 4 * 1024 * 1024; // a real feed is 0.2-1.5 MB (50 incidents with updates)
// status.zoom.us answers 302 -> www.zoomstatus.com: read the feed there, keep the providers.SERVICES host as the key.
const FEED_HOST = { "status.zoom.us": "www.zoomstatus.com" };
const urlFor = (host) => `https://${FEED_HOST[host] || host}/api/v2/incidents.json`; // fixed, built from the host list only

const okTs = (s) => { try { m.ts(s); return true; } catch { return false; } };
const optTs = (s) => (typeof s === "string" && okTs(s) ? s : null);
const str = (v) => (typeof v === "string" ? v : null);

// collect.v2_record. Returns null for an entry match.js could not read (no id, no or broken created_at).
function normalize(host, i) {
  if (!i || typeof i !== "object" || typeof i.id !== "string" || !i.id || !okTs(i.created_at)) return null;
  const list = (v) => (Array.isArray(v) ? v : []);
  return {
    host, id: i.id, name: str(i.name) || "",
    impact: str(i.impact), status: str(i.status),
    created_at: i.created_at, started_at: optTs(i.started_at),
    resolved_at: optTs(i.resolved_at), shortlink: str(i.shortlink),
    components: list(i.components).filter((c) => c && typeof c === "object").map((c) => str(c.name) || ""),
    updates: list(i.incident_updates).filter((u) => u && typeof u === "object").map((u) => ({
      at: str(u.created_at), status: str(u.status), body: (str(u.body) || "").split(/\s+/).filter(Boolean).join(" "),
    })),
    source: "v2",
  };
}

// {rows, count, oldestCreatedAt}; throws when the text is not a usable feed.
// An empty list is a failure, as in v2_only: an unread feed must not look like an empty one.
function parseFeed(host, text) {
  if (typeof text !== "string" || text.length > MAX_FEED_BYTES) throw new Error("response too large");
  let d;
  try { d = JSON.parse(text); } catch { throw new Error("not JSON"); }
  if (!d || typeof d !== "object" || !Array.isArray(d.incidents)) throw new Error("not an incident feed");
  if (!d.incidents.length) throw new Error("empty feed");
  const rows = d.incidents.map((i) => normalize(host, i)).filter(Boolean);
  if (!rows.length) throw new Error("no usable incidents");
  const oldest = rows.reduce((a, r) => (m.ts(r.created_at) < m.ts(a.created_at) ? r : a));
  return { rows, count: d.incidents.length, oldestCreatedAt: oldest.created_at };
}

// Fingerprint of the slim list. Forge bills KVS writes past 0.1 GB a month and every installation runs this
// collector every 5 minutes, so the list is rewritten only when it changed; the meta row (tens of bytes) every run.
const hashOf = (slimRows) => crypto.createHash("sha1").update(JSON.stringify(slimRows)).digest("hex");

async function collectOne({ host, fetchText, kvs, now }) {
  const text = await fetchText(urlFor(host), { json: true });
  const { rows, count, oldestCreatedAt } = parseFeed(host, text);
  // Slim like panel.js (the KVS value limit is 240 KiB; update texts are not needed for the verdict).
  const slimRows = rows.map(slim);
  const hash = hashOf(slimRows);
  // Only the small meta row is read: reading the list itself every run would spend the KVS read allocation.
  // The hash is stored in meta only after the list write succeeded, so a matching hash means the list is there.
  const before = await kvs.get(liveMetaKey(host));
  if (!before || before.hash !== hash) await kvs.set(liveIncKey(host), slimRows);
  await kvs.set(liveMetaKey(host), { fetchedAt: m.iso(now), oldestCreatedAt, count, hash });
}

// One host failing (network, HTTP, format, KVS) never stops the others; its previous live data stays as it was
// and simply gets too old to be used (panel.LIVE_MAX_AGE_MS).
async function collectAll({ fetchText, kvs, now, hosts = HOSTS }) {
  const res = await Promise.all(hosts.map((host) =>
    collectOne({ host, fetchText, kvs, now }).then(() => ({ host }), (e) => ({ host, error: String((e && e.message) || e) }))));
  return { ok: res.filter((r) => !r.error).map((r) => r.host), failed: res.filter((r) => r.error) };
}

module.exports = { HOSTS, MAX_FEED_BYTES, urlFor, normalize, parseFeed, collectOne, collectAll, liveMetaKey, liveIncKey };
