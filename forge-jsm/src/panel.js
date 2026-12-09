// Panel logic with injected dependencies (no @forge/* imports), so it is testable offline.
const m = require("./match");

const BASE = "https://raw.githubusercontent.com/VovikP/atlassian-status/master/providers/";
const INCIDENTS_URL = BASE + "incidents.jsonl"; // fixed URLs: nothing from the request is ever put in a URL
const COVERAGE_URL = BASE + "coverage.json";
const TTL_MS = 60 * 60 * 1000; // closed window: the record around the request no longer changes much
const PENDING_TTL_MS = 5 * 60 * 1000; // open window (request younger than LAG): re-read often, so a new collection shows within minutes
const MAX_BYTES = 8 * 1024 * 1024;
const MAX_TEXT = 20000; // request text considered for detection
const META_KEY = "feed:v1:meta";
const chunkKey = (host) => "feed:v1:inc:" + host;
// Fresh incidents written by collect.js (scheduled trigger), per host: live:<host> = {fetchedAt, oldestCreatedAt, count}
const liveMetaKey = (host) => "live:" + host;
const liveIncKey = (host) => "live:inc:" + host;
const LIVE_MAX_AGE_MS = 30 * 60 * 1000; // an older live read is not used to raise coverage
const PAGE_LIMIT = 25; // smallest page size seen (OpenAI 25, the others 50): a feed shorter than this is the whole history
// Per-host chunks stay far below the 240 KiB KVS value limit (about 25 KB each today).
const KEEP = ["host", "id", "name", "impact", "status", "created_at", "started_at", "resolved_at", "left_feed_at", "shortlink"];

function slim(row) {
  const o = {};
  for (const k of KEEP) if (row[k] !== undefined && row[k] !== null) o[k] = row[k];
  return o;
}

function parseJsonl(text) {
  const rows = [];
  for (const line of text.split("\n")) {
    if (!line.trim()) continue;
    try {
      const r = JSON.parse(line);
      if (r && typeof r.host === "string" && typeof r.created_at === "string") rows.push(slim(r));
    } catch { /* skip a broken line */ }
  }
  return rows;
}

// Returns {incidents, cov, fetchedAt, stale}. Throws only when there is neither a fresh download nor a cache.
async function loadFeed({ kvs, fetchText, now, hosts, ttlMs = TTL_MS }) {
  const meta = await kvs.get(META_KEY);
  const readCache = async (stale) => {
    const incidents = [];
    for (const h of hosts) {
      const chunk = await kvs.get(chunkKey(h));
      // A missing chunk must not read as "no incidents": that would turn into a false NOT IN FEED.
      if (!Array.isArray(chunk)) throw new Error("cache incomplete");
      incidents.push(...chunk);
    }
    return { incidents, cov: meta.cov, fetchedAt: meta.fetchedAt, stale };
  };
  if (meta && now - meta.fetchedAt < ttlMs) {
    try { return await readCache(false); } catch { /* incomplete cache: download again */ }
  }
  try {
    const [incText, covText] = await Promise.all([fetchText(INCIDENTS_URL), fetchText(COVERAGE_URL)]);
    const cov = JSON.parse(covText);
    if (!cov || typeof cov !== "object" || Array.isArray(cov)) throw new Error("coverage.json is not an object");
    const rows = parseJsonl(incText);
    // The real file holds hundreds of incidents; an empty result is a bad download, not an empty feed.
    if (!rows.length) throw new Error("no incidents parsed");
    const byHost = {};
    for (const r of rows) (byHost[r.host] ||= []).push(r);
    await Promise.all(Object.values(m.SERVICES).map((h) => kvs.set(chunkKey(h), byHost[h] || [])));
    await kvs.set(META_KEY, { fetchedAt: now, cov });
    return { incidents: rows.filter((r) => hosts.includes(r.host)), cov, fetchedAt: now, stale: false };
  } catch (e) {
    if (meta) return readCache(true);
    throw e;
  }
}

