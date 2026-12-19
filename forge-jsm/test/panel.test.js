const test = require("node:test");
const assert = require("node:assert/strict");
const { buildPanel, loadFeed, INCIDENTS_URL, COVERAGE_URL } = require("../src/panel");

const GH = "www.githubstatus.com";
const row = (o) => JSON.stringify({ host: GH, id: "i1", name: "Degraded Actions", impact: "minor", status: "resolved",
  created_at: "2026-11-20T09:00:00.000Z", resolved_at: "2026-11-20T11:00:00.000Z",
  shortlink: "https://stspg.io/abc", updates: [{ body: "SECRET-BODY" }], components: ["x"], ...o });
const COV = JSON.stringify({ [GH]: { from: "2026-01-01T00:00:00Z", to: "2026-12-08T00:00:00Z" } });

function fakes(files = { [INCIDENTS_URL]: row({}) + "\nnot json\n", [COVERAGE_URL]: COV }) {
  const store = new Map();
  const calls = [];
  return {
    store, calls,
    kvs: { get: async (k) => store.get(k), set: async (k, v) => void store.set(k, JSON.parse(JSON.stringify(v))) },
    fetchText: async (url) => { calls.push(url); if (!(url in files)) throw new Error("offline"); return files[url]; },
  };
}
const issue = (o) => ({ summary: "GitHub pushes fail", description: null, created: "2026-11-20T10:00:00.000+0000", ...o });

test("no vendor in the text -> no services, no network", async () => {
  const f = fakes();
  const r = await buildPanel({ issue: issue({ summary: "Printer broken" }), ...f, now: 1 });
  assert.deepEqual(r.services, []);
  assert.deepEqual(r.covered, ["github", "cloudflare", "openai", "claude", "vercel", "hubspot", "discord", "zoom", "digitalocean", "shopify", "zid", "xendit", "tabby", "omise", "kintone", "sansan", "tosspayments"]);
  assert.equal(f.calls.length, 0);
});

test("a vendor-less request lists the 17 covered services", async () => {
  const f = fakes();
  const r = await buildPanel({ issue: issue({ summary: "Slack is slow" }), ...f, now: 1 });
  assert.equal(r.covered.length, 17);
});

test("incident open at creation -> INCIDENT OPEN with name, published, link and the caveat", async () => {
  const f = fakes();
  const r = await buildPanel({ issue: issue({}), ...f, now: Date.parse("2026-12-08T05:00:00Z") });
  const s = r.services[0];
  assert.equal(s.answer, "INCIDENT OPEN");
  assert.equal(s.incidents[0].name, "Degraded Actions");
  assert.equal(s.incidents[0].published, "2026-11-20T09:00:00.000Z");
  assert.equal(s.incidents[0].url, "https://stspg.io/abc");
  assert.equal(r.notProof, "An incident open at the same time is not proof of the same failure.");
});

test("no incident -> NOT IN FEED with its note", async () => {
  const f = fakes();
  const r = await buildPanel({ issue: issue({ created: "2026-11-25T10:00:00.000+0100" }), ...f, now: Date.parse("2026-12-08T05:00:00Z") });
  assert.equal(r.services[0].answer, "NOT IN FEED");
  assert.equal(r.services[0].note, "The feed has no such incident. The page may still have shown a problem without one.");
});

test("request created after the last collection -> NO DATA with reason", async () => {
  const f = fakes();
  const r = await buildPanel({ issue: issue({ created: "2026-12-08T03:00:00.000+0000" }), ...f, now: Date.parse("2026-12-08T05:00:00Z") });
  assert.equal(r.services[0].answer, "NO DATA");
  assert.match(r.services[0].reason, /last collection, 2026-12-08T00:00:00Z \(180 min before this request\)/);
});

test("description in ADF is searched too", async () => {
  const f = fakes();
  const adf = { type: "doc", content: [{ type: "paragraph", content: [{ type: "text", text: "after the Cloudflare change" }] }] };
  const r = await buildPanel({ issue: issue({ summary: "site down", description: adf }), ...f, now: Date.parse("2026-12-08T05:00:00Z") });
  assert.equal(r.services[0].service, "cloudflare");
  assert.equal(r.services[0].answer, "NO DATA"); // host not in the fixture coverage
});

test("only fixed URLs are fetched and nothing from the request leaves", async () => {
  const f = fakes();
  await buildPanel({ issue: issue({ summary: "GitHub API secret-customer-name" }), ...f, now: Date.parse("2026-12-08T05:00:00Z") });
  assert.deepEqual(f.calls.sort(), [COVERAGE_URL, INCIDENTS_URL].sort());
  assert.ok(f.calls.every((u) => u.startsWith("https://raw.githubusercontent.com/VovikP/atlassian-status/master/providers/")));
});

test("cache: second call within TTL does not fetch; update bodies are not cached", async () => {
  const f = fakes();
  const now = Date.parse("2026-12-08T05:00:00Z");
  await buildPanel({ issue: issue({}), ...f, now });
  assert.equal(f.calls.length, 2);
  await buildPanel({ issue: issue({}), ...f, now: now + 60000 });
  assert.equal(f.calls.length, 2);
  assert.ok(!JSON.stringify([...f.store.values()]).includes("SECRET-BODY"));
  await buildPanel({ issue: issue({}), ...f, now: now + 2 * 3600000 });
  assert.equal(f.calls.length, 4);
});

