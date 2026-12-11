const test = require("node:test");
const assert = require("node:assert/strict");
const { normalize, parseFeed, collectAll, HOSTS, urlFor, liveMetaKey, liveIncKey, MAX_FEED_BYTES } = require("../src/collect");
const m = require("../src/match");

const GH = "www.githubstatus.com";
// Shape of a real https://<host>/api/v2/incidents.json entry (Statuspage v2), trimmed.
const sp = (id, created, o = {}) => ({
  id, name: "Disruption with GitHub Actions", status: "resolved", impact: "critical",
  created_at: created, started_at: created, resolved_at: "2026-12-07T20:09:21.968Z",
  shortlink: "https://stspg.io/" + id, page_id: "p1",
  components: [{ id: "c1", name: "Actions", status: "operational" }, { id: "c2", name: "Pages" }],
  incident_updates: [
    { id: "u2", status: "resolved", body: "This incident\n has been   resolved.", created_at: "2026-12-07T20:09:21.968Z" },
    { id: "u1", status: "investigating", body: "We are investigating.", created_at: created },
  ], ...o,
});
const feed = (incidents) => JSON.stringify({ page: { id: "p1" }, incidents });

function fakes(responses) {
  const store = new Map();
  const calls = [];
  return {
    store, calls,
    kvs: { get: async (k) => store.get(k), set: async (k, v) => void store.set(k, JSON.parse(JSON.stringify(v))) },
    fetchText: async (url) => {
      calls.push(url);
      const r = responses[url];
      if (r === undefined) throw new Error("offline");
      if (r instanceof Error) throw r;
      return r;
    },
  };
}

test("HOSTS are exactly the 12 providers.SERVICES hosts and URLs are the ones providers.py reads", () => {
  assert.deepEqual(HOSTS, Object.values(m.SERVICES));
  assert.equal(HOSTS.length, 12);
  assert.equal(urlFor(GH), "https://www.githubstatus.com/api/v2/incidents.json");
});

test("normalize gives the incidents.jsonl row of collect.v2_record", () => {
  const r = normalize(GH, sp("abc", "2026-12-07T19:29:21.279Z"));
  assert.deepEqual(r, {
    host: GH, id: "abc", name: "Disruption with GitHub Actions", impact: "critical", status: "resolved",
    created_at: "2026-12-07T19:29:21.279Z", started_at: "2026-12-07T19:29:21.279Z",
    resolved_at: "2026-12-07T20:09:21.968Z", shortlink: "https://stspg.io/abc",
    components: ["Actions", "Pages"],
    updates: [
      { at: "2026-12-07T20:09:21.968Z", status: "resolved", body: "This incident has been resolved." },
      { at: "2026-12-07T19:29:21.279Z", status: "investigating", body: "We are investigating." },
    ],
    source: "v2",
  });
});

test("normalize drops entries match.js could not parse (no id, no or broken created_at)", () => {
  assert.equal(normalize(GH, sp("", "2026-12-07T19:29:21Z")), null);
  assert.equal(normalize(GH, sp("a", null)), null);
  assert.equal(normalize(GH, sp("a", "yesterday")), null);
  assert.equal(normalize(GH, "x"), null);
  // a broken optional timestamp becomes null instead of crashing span() later
  const r = normalize(GH, sp("a", "2026-12-07T19:29:21Z", { resolved_at: "garbage", started_at: "nope" }));
  assert.equal(r.resolved_at, null);
  assert.equal(r.started_at, null);
});

test("normalized rows go through match.verdict unchanged", () => {
  const r = normalize(GH, sp("a", "2026-12-07T19:29:21Z"));
  const cov = { [GH]: { from: "2026-01-01T00:00:00Z", to: "2026-12-08T00:00:00Z" } };
  const v = m.verdict(GH, m.ts("2026-12-07T20:00:00Z"), m.ts("2026-12-07T20:00:00Z"), null, [r], cov);
  assert.equal(v.answer, "INCIDENT OPEN");
});

test("parseFeed: counts, oldest created_at, rejects non-feed JSON", () => {
  const p = parseFeed(GH, feed([sp("a", "2026-12-07T10:00:00Z"), sp("b", "2026-12-05T10:00:00Z"), { id: "bad" }]));
  assert.equal(p.rows.length, 2);
  assert.equal(p.count, 3); // what the page returned, bad entries included: used for the "whole history" test
  assert.equal(p.oldestCreatedAt, "2026-12-05T10:00:00Z");
  assert.throws(() => parseFeed(GH, "<html>"));
  assert.throws(() => parseFeed(GH, "[]"));
  assert.throws(() => parseFeed(GH, JSON.stringify({ incidents: "x" })));
  assert.throws(() => parseFeed(GH, feed([])), /empty/);
  assert.throws(() => parseFeed(GH, feed([{ id: "bad" }])), /no usable/);
});

