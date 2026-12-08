// Pure matching logic: a 1:1 port of providers.py (mentions, end_of, margin, verdict)
// and report.py (LAG, parse_ts, inc_ts, span). No @forge/* imports, no network.

const HOUR = 3600 * 1000;
const DAY = 24 * HOUR;
const LAG = 2 * HOUR; // report.LAG
const OPEN = ["investigating", "identified", "monitoring"];

// providers.SERVICES
const SERVICES = {
  github: "www.githubstatus.com",
  cloudflare: "www.cloudflarestatus.com",
  openai: "status.openai.com",
  claude: "status.claude.com",
  vercel: "www.vercel-status.com",
  hubspot: "status.hubspot.com",
  discord: "discordstatus.com",
  zoom: "status.zoom.us",
  digitalocean: "status.digitalocean.com",
  shopify: "www.shopifystatus.com",
  zid: "status.zid.sa",
  xendit: "status.xendit.co",
};

const NOT_PROOF = "An incident open at the same time is not proof of the same failure.";
const NOT_IN_FEED_NOTE = "The feed has no such incident. The page may still have shown a problem without one.";

// Timestamps -> epoch milliseconds (UTC). Accepts "...Z", "-04:00", "+0100" and
// naive strings (read as UTC, as Python does).
function ts(s) {
  if (typeof s !== "string") throw new Error("not a timestamp: " + String(s));
  let t = s.trim().replace(/([+-]\d\d)(\d\d)$/, "$1:$2");
  if (!/(Z|[+-]\d\d:\d\d)$/i.test(t)) t += "Z";
  const ms = Date.parse(t);
  if (Number.isNaN(ms)) throw new Error("not a timestamp: " + s);
  return ms;
}

function iso(ms) {
  return new Date(ms).toISOString().replace(/\.\d{3}Z$/, "Z");
}

// report.span: [opened, closed|null]
function span(inc) {
  let opened = ts(inc.created_at);
  if (inc.started_at) opened = Math.min(opened, ts(inc.started_at));
  let closed = inc.resolved_at ? ts(inc.resolved_at) : null;
  if (closed !== null && closed < opened) [opened, closed] = [closed, opened];
  return [opened, closed];
}

// providers.mentions: name, components, update bodies
function mentions(inc, word) {
  const texts = [inc.name || ""].concat(inc.components || []);
  for (const u of inc.updates || []) texts.push(u && u.body);
  const w = String(word).toLowerCase();
  return texts.some((t) => typeof t === "string" && t.toLowerCase().includes(w));
}

// providers.end_of
function endOf(inc, cov) {
  const [opened, closed] = span(inc);
  if (closed !== null) return closed;
  if (OPEN.includes(inc.status) && cov[inc.host]) {
    const last = ts(inc.left_feed_at || cov[inc.host].to);
    return Math.max(opened, last);
  }
  return opened;
}

// providers.margin: at least 7 days, at most 14, the longest closed incident of the host
function margin(host, incidents) {
  let longest = 7 * DAY;
  for (const inc of incidents) {
    if (inc.host !== host) continue;
    const [opened, closed] = span(inc);
    if (closed !== null) longest = Math.max(longest, Math.min(closed - opened, 14 * DAY));
  }
  return longest;
}

// providers.verdict. start/end are epoch ms. Returns {answer, found, reason}.
function verdict(host, start, end, about, incidents, cov) {
  const lo = start - LAG;
  const hi = end + LAG;
  const found = [];
  for (const inc of incidents) {
    if (inc.host !== host || (about && !mentions(inc, about))) continue;
    if (span(inc)[0] <= hi && endOf(inc, cov) >= lo) found.push(inc);
  }
  if (found.length) return { answer: about ? "MATCH" : "INCIDENT OPEN", found, reason: null };
  if (!cov[host]) return { answer: "NO DATA", found: [], reason: "this service has not been collected yet" };
  const first = ts(cov[host].from);
  const last = ts(cov[host].to);
  if (lo < first + margin(host, incidents)) {
    return {
      answer: "NO DATA", found: [],
      reason: `the record starts ${iso(first)}, and an incident opened before that could still have been open`,
    };
  }
  if (hi > last) {
    return { answer: "NO DATA", found: [], reason: `the last collection was ${iso(last)}, run collect after the window` };
  }
  return { answer: "NOT IN FEED", found: [], reason: null };
}

// ---- service detection in request text ----------------------------------
// Word boundaries are ASCII (\b), so Cyrillic endings ("GitHub-ом") still match
// and "githubusercontent" or "claudette" do not.
const ALIASES = {
  github: [/\bgit\s?hub\b/i],
  cloudflare: [/\bcloud\s?flare\b/i],
  openai: [/\bopen\s?ai\b/i, /\bchat\s?gpt\b/i],
  claude: [/\bclaude\b/i, /\banthropic\b/i],
  vercel: [/\bvercel\b/i],
  hubspot: [/\bhub\s?spot\b/i],
  discord: [/\bdiscord\b/i],
  // "zoom in / zoom out / zoom level" is not the vendor: only unambiguous contexts
  zoom: [
    /\bzoom\.us\b/i,
    /\bzoom\s+(meetings?|calls?|webinars?|phone|rooms?|app|client|account|link|integration|sdk|api|outage|down)\b/i,
    /\bZoom\b(?!\s+(in|out|into|level|lens|factor|slider|control|controls|to|on)\b)/, // capitalised only
  ],
  digitalocean: [/\bdigital\s?ocean\b/i],
  shopify: [/\bshopify\b/i],
  // "zid" is a plain word elsewhere: domain or capitalised name only
  zid: [/\bzid\.sa\b/i, /\bZid\b/],
  xendit: [/\bxendit\b/i],
};

function detectServices(text) {
  const t = String(text || "");
  return Object.keys(SERVICES).filter((s) => ALIASES[s].some((re) => re.test(t)));
}

// Jira Cloud v3 description is Atlassian Document Format; flatten it to text.
function adfText(node, depth = 0) {
  if (node == null || depth > 50) return "";
  if (typeof node === "string") return node;
  let out = typeof node.text === "string" ? node.text : "";
  if (node.type === "inlineCard" || node.type === "blockCard") out += " " + (node.attrs?.url || "");
  if (node.type === "mention") out += " " + (node.attrs?.text || "");
  for (const c of node.content || []) out += adfText(c, depth + 1) + (c.type && c.type !== "text" ? "\n" : "");
  return out;
}

// Only http(s) links reach the panel.
function safeUrl(u) {
  return typeof u === "string" && /^https?:\/\/[^\s<>"']+$/i.test(u) ? u : null;
}

module.exports = {
  LAG, OPEN, SERVICES, NOT_PROOF, NOT_IN_FEED_NOTE,
  ts, iso, span, mentions, endOf, margin, verdict, detectServices, adfText, safeUrl,
};