test("download fails with a cache -> stale data is used", async () => {
  const f = fakes();
  const now = Date.parse("2026-12-08T05:00:00Z");
  await buildPanel({ issue: issue({}), ...f, now });
  const broken = { ...f, fetchText: async () => { throw new Error("down"); } };
  const r = await buildPanel({ issue: issue({}), ...broken, now: now + 5 * 3600000 });
  assert.equal(r.stale, true);
  assert.equal(r.services[0].answer, "INCIDENT OPEN");
});

test("download fails with no cache -> NO DATA, not a crash", async () => {
  const f = fakes({});
  const r = await buildPanel({ issue: issue({}), ...f, now: 1 });
  assert.equal(r.services[0].answer, "NO DATA");
  assert.match(r.services[0].reason, /could not be downloaded/);
});

test("a link that is not http(s) is dropped", async () => {
  const f = fakes({ [INCIDENTS_URL]: row({ shortlink: "javascript:alert(1)" }), [COVERAGE_URL]: COV });
  const r = await buildPanel({ issue: issue({}), ...f, now: Date.parse("2026-12-08T05:00:00Z") });
  assert.equal(r.services[0].incidents[0].url, null);
});

test("loadFeed rejects a coverage file that is not an object", async () => {
  const f = fakes({ [INCIDENTS_URL]: "", [COVERAGE_URL]: "[1]" });
  await assert.rejects(loadFeed({ kvs: f.kvs, fetchText: f.fetchText, now: 1, hosts: [GH] }));
});

// ---- review fixes --------------------------------------------------------
const NOW = Date.parse("2026-12-08T05:00:00Z");

test("a 200 answer with no parsable incidents is not cached as an empty feed", async () => {
  const f = fakes({ [INCIDENTS_URL]: "<html>rate limited</html>", [COVERAGE_URL]: COV });
  const r = await buildPanel({ issue: issue({}), ...f, now: NOW });
  assert.equal(r.services[0].answer, "NO DATA");
  assert.equal(f.store.size, 0);
});

test("a missing cached chunk is refetched, never read as an empty feed", async () => {
  const f = fakes();
  await buildPanel({ issue: issue({}), ...f, now: NOW });
  f.store.delete("feed:v1:inc:" + GH);
  const r = await buildPanel({ issue: issue({}), ...f, now: NOW + 1000 });
  assert.equal(r.services[0].answer, "INCIDENT OPEN");
});

test("a missing chunk with no network gives NO DATA, not NOT IN FEED", async () => {
  const f = fakes();
  await buildPanel({ issue: issue({}), ...f, now: NOW });
  f.store.delete("feed:v1:inc:" + GH);
  f.fetchText = async () => { throw new Error("offline"); };
  const r = await buildPanel({ issue: issue({}), ...f, now: NOW + 2 * 3600 * 1000 });
  assert.equal(r.services[0].answer, "NO DATA");
});

test("fresh request: window not over yet -> pending, plain-language reason, no CLI wording", async () => {
  const f = fakes();
  const r = await buildPanel({ issue: issue({ created: "2026-12-08T00:20:00.000+0000" }), ...f, now: Date.parse("2026-12-08T00:25:00Z") });
  const s = r.services[0];
  assert.equal(s.answer, "NO DATA"); // the verdict itself stays as strong as providers.py
  assert.equal(s.display, "NOTHING DECLARED YET");
  assert.deepEqual(s.pending, { asOf: "2026-12-08T00:00:00Z", minutesBefore: 20, finalAfter: "2026-12-08T02:20:00Z" });
  assert.doesNotMatch(s.reason, /run collect/);
  assert.match(s.reason, /github declared no incident in our last collection, 2026-12-08T00:00:00Z \(20 min before this request\)/);
  assert.match(s.reason, /2026-12-08T02:20:00Z/);
});

test("a request older than the record start is not pending", async () => {
  const f = fakes();
  const r = await buildPanel({ issue: issue({ created: "2026-01-02T00:00:00.000+0000" }), ...f, now: Date.parse("2026-12-08T05:00:00Z") });
  assert.equal(r.services[0].answer, "NO DATA");
  assert.equal(r.services[0].pending, undefined);
  assert.equal(r.services[0].display, undefined);
});

// Fresh request: the window is not closed yet, so the verdict is still moving. A one-hour cache would hide
// a collection that landed ten minutes after the first look; a closed window can keep the long cache.
test("open window (request younger than LAG): cache lasts only PENDING_TTL_MS", async () => {
  const f = fakes();
  const created = "2026-12-08T04:00:00.000+0000";
  const now = Date.parse("2026-12-08T05:00:00Z"); // 1 h after creation, LAG is 2 h
  await buildPanel({ issue: issue({ created }), ...f, now });
  assert.equal(f.calls.length, 2);
  await buildPanel({ issue: issue({ created }), ...f, now: now + 4 * 60000 });
  assert.equal(f.calls.length, 2, "4 min later: still cached");
  await buildPanel({ issue: issue({ created }), ...f, now: now + 11 * 60000 });
  assert.equal(f.calls.length, 4, "11 min later: downloaded again");
});

test("closed window (request older than LAG): the one-hour cache stays", async () => {
  const f = fakes();
  const created = "2026-12-08T01:00:00.000+0000";
  const now = Date.parse("2026-12-08T05:00:00Z"); // 4 h after creation
  await buildPanel({ issue: issue({ created }), ...f, now });
  await buildPanel({ issue: issue({ created }), ...f, now: now + 11 * 60000 });
  assert.equal(f.calls.length, 2);
});

test("PENDING_TTL_MS is at most 10 minutes", () => {
  const { PENDING_TTL_MS } = require("../src/panel");
  assert.ok(PENDING_TTL_MS > 0 && PENDING_TTL_MS <= 10 * 60000);
});
