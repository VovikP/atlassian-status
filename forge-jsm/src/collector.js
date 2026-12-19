import api from "@forge/api";
import { kvs } from "@forge/kvs";
import { collectAll, MAX_FEED_BYTES } from "./collect";

// Scheduled trigger (every 5 minutes). Fetches only the 12 fixed Statuspage URLs of collect.js;
// no ticket data is read or sent. Only JSON, a time limit and a size limit.
async function fetchText(url) {
  const res = await api.fetch(url, { headers: { Accept: "application/json" }, signal: AbortSignal.timeout(10000) });
  if (!res.ok) throw new Error("HTTP " + res.status);
  if (!/json/i.test(res.headers.get("content-type") || "")) throw new Error("not JSON");
  const len = Number(res.headers.get("content-length"));
  if (len > MAX_FEED_BYTES) throw new Error("response too large");
  const text = await res.text();
  if (text.length > MAX_FEED_BYTES) throw new Error("response too large");
  return text;
}

export async function run() {
  const { ok, failed } = await collectAll({ fetchText, kvs, now: Date.now() });
  // Host names and error kinds only: they are public vendor hosts, no ticket data is involved.
  console.log(`live collection: ${ok.length} ok, ${failed.length} failed` +
    failed.map((f) => `; ${f.host}: ${f.error}`).join(""));
}