test("collectAll writes slim incidents and live:<host> for every host that answered", async () => {
  const now = Date.parse("2026-12-09T10:00:00Z");
  const f = fakes({ [urlFor(GH)]: feed([sp("a", "2026-12-07T10:00:00Z"), sp("b", "2026-12-08T10:00:00Z")]) });
  const res = await collectAll({ fetchText: f.fetchText, kvs: f.kvs, now });
  assert.deepEqual(res.ok, [GH]);
  assert.equal(res.failed.length, 11);
  const meta = f.store.get(liveMetaKey(GH));
  assert.deepEqual({ ...meta, hash: undefined }, { fetchedAt: "2026-12-09T10:00:00Z", oldestCreatedAt: "2026-12-07T10:00:00Z", count: 2, hash: undefined });
  assert.match(meta.hash, /^[0-9a-f]{40}$/);
  const inc = f.store.get(liveIncKey(GH));
  assert.equal(inc.length, 2);
  assert.ok(!("updates" in inc[0]) && !("components" in inc[0]), "slim like panel.js");
  assert.equal(inc[0].shortlink, "https://stspg.io/a");
});

test("one host failing does not stop the others and keeps its old live data", async () => {
  const now = Date.parse("2026-12-09T10:00:00Z");
  const CF = "www.cloudflarestatus.com";
  const f = fakes({
    [urlFor(GH)]: new Error("HTTP 503"),
    [urlFor(CF)]: feed([sp("c", "2026-12-08T10:00:00Z")]),
  });
  const old = { fetchedAt: "2026-12-09T09:00:00Z", oldestCreatedAt: "2026-12-01T00:00:00Z", count: 40 };
  f.store.set(liveMetaKey(GH), old);
  const res = await collectAll({ fetchText: f.fetchText, kvs: f.kvs, now });
  assert.ok(res.ok.includes(CF));
  assert.ok(res.failed.some((x) => x.host === GH && /503/.test(x.error)));
  assert.deepEqual(f.store.get(liveMetaKey(GH)), old);
  assert.ok(f.store.has(liveMetaKey(CF)));
});

test("an answer that is not a feed (HTML, empty list) is a failure and writes nothing", async () => {
  const f = fakes({ [urlFor(GH)]: "<html>rate limited</html>", [urlFor("www.cloudflarestatus.com")]: feed([]) });
  const res = await collectAll({ fetchText: f.fetchText, kvs: f.kvs, now: 1 });
  assert.equal(res.ok.length, 0);
  assert.equal(f.store.size, 0);
});

test("oversized answer is refused", async () => {
  const f = fakes({ [urlFor(GH)]: " ".repeat(MAX_FEED_BYTES + 1) });
  const res = await collectAll({ fetchText: f.fetchText, kvs: f.kvs, now: 1, hosts: [GH] });
  assert.match(res.failed[0].error, /too large/);
  assert.equal(f.store.size, 0);
});

test("a failing kvs write for one host is a failure of that host only", async () => {
  const CF = "www.cloudflarestatus.com";
  const f = fakes({ [urlFor(GH)]: feed([sp("a", "2026-12-07T10:00:00Z")]), [urlFor(CF)]: feed([sp("c", "2026-12-07T10:00:00Z")]) });
  const set = f.kvs.set;
  f.kvs.set = async (k, v) => { if (k.includes(GH)) throw new Error("quota"); return set(k, v); };
  const res = await collectAll({ fetchText: f.fetchText, kvs: f.kvs, now: 1, hosts: [GH, CF] });
  assert.deepEqual(res.ok, [CF]);
  assert.equal(res.failed[0].host, GH);
});

test("only the 12 fixed URLs are requested; nothing but the vendor URL goes out", async () => {
  const f = fakes({});
  await collectAll({ fetchText: f.fetchText, kvs: f.kvs, now: 1 });
  assert.deepEqual(f.calls.sort(), HOSTS.map(urlFor).sort());
});

test("manifest: egress = raw.githubusercontent.com + exactly the 12 hosts, a fiveMinute scheduledTrigger, scopes unchanged", () => {
  const y = require("node:fs").readFileSync(require("node:path").join(__dirname, "..", "manifest.yml"), "utf8");
  const addrs = [...y.matchAll(/- address: (\S+)/g)].map((x) => x[1]);
  assert.deepEqual(addrs.slice(1).sort(), HOSTS.map((h) => new URL(urlFor(h)).host).sort());
  assert.equal(addrs.length, 13);
  assert.ok(addrs.includes("www.zoomstatus.com") && !addrs.includes("status.zoom.us"));
  assert.equal(addrs[0], "raw.githubusercontent.com");
  assert.match(y, /scheduledTrigger:\s*\n\s*- key: \S+\s*\n\s*function: collector\s*\n\s*interval: fiveMinute/);
  assert.deepEqual([...y.matchAll(/^\s+- ((?:read|write|storage|manage)[\w:.-]+)$/gm)].map((x) => x[1]), ["read:jira-work", "storage:app"]);
});

