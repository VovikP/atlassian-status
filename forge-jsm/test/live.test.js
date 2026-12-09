const test = require("node:test");
const assert = require("node:assert/strict");
const { buildPanel, INCIDENTS_URL, COVERAGE_URL, mergeLive, LIVE_MAX_AGE_MS, PAGE_LIMIT } = require("../src/panel");
const { liveMetaKey, liveIncKey } = require("../src/collect");

const GH = "www.githubstatus.com";
const arch = (o) => JSON.stringify({ host: GH, id: "i1", name: "Degraded Actions", impact: "minor", status: "resolved",
  created_at: "2026-11-20T09:00:00.000Z", resolved_at: "2026-11-20T11:00:00.000Z", shortlink: "https://stspg.io/abc", ...o });
const COV = JSON.stringify({ [GH]: { from: "2026-01-01T00:00:00Z", to: "2026-12-08T00:00:00Z" } });
const NOW = Date.parse("2026-12-08T05:00:00Z");
const issue = (created) => ({ summary: "GitHub pushes fail", description: null, created });

function setup(archiveRows = [arch({})], files) {
  const store = new Map();
  const f = {
    store,
    kvs: { get: async (k) => store.get(k), set: async (k, v) => void store.set(k, JSON.parse(JSON.stringify(v))) },
    fetchText: async (url) => {
      const fl = files || { [INCIDENTS_URL]: archiveRows.join("\n"), [COVERAGE_URL]: COV };
      if (!(url in fl)) throw new Error("offline");
      return fl[url];
    },
  };
  return f;
}
const live = (f, rows, meta) => {
  f.store.set(liveIncKey(GH), rows);
  f.store.set(liveMetaKey(GH), meta);
};
const liveRow = (id, created, o = {}) => ({ host: GH, id, name: "L " + id, impact: "minor", status: "resolved", created_at: created, resolved_at: created, ...o });
const ask = (f, created, now = NOW) => buildPanel({ issue: issue(created), kvs: f.kvs, fetchText: f.fetchText, now });

test("baseline without live: ticket after the last archive collection -> NO DATA", async () => {
  const f = setup();
  const r = await ask(f, "2026-12-08T03:00:00.000+0000");
  assert.equal(r.services[0].answer, "NO DATA");
});

test("no hole (oldest live incident is not newer than archive cov.to): cov.to is raised -> NOT IN FEED", async () => {
  const f = setup();
  live(f, [liveRow("n1", "2026-12-07T12:00:00Z")], { fetchedAt: "2026-12-08T04:55:00Z", oldestCreatedAt: "2026-12-07T12:00:00Z", count: 50 });
  const r = await ask(f, "2026-12-08T01:30:00.000+0000");
  assert.equal(r.services[0].answer, "NOT IN FEED");
  assert.equal(r.feedAsOf, "2026-12-08T04:55:00Z");
});

test("no hole: a fresh live incident open at the ticket -> INCIDENT OPEN (resolved_at unknown, open until fetch)", async () => {
  const f = setup();
  live(f, [liveRow("n1", "2026-12-08T02:00:00Z", { status: "investigating", resolved_at: null }), liveRow("o", "2026-12-07T12:00:00Z")],
    { fetchedAt: "2026-12-08T04:55:00Z", oldestCreatedAt: "2026-12-07T12:00:00Z", count: 50 });
  const r = await ask(f, "2026-12-08T03:00:00.000+0000");
  assert.equal(r.services[0].answer, "INCIDENT OPEN");
  assert.equal(r.services[0].incidents[0].name, "L n1");
  assert.equal(r.services[0].incidents[0].until, "2026-12-08T04:55:00Z");
});

