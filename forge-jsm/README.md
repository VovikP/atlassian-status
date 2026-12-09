# Vendor status panel for Jira Service Management (Forge)

An issue panel. When a request names a vendor we cover (GitHub, Cloudflare, OpenAI, Claude/Anthropic,
Vercel, HubSpot, Discord, Zoom, DigitalOcean, Shopify, Zid, Xendit), it shows whether that vendor
declared an incident around the request's creation time: incident name, when it was published, a link,
and one of MATCH / INCIDENT OPEN / NOT IN FEED / NO DATA. Logic is a 1:1 port of `providers.py`.
"An incident open at the same time is not proof of the same failure."

## Privacy

Ticket data is not sent outside Atlassian (the Forge function runs on Atlassian's infrastructure). The app downloads only two public files
(`providers/incidents.jsonl`, `providers/coverage.json` from raw.githubusercontent.com, fixed URLs)
and matches them inside the Forge function. The service name, ticket text and timestamp are
never sent anywhere. Scopes: `read:jira-work`, `storage:app` (cache: 1 h, 5 min while the request window is open). No write scope.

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

`forge install` asks for the scopes above. Check the panel on a JSM issue that mentions e.g. GitHub.

## Limits

- Atlassian's own products are not covered (providers.SERVICES has the 12 hosts above only).
- The "about" filter of `providers.py` is ported (`mentions`) but the panel does not use it: update
  texts are not cached (size), so the panel answers INCIDENT OPEN, not MATCH.
