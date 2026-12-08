// Panel logic with injected dependencies (no @forge/* imports), so it is testable offline.
const m = require("./match");

const BASE = "https://raw.githubusercontent.com/VovikP/atlassian-status/master/providers/";
const INCIDENTS_URL = BASE + "incidents.jsonl"; // fixed URLs: nothing from the request is ever put in a URL
const COVERAGE_URL = BASE + "coverage.json";
const TTL_MS = 60 * 60 * 1000; // collect runs about hourly; one hour is fresh enough
const MAX_BYTES = 8 * 1024 * 1024;
const MAX_TEXT = 20000; // request text considered for detection
const META_KEY = "feed:v1:meta";
const chunkKey = (host) => "feed:v1:inc:" + host;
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

// issue = {summary, description (string or ADF), created}
async function buildPanel({ issue, kvs, fetchText, now }) {
  const text = (String(issue.summary || "") + "\n" + (typeof issue.description === "string"
    ? issue.description : m.adfText(issue.description))).slice(0, MAX_TEXT);
  const services = m.detectServices(text);
  if (!services.length) return { services: [], covered: Object.keys(m.SERVICES) };
  const created = m.ts(issue.created);
  let feed;
  try {
    feed = await loadFeed({ kvs, fetchText, now, hosts: services.map((s) => m.SERVICES[s]) });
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
    return {
      service: s, host, answer: v.answer, reason: v.reason,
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

module.exports = { INCIDENTS_URL, COVERAGE_URL, TTL_MS, MAX_BYTES, loadFeed, buildPanel, parseJsonl };