test("zoom: status.zoom.us redirects, so the feed is read from www.zoomstatus.com but stored under the host key status.zoom.us", async () => {
  const Z = "status.zoom.us";
  assert.equal(urlFor(Z), "https://www.zoomstatus.com/api/v2/incidents.json");
  const f = fakes({ [urlFor(Z)]: feed([sp("z1", "2026-12-08T10:00:00Z")]) });
  const res = await collectAll({ fetchText: f.fetchText, kvs: f.kvs, now: Date.parse("2026-12-09T10:00:00Z"), hosts: [Z] });
  assert.deepEqual(res.ok, [Z]);
  assert.equal(f.store.get(liveIncKey(Z))[0].host, Z);
  assert.deepEqual(f.calls, ["https://www.zoomstatus.com/api/v2/incidents.json"]);
});

// Forge bills KVS writes past 0.1 GB a month, and every installation runs its own collector every 5 minutes:
// the incident list may only be rewritten when it changed; the small meta row is written every run.
function countingKvs(f) {
  const writes = [];
  const set = f.kvs.set;
  f.kvs.set = async (k, v) => { writes.push(k); return set(k, v); };
  return writes;
}

test("an unchanged feed does not rewrite the incident list, only the small meta row", async () => {
  const body = feed([sp("a", "2026-12-07T10:00:00Z"), sp("b", "2026-12-08T10:00:00Z")]);
  const f = fakes({ [urlFor(GH)]: body });
  await collectAll({ fetchText: f.fetchText, kvs: f.kvs, now: Date.parse("2026-12-09T10:00:00Z"), hosts: [GH] });
  const writes = countingKvs(f);
  await collectAll({ fetchText: f.fetchText, kvs: f.kvs, now: Date.parse("2026-12-09T10:05:00Z"), hosts: [GH] });
  assert.deepEqual(writes, [liveMetaKey(GH)]);
  assert.equal(f.store.get(liveMetaKey(GH)).fetchedAt, "2026-12-09T10:05:00Z", "freshness still advances");
  assert.equal(f.store.get(liveIncKey(GH)).length, 2, "previous list kept");
});

test("a changed feed rewrites the incident list", async () => {
  const responses = { [urlFor(GH)]: feed([sp("a", "2026-12-07T10:00:00Z")]) };
  const f = fakes(responses);
  await collectAll({ fetchText: f.fetchText, kvs: f.kvs, now: 1, hosts: [GH] });
  responses[urlFor(GH)] = feed([sp("a", "2026-12-07T10:00:00Z"), sp("n", "2026-12-09T10:00:00Z", { status: "investigating" })]);
  const writes = countingKvs(f);
  await collectAll({ fetchText: f.fetchText, kvs: f.kvs, now: 2, hosts: [GH] });
  assert.deepEqual(writes.sort(), [liveIncKey(GH), liveMetaKey(GH)].sort());
  assert.equal(f.store.get(liveIncKey(GH)).length, 2);
});

test("a status change inside an existing incident counts as a change", async () => {
  const responses = { [urlFor(GH)]: feed([sp("a", "2026-12-07T10:00:00Z", { status: "investigating", resolved_at: null })]) };
  const f = fakes(responses);
  await collectAll({ fetchText: f.fetchText, kvs: f.kvs, now: 1, hosts: [GH] });
  responses[urlFor(GH)] = feed([sp("a", "2026-12-07T10:00:00Z")]);
  const writes = countingKvs(f);
  await collectAll({ fetchText: f.fetchText, kvs: f.kvs, now: 2, hosts: [GH] });
  assert.ok(writes.includes(liveIncKey(GH)));
  assert.equal(f.store.get(liveIncKey(GH))[0].status, "resolved");
});

test("a failed list write does not store the new hash, so the next run writes the list again", async () => {
  const responses = { [urlFor(GH)]: feed([sp("a", "2026-12-07T10:00:00Z")]) };
  const f = fakes(responses);
  await collectAll({ fetchText: f.fetchText, kvs: f.kvs, now: 1, hosts: [GH] });
  responses[urlFor(GH)] = feed([sp("a", "2026-12-07T10:00:00Z"), sp("n", "2026-12-09T10:00:00Z")]);
  const set = f.kvs.set;
  f.kvs.set = async (k, v) => { if (k === liveIncKey(GH)) throw new Error("quota"); return set(k, v); };
  const res = await collectAll({ fetchText: f.fetchText, kvs: f.kvs, now: 2, hosts: [GH] });
  assert.equal(res.failed.length, 1);
  f.kvs.set = set;
  await collectAll({ fetchText: f.fetchText, kvs: f.kvs, now: 3, hosts: [GH] });
  assert.equal(f.store.get(liveIncKey(GH)).length, 2);
});

test("a run reads only the small meta row, never the incident list", async () => {
  const f = fakes({ [urlFor(GH)]: feed([sp("a", "2026-12-07T10:00:00Z")]) });
  const reads = [];
  const get = f.kvs.get;
  f.kvs.get = async (k) => { reads.push(k); return get(k); };
  await collectAll({ fetchText: f.fetchText, kvs: f.kvs, now: 1, hosts: [GH] });
  await collectAll({ fetchText: f.fetchText, kvs: f.kvs, now: 2, hosts: [GH] });
  assert.deepEqual(reads, [liveMetaKey(GH), liveMetaKey(GH)]);
});
