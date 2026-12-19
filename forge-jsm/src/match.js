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
  tabby: "www.tabby-status.com",
  omise: "status.omise.co",
  kintone: "status.kintone.com",
  sansan: "status.services.sansan.com",
  tosspayments: "status.tosspayments.com",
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
//
// Three kinds of rule, from strict to loose:
//  1. UNSURE names that are also plain words or people ("Claude", "discord", "zoom",
//     "zid", "GitHub" links to the client's own repo): need a product/technical word
//     next to the name (near()) or an unambiguous domain.
//  2. Distinctive brand names (cloudflare, vercel, hubspot, shopify...): the name alone.
//  3. Links INTO a vendor's site with a path (github.com/acme/app, *.vercel.app,
//     admin.shopify.com/store/..) are the client's own pages: removed before matching
//     (stripOwnLinks). status.* pages and bare domains are kept.
// "An incident open at the same time is not proof": a wrong detection puts a verdict
// next to an unrelated request, so when unsure we stay silent.

// words that say "this is about the service being used / being broken"
const CTX = [
  "api", "apis", "sdk", "actions?", "outages?", "down", "offline", "unavailable", "unreachable",
  "status", "incidents?", "webhooks?", "bots?", "login", "log\\s?in", "sign\\s?in", "sso", "oauth",
  "push\\w*", "clone\\w*", "deploy\\w*", "pages", "copilot", "runners?", "codespaces", "gateway",
  "returns?", "errors?", "timeouts?", "timed\\s+out", "slow", "degraded", "overloaded",
  "problems?", "trouble", "fail\\w*", "broken", "not\\s+working",
  "rate\\s?-?limit\\w*", "limits?", "crash\\w*", "join", "hang\\w*", "timing\\s+out",
  "5\\d\\d", "429", "integrations?", "checkout", "sync", "meetings?", "calls?", "webinars?",
].join("|");
const SEP = "[ \\t,:;\"'()/\\-]+";
const WORD = "[\\w'\u2019.]+";

// name within `after` words before a context word, or `before` words after one
function near(name, extra = "", { after = 2, before = 2 } = {}) {
  const ctx = `(?:${CTX}${extra ? "|" + extra : ""})`;
  return new RegExp(
    `\\b${ctx}\\b${SEP}(?:${WORD}${SEP}){0,${before}}${name}|${name}(?:${SEP}${WORD}){0,${after}}${SEP}${ctx}\\b`, "i");
}

const OWN_LINK_HOSTS = /(?:^|\.)(?:github\.com|vercel\.com|vercel\.app|hubspot\.com|shopify\.com|discord\.com|discord\.gg|claude\.ai|openai\.com|chatgpt\.com|cloudflare\.com|digitalocean\.com)$/i;

// Remove links to the client's own repos, stores, deployments, chats. Status pages
// (status.*) and bare domains ("github.com is down") stay.
function stripOwnLinks(text) {
  return text.replace(/https?:\/\/([^\s/<>"')]+)(\/[^\s<>"')]*)?/gi, (all, host, path) => {
    const h = host.toLowerCase().replace(/:\d+$/, "");
    if (/^status\./.test(h) || !OWN_LINK_HOSTS.test(h)) return all;
    return /\.vercel\.app$/.test(h) || (path && path.length > 1) ? " " : all;
  });
}

const ALIASES = {
  github: [
    /\bgithubstatus\.com\b/i, /\bstatus\.github\.com\b/i,
    near("git\\s?hub(?:\\.com)?\\b", "from|to|on|in"),
    // Ukrainian: "пуш на GitHub", "GitHub не працює"
    /(?:пуш|клон|вебхук|деплой)\S*\s+(?:на|в|до|з)\s+git\s?hub\b/i,
    /\bgit\s?hub\b[^\n]{0,40}(?:не працю|недоступн|лежить|збій|помилк|падає)/i,
  ],
  cloudflare: [/\bcloud\s?flare\b/i],
  openai: [
    /\bopenai\b(?!-compatible)/i, /\bchat\s?gpt\b/i,
    near("\\bopen\\s+ai\\b(?![-\\w])"), // spaced "Open AI": only with a product word
  ],
  claude: [
    /\banthropic\b/i, /\bclaude\.(?:ai|com)\b/i,
    // a first name is not the vendor: the next word must be a product, or a fault word
    /\bclaude\s+(?:code|api|ai|desktop|app|opus|sonnet|haiku|model|models|chat|sdk|apis|web|mobile|\d{3}|is\s+(?:down|unavailable|overloaded|offline))\b/i,
    near("\\bclaude\\b", "", { after: 0, before: 1 }),
    // "Claude is slow", "Claude keeps timing out": a linking verb, then a fault word
    new RegExp(`\\bclaude\\s+(?:is|was|keeps|has\\s+been)\\s+(?:${CTX})\\b`, "i"),
  ],
  vercel: [/\bvercel\b/i],
  hubspot: [/\bhub\s?spot\b/i],
  discord: [
    /\bdiscord(?:app)?\.(?:com|gg)\b/i, /\bdiscordstatus\.com\b/i,
    near("\\bdiscord\\b", "servers?|channels?|app|voice|notifications?"),
  ],
  // "zoom in / zoom out / zoom level" is not the vendor
  zoom: [
    /\bzoom\.us\b/i,
    near("\\bzoom\\b(?!\\s+(?:in|out|into|level|lens|factor|slider|controls?|to|on)\\b)", "rooms?|phone|app|client|account|link"),
  ],
  digitalocean: [/\bdigital\s?ocean\b/i],
  shopify: [/\bshopify\b/i, /\bshopifystatus\.com\b/i],
  // "zid" is a plain word elsewhere: domain or capitalised name only
  zid: [/\bzid\.sa\b/i, /\bZid\b/],
  xendit: [/\bxendit\b/i],
  // "tabby" is also a cat and a terminal app: domain, or the word next to a payment term only
  tabby: [/\btabby\.ai\b/i, /\btabby-status\.com\b/i,
    // only a payment word counts as context here: generic fault words ("crashes") would catch the Tabby terminal
    /\btabby\b(?:\W+\w+){0,3}?\W+(?:pay|payments?|checkout|bnpl|instal+ments?|split|merchants?)\b|\b(?:pay|payments?|checkout|bnpl|instal+ments?|split|merchants?)\b(?:\W+\w+){0,3}?\W+tabby\b/i],
  omise: [/\bomise\b/i, /\bopn\s+payments\b/i],
  kintone: [/\bkintone\b/i],
  sansan: [/\bsansan\b/i],
  tosspayments: [/\btoss\s?payments\b/i, /토스페이먼츠/],
};

function detectServices(text) {
  const t = stripOwnLinks(String(text || ""));
  return Object.keys(SERVICES).filter((s) => ALIASES[s].some((re) => re.test(t)));
}

// Jira Cloud v3 description is Atlassian Document Format; flatten it to text.
function adfText(node, depth = 0) {
  if (node == null || depth > 50) return "";
  if (typeof node === "string") return node;
  let out = typeof node.text === "string" ? node.text : "";
  if (node.type === "inlineCard" || node.type === "blockCard") out += " " + (node.attrs?.url || "");
  // mention nodes hold a person's display name ("@Claude Dupont"): not text to detect in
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