test("hole: live feed starts after archive cov.to and is full -> cov.to NOT raised (stays NO DATA)", async () => {
  const f = setup();
  live(f, [liveRow("n1", "2026-12-08T04:00:00Z")], { fetchedAt: "2026-12-08T04:55:00Z", oldestCreatedAt: "2026-12-08T03:30:00Z", count: 50 });
  const r = await ask(f, "2026-12-08T00:30:00.000+0000"); // an incident created 00:00-03:30 may be missing from both sources
  assert.equal(r.services[0].answer, "NO DATA");
  assert.equal(r.feedAsOf, "2026-12-08T00:00:00Z");
});

test("the same feed with fewer than PAGE_LIMIT incidents is the whole history -> raised -> NOT IN FEED", async () => {
  const f = setup();
  live(f, [liveRow("n1", "2026-12-08T04:00:00Z")], { fetchedAt: "2026-12-08T04:55:00Z", oldestCreatedAt: "2026-12-08T03:30:00Z", count: PAGE_LIMIT - 1 });
  const r = await ask(f, "2026-12-08T00:30:00.000+0000");
  assert.equal(r.services[0].answer, "NOT IN FEED");
});

test("hole, whole history, an incident open at the ticket is found", async () => {
  const f = setup();
  live(f, [liveRow("n1", "2026-12-08T02:00:00Z")], { fetchedAt: "2026-12-08T04:55:00Z", oldestCreatedAt: "2026-12-08T01:00:00Z", count: PAGE_LIMIT - 1 });
  const r = await ask(f, "2026-12-08T03:00:00.000+0000");
  assert.equal(r.services[0].answer, "INCIDENT OPEN");
  assert.equal(r.feedAsOf, "2026-12-08T04:55:00Z");
});

test("PAGE_LIMIT is 25 (OpenAI's feed returns 25, the others 50)", () => assert.equal(PAGE_LIMIT, 25));

test("stale live (older than 30 min) does not raise cov.to even without a hole", async () => {
  const f = setup();
  live(f, [liveRow("n1", "2026-12-07T12:00:00Z")], { fetchedAt: "2026-12-08T04:20:00Z", oldestCreatedAt: "2026-12-07T12:00:00Z", count: 50 });
  assert.equal(LIVE_MAX_AGE_MS, 30 * 60000);
  const r = await ask(f, "2026-12-08T01:30:00.000+0000");
  assert.equal(r.services[0].answer, "NO DATA");
  assert.equal(r.feedAsOf, "2026-12-08T00:00:00Z");
});

test("live wins over the archive for the same (host,id): fresh status and resolved_at", async () => {
  const f = setup([arch({ id: "x", status: "investigating", resolved_at: null, created_at: "2026-12-07T23:00:00Z" })]);
  live(f, [liveRow("x", "2026-12-07T23:00:00Z", { name: "Updated name", status: "resolved", resolved_at: "2026-12-07T23:30:00Z" })],
    { fetchedAt: "2026-12-08T04:55:00Z", oldestCreatedAt: "2026-12-07T23:00:00Z", count: 50 });
  const r = await ask(f, "2026-12-08T02:30:00.000+0000");
  // resolved at 23:30 -> not open at 02:30 +- 2 h
  assert.equal(r.services[0].answer, "NOT IN FEED");
});

test("an archive incident still marked open that left the live feed is not kept open until now", async () => {
  const f = setup([arch({ id: "old", status: "investigating", resolved_at: null, created_at: "2026-12-07T10:00:00Z" })]);
  live(f, [liveRow("n1", "2026-12-07T12:00:00Z")], { fetchedAt: "2026-12-08T04:55:00Z", oldestCreatedAt: "2026-12-07T12:00:00Z", count: 50 });
  const r = await ask(f, "2026-12-08T02:30:00.000+0000");
  assert.equal(r.services[0].answer, "NOT IN FEED"); // open-ended only up to the archive's last sight, 2026-12-08T00:00
});

