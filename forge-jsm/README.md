# Vendor status panel for Jira Service Management (Forge)

An issue panel. When a request names a vendor we cover (GitHub, Cloudflare, OpenAI, Claude/Anthropic,
Vercel, HubSpot, Discord, Zoom, DigitalOcean, Shopify, Zid, Xendit), it shows whether that vendor
declared an incident around the request's creation time: incident name, when it was published, a link,
and one of MATCH / INCIDENT OPEN / NOT IN FEED / NO DATA. Logic is a 1:1 port of `providers.py`.
"An incident open at the same time is not proof of the same failure."

## Privacy

Ticket data is not sent outside Atlassian (the Forge function runs on Atlassian's infrastructure). The app downloads only public files: two from raw.githubusercontent.com (`providers/incidents.jsonl`, `providers/coverage.json`) and the 12 vendor feeds (see below), all at fixed URLs,
and matches them inside the Forge function. The service name, ticket text and timestamp are
never sent anywhere. Scopes: `read:jira-work`, `storage:app` (cache: 1 h, 5 min while the request window is open; live collection every 5 min). No write scope.

## Live collection in Forge (every 5 minutes)

The GitHub Actions job that writes `providers/incidents.jsonl` really runs about every 12 hours (measured
2026-12-09: 5 runs in 48 h), so a fresh request would get NO DATA for hours. The app therefore also collects
by itself: a `scheduledTrigger` (`interval: fiveMinute`, function `collector`, `src/collector.js` +
`src/collect.js`) downloads `https://<host>/api/v2/incidents.json` for the 12 hosts of `providers.SERVICES`
and writes, per host, the slim incidents (KVS `live:inc:<host>`) and `live:<host>` =
`{fetchedAt, oldestCreatedAt, count}`. The panel merges this with the archive (`mergeLive` in `src/panel.js`):

- incidents: union by (host, id), the live version wins (fresh status, resolved_at);
- coverage `to` is raised to `fetchedAt` only when the live read is at most 30 min old, the archive has
  coverage for that host, and there is no hole: the oldest incident in the live feed was created at or before
  the archive's `to`, or the feed has fewer than 25 incidents (it is the whole history). Otherwise `to` stays
  as in the archive and the verdict is NO DATA / NOTHING DECLARED YET, exactly as `providers.py` would say.
  The panel is never more certain than `providers.py`.
- one vendor failing (network, HTTP error, not JSON, over 4 MiB, 10 s timeout) does not affect the others.

Why no ticket data leaves: the only requests are GETs to the 12 fixed vendor status URLs and to
raw.githubusercontent.com. They contain no ticket key, text, name or time; matching happens inside Forge
after the download. Scopes are unchanged (`read:jira-work`, `storage:app`). The new egress hosts need the
site admin's consent on upgrade.

Zoom: `status.zoom.us` answers with a redirect, so the collector reads `https://www.zoomstatus.com/api/v2/incidents.json`
(that host is in the egress list instead of `status.zoom.us`) and stores it under the host key `status.zoom.us`.

## Covered services

github, cloudflare, openai (ChatGPT), claude (Anthropic), vercel, hubspot, discord, zoom, digitalocean,
shopify, zid, xendit (the 12 hosts of `providers.SERVICES`). If a request names none of them, the panel
says so and lists this set, so an agent can see why there is no verdict.

## Test (no Forge needed)

    cd forge-jsm
    npm test

`test/parity.json` is generated from the Python reference: `python test/gen_parity.py`.

## Deploy (yours to run)

    npm i -g @forge/cli
    forge login
    cd forge-jsm
    forge register          # writes the real app.id into manifest.yml
    npm install
    forge lint
    forge deploy -e development
    forge install -e development --site <yoursite>.atlassian.net --product jira

After the live collector was added (new egress hosts), upgrade the existing install:

    forge deploy -e development
    forge install --upgrade -e development --site vladymyrozbatu.atlassian.net --product jira

The first collection runs about 5 minutes after deploy. `forge logs -e development` shows
`live collection: N ok, M failed`.

`forge install` asks for the scopes above. Check the panel on a JSM issue that mentions e.g. GitHub.

## Limits

- Atlassian's own products are not covered (providers.SERVICES has the 12 hosts above only).
- The "about" filter of `providers.py` is ported (`mentions`) but the panel does not use it: update
  texts are not cached (size), so the panel answers INCIDENT OPEN, not MATCH.