// Archive (GitHub files, written every ~12 h) + live (collect.js, every 5 min).
// Incidents: union by (host,id); the live version wins (fresher status / resolved_at).
// Coverage: providers.py only promises "every incident created after cov.from, until cov.to".
// cov[host].to is raised to live.fetchedAt ONLY if all of these hold, otherwise it stays as in the archive:
//   1. the archive has coverage for the host (live never creates coverage or moves cov.from);
//   2. the live read is at most LIVE_MAX_AGE_MS old and not from the future;
//   3. there is no hole between archive and live: the oldest incident in the live feed was created at or
//      before the archive's cov.to (the feed holds the latest 25-50 incidents, so then every incident created
//      after cov.to is in it), OR the feed has fewer than PAGE_LIMIT incidents (it is the whole history).
// An archive incident still open that is absent from the live feed is capped at the archive's cov.to
// (left_feed_at), as providers.py does for incidents that left a feed: it is not stretched to the new cov.to.
// Never mutates its input (the arrays and objects may be shared with the KVS-backed cache).
async function mergeLive({ feed, kvs, hosts, now }) {
  const cov = { ...feed.cov };
  let incidents = feed.incidents;
  for (const host of hosts) {
    let meta, rows;
    try {
      meta = await kvs.get(liveMetaKey(host));
      rows = await kvs.get(liveIncKey(host));
      if (!meta || !Array.isArray(rows)) continue;
      const fetched = m.ts(meta.fetchedAt);
      const oldest = m.ts(meta.oldestCreatedAt);
      if (!Number.isInteger(meta.count) || meta.count < 1) continue;
      rows = rows.filter((r) => r && r.host === host && typeof r.id === "string" && typeof r.created_at === "string")
        .map((r) => { m.span(r); return slim(r); }); // span() throws on an unparsable timestamp: drop all or nothing
      const base = cov[host];
      const fresh = fetched <= now + 60000 && now - fetched <= LIVE_MAX_AGE_MS;
      // A stale live read, or one older than the archive collection, must not override archive rows (e.g. an
      // incident the archive already shows resolved): the archive alone answers.
      if (!fresh || (base && fetched <= m.ts(base.to))) continue;
      const noHole = base &&(oldest <= m.ts(base.to) || meta.count < PAGE_LIMIT);
      const raise = fresh && noHole && fetched > m.ts(base.to);
      const liveIds = new Set(rows.map((r) => r.id));
      incidents = incidents.filter((i) => i.host !== host || !liveIds.has(i.id)).map((i) =>
        raise && i.host === host && m.OPEN.includes(i.status) && !i.left_feed_at ? { ...i, left_feed_at: base.to } : i)
        .concat(rows);
      if (raise) cov[host] = { ...base, to: m.iso(fetched) };
    } catch { /* bad live data for this host: the archive alone answers, as before */ }
  }
  return { ...feed, incidents, cov };
}

// A fresh request: the two hours after it are not collected yet, so providers.verdict says NO DATA
// ("the last collection was ..."). The answer stays NO DATA; the panel only says it in words a
// support agent can act on: nothing declared as of the last collection, final answer after the window.
function pending(service, host, created, v, feed) {
  const c = feed.cov[host];
  if (v.answer !== "NO DATA" || !c) return null;
  const first = m.ts(c.from);
  const last = m.ts(c.to);
  if (created - m.LAG < first + m.margin(host, feed.incidents) || created + m.LAG <= last) return null;
  const mins = Math.round(Math.abs(created - last) / 60000);
  const rel = last <= created ? `${mins} min before this request` : `${mins} min after this request`;
  const finalAfter = m.iso(created + m.LAG);
  return {
    pending: { asOf: m.iso(last), minutesBefore: last <= created ? mins : -mins, finalAfter },
    reason: `${service} declared no incident in our last collection, ${m.iso(last)} (${rel}). ` +
      `A final answer needs the record up to ${finalAfter}; open this panel again after that.`,
  };
}

// issue = {summary, description (string or ADF), created}
async function buildPanel({ issue, kvs, fetchText, now }) {
  const text = (String(issue.summary || "") + "\n" + (typeof issue.description === "string"
    ? issue.description : m.adfText(issue.description))).slice(0, MAX_TEXT);
  const services = m.detectServices(text);
  if (!services.length) return { services: [], covered: Object.keys(m.SERVICES) };
  const created = m.ts(issue.created);
  let feed;
  try {
    // The verdict of a young request still moves with every collection: keep the cache short while its window is open.
    const ttlMs = now < created + m.LAG ? PENDING_TTL_MS : TTL_MS;
    const hosts = services.map((s) => m.SERVICES[s]);
    feed = await mergeLive({ feed: await loadFeed({ kvs, fetchText, now, hosts, ttlMs }), kvs, hosts, now });
  } catch {
    return {
      services: services.map((s) => ({
        service: s, host: m.SERVICES[s], answer: "NO DATA", reason: "the incident feed could not be downloaded", incidents: [],
      })),
      notProof: m.NOT_PROOF,
    };
  }
  const out = services.map((s) => {
    const host = m.SERVICES[s];
    // The window is the moment the request was created; verdict adds the two hours of slack.
    const v = m.verdict(host, created, created, null, feed.incidents, feed.cov);
    const p = pending(s, host, created, v, feed);
    return {
      service: s, host, answer: v.answer, reason: p ? p.reason : v.reason,
      ...(p ? { display: "NOTHING DECLARED YET", pending: p.pending } : {}),
      note: v.answer === "NOT IN FEED" ? m.NOT_IN_FEED_NOTE : null,
      incidents: v.found.map((i) => ({
        name: i.name, status: i.status, impact: i.impact || null,
        published: i.created_at, opened: m.iso(m.span(i)[0]), until: m.iso(m.endOf(i, feed.cov)),
        url: m.safeUrl(i.shortlink),
      })),
      source: `https://${host}/api/v2/incidents.json`,
    };
  });
  const first = feed.cov[m.SERVICES[services[0]]];
  return { services: out, notProof: m.NOT_PROOF, created: m.iso(created), feedAsOf: first ? first.to : null, stale: feed.stale };
}

module.exports = {
  INCIDENTS_URL, COVERAGE_URL, TTL_MS, PENDING_TTL_MS, MAX_BYTES, LIVE_MAX_AGE_MS, PAGE_LIMIT,
  liveMetaKey, liveIncKey, slim, loadFeed, mergeLive, buildPanel, parseJsonl,
};