test("malformed live data is ignored, never a crash", async () => {
  for (const [rows, meta] of [
    ["x", { fetchedAt: "2026-12-08T04:55:00Z", oldestCreatedAt: "2026-12-07T12:00:00Z", count: 50 }],
    [[liveRow("a", "2026-12-07T12:00:00Z")], { fetchedAt: "nope", oldestCreatedAt: "2026-12-07T12:00:00Z", count: 50 }],
    [[{ host: GH, id: "b", created_at: "nope" }], { fetchedAt: "2026-12-08T04:55:00Z", oldestCreatedAt: "bad", count: 50 }],
    [[liveRow("a", "2026-12-07T12:00:00Z")], { fetchedAt: "2026-12-08T04:55:00Z", oldestCreatedAt: "2026-12-07T12:00:00Z", count: "many" }],
    [[liveRow("a", "2026-12-07T12:00:00Z")], { fetchedAt: "2026-12-08T09:00:00Z", oldestCreatedAt: "2026-12-07T12:00:00Z", count: 50 }], // from the future
  ]) {
    const f = setup();
    live(f, rows, meta);
    const r = await ask(f, "2026-12-08T03:00:00.000+0000");
    assert.equal(r.services[0].answer, "NO DATA");
    assert.equal(r.feedAsOf, "2026-12-08T00:00:00Z");
  }
});

test("live data for a host without archive coverage does not invent coverage", async () => {
  const f = setup([arch({})], { [INCIDENTS_URL]: arch({}), [COVERAGE_URL]: JSON.stringify({}) });
  live(f, [liveRow("n1", "2026-12-07T12:00:00Z")], { fetchedAt: "2026-12-08T04:55:00Z", oldestCreatedAt: "2026-12-07T12:00:00Z", count: 50 });
  const r = await ask(f, "2026-12-08T03:00:00.000+0000");
  assert.equal(r.services[0].answer, "NO DATA");
});

test("mergeLive does not mutate the cached feed objects", async () => {
  const feed = { incidents: [{ host: GH, id: "i1", created_at: "2026-11-20T09:00:00Z", status: "investigating" }], cov: { [GH]: { from: "2026-01-01T00:00:00Z", to: "2026-12-08T00:00:00Z" } } };
  const f = setup();
  live(f, [liveRow("n1", "2026-12-07T12:00:00Z")], { fetchedAt: "2026-12-08T04:55:00Z", oldestCreatedAt: "2026-12-07T12:00:00Z", count: 50 });
  const out = await mergeLive({ feed, kvs: f.kvs, hosts: [GH], now: NOW });
  assert.equal(feed.cov[GH].to, "2026-12-08T00:00:00Z");
  assert.equal(feed.incidents[0].left_feed_at, undefined);
  assert.equal(out.cov[GH].to, "2026-12-08T04:55:00Z");
});

test("hole: a feed of exactly PAGE_LIMIT incidents (OpenAI's page size) is never taken for the whole history", async () => {
  const f = setup();
  live(f, [liveRow("n1", "2026-12-08T04:00:00Z")], { fetchedAt: "2026-12-08T04:55:00Z", oldestCreatedAt: "2026-12-08T03:30:00Z", count: PAGE_LIMIT });
  const r = await ask(f, "2026-12-08T00:30:00.000+0000");
  assert.notEqual(r.services[0].answer, "NOT IN FEED");
  assert.equal(r.feedAsOf, "2026-12-08T00:00:00Z");
});

test("an old live read never overrides a newer archive row (collector down for hours)", async () => {
  const f = setup([arch({ id: "i1", created_at: "2026-12-07T21:00:00Z", started_at: "2026-12-07T21:00:00Z", resolved_at: "2026-12-07T23:00:00Z", status: "resolved" })]);
  live(f, [liveRow("i1", "2026-12-07T21:00:00Z", { status: "investigating", resolved_at: null })],
    { fetchedAt: "2026-12-07T20:00:00Z", oldestCreatedAt: "2026-12-07T21:00:00Z", count: 50 });
  const r = await ask(f, "2026-12-07T23:30:00.000+0000");
  assert.equal(r.services[0].incidents[0].status, "resolved");
  assert.equal(r.services[0].incidents[0].until, "2026-12-07T23:00:00Z");
});
