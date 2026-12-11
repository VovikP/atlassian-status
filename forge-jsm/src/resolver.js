import Resolver from "@forge/resolver";
import api, { route } from "@forge/api";
import { kvs } from "@forge/kvs";
import { buildPanel, MAX_BYTES } from "./panel";

// Fetches only the two fixed public URLs from panel.js. Nothing from the request is sent.
async function fetchText(url) {
  const res = await api.fetch(url);
  if (!res.ok) throw new Error("HTTP " + res.status);
  const text = await res.text();
  if (text.length > MAX_BYTES) throw new Error("response too large");
  return text;
}

const resolver = new Resolver();

resolver.define("getPanel", async ({ context }) => {
  const key = context?.extension?.issue?.key;
  if (!key || !/^[A-Z][A-Z0-9_]*-\d+$/.test(key)) return { error: "no issue" };
  // Read-only: GET with only the three fields we need (scope read:jira-work).
  const res = await api.asUser().requestJira(route`/rest/api/3/issue/${key}?fields=summary,description,created`);
  if (!res.ok) return { error: "could not read the issue" };
  const f = (await res.json()).fields || {};
  return buildPanel({
    issue: { summary: f.summary, description: f.description, created: f.created },
    kvs, fetchText, now: Date.now(),
  });
});

export const handler = resolver.getDefinitions();
