# Atlassian status index

Every incident Atlassian has published, from all of its status pages, in one
queryable file.

**3,920 entries (3,565 incidents, 355 maintenance notices) · 19 status pages · 2016-10-03 to 2026-12-15**

Also: the same check for GitHub, Cloudflare, OpenAI, Claude, Vercel, HubSpot,
Discord, Zoom, DigitalOcean, Shopify, Figma, Zid (Saudi Arabia) and Xendit
(Southeast Asia). See [Other services](#other-services).

## Who uses it

- **[RealUptime](https://realuptime.io/outages/research/vendor-incident-archive)**
  publishes a research page built on this archive. Before using it they compared
  111 records with the vendors' own pages, and all matched. They also found the
  Trello time zone error described under [Limitations](#limitations).

Using it too? Read
[`incidents.jsonl`](https://raw.githubusercontent.com/VovikP/atlassian-status/master/incidents.jsonl)
(Atlassian) or
[`providers/incidents.jsonl`](https://raw.githubusercontent.com/VovikP/atlassian-status/master/providers/incidents.jsonl)
(the other services) directly; both update a few times a day. Open an issue if
you would like to be listed, need another vendor, or find a wrong record.

## Status page lag

Customers usually notice an outage before the status page does. These are cases
where the gap can be shown from public records alone. Each time below comes from
the linked source; the declared times come from this index or the vendor's own
page.

| Date | Service | First public sign of trouble | What the status page said |
|---|---|---|---|
| 6 Sep 2026 | Chatwork (Japan) | Unstable 16:39–19:40 JST, by Chatwork's own [notice](https://help.chatwork.com/hc/ja/articles/61957395042073) | Same notice: SLA downtime **0 minutes** |
| 21 Oct 2026 | Salla (Saudi Arabia) | Merchants report 504s on storefronts | [status.salla.com](https://status.salla.com/history/1): 100.00% uptime for every component, Sep–Nov; only scheduled maintenance listed |
| 23 Nov 2026 | Atlassian | A Forge app vendor saw auth failures at 14:25 UTC ([postmortem](https://statusstack.com/service/codefortynine/incidents/01a20935-e2d3-76c8-98c1-87ababf5d21d)) | Jira posted at 15:19, the developer page at 16:08. Confluence shows 15:19 too, but its first update was written at 18:07 |
| 1 Dec 2026 | GitHub | First report in [community discussion 214425](https://github.com/orgs/community/discussions/214425) at 02:48 UTC | Incident opened 18:47 UTC |

What this does not show: a late or missing incident is not proof the vendor
hid anything. Some failures hit a few tenants, and a global page can be honest
in saying "operational". The table only records when the public record caught
up. To add a case, open an issue with the time you first saw the failure and a
link anyone can check.

```bash
python query.py --window 2026-11-23T12:00 2026-11-23T23:59      # Atlassian, 23 Nov
python providers.py check --service github --start 2026-12-01T02:00 --end 2026-12-01T19:00
```

`lag.py` computes the delay for every case in `cases.jsonl` that has a feed
behind it, page by page:

```bash
python lag.py              # or --markdown for a table
```

```
2026-11-23  Atlassian  first 2026-11-23T14:25:00Z  confluence.status.atlassian.com
    declared 2026-11-23T18:07:45Z  lag 3 h 42 min  "Authentication service degraded."
2026-11-23  Atlassian  first 2026-11-23T14:25:00Z  jira-software.status.atlassian.com
    declared 2026-11-23T15:19:36Z  lag 54 min  "Authentication service degraded."
2026-11-23  Atlassian  first 2026-11-23T14:25:00Z  developer.status.atlassian.com
    declared 2026-11-23T16:08:23Z  lag 1 h 43 min  "Authentication service degraded."
2026-12-01  GitHub     first 2026-12-01T02:48:00Z  www.githubstatus.com
    declared 2026-12-01T18:47:18Z  lag 15 h 59 min  "Intermittent Issues with Release Downloads"
```

"Declared" is when the first update was written, not the time the page shows
(`created_at`) or the start it claims (`started_at`). Both can be set by hand
afterwards. Until 20 Dec 2026 this section used `created_at` and gave 54 minutes
for Confluence, which was wrong. The first public sign
comes from the case's linked source and is entered by hand; nothing here
detects outages.

## Three times for one outage

When a platform breaks, the services built on it often say so on their own
status pages, sometimes before the platform does. `dependents.py` reads 138 such
pages and keeps the entries whose first update mentions Atlassian, GitHub,
Cloudflare, OpenAI or Claude. `clocks.py` then compares when a dependent wrote,
the time the platform's page shows, and when the platform really wrote.

```bash
python clocks.py                  # Atlassian, this year
python clocks.py --platform github --since 2026-10-13
python clocks.py --backdated      # entries written long after the time they show
```

As of 20 Dec 2026, for 2026 and Atlassian:

- **7 of 153 declared events were written about first by a dependent**, from
  about half an hour to 20 hours ahead. On 23 November incident.io reported Jira errors
  at 14:22 UTC; Jira's page followed at 15:19.
- **6 more problems were blamed on Atlassian and no declaration is in this
  record.** In four of them the author says Atlassian shipped the fix.
- **77 of 1,772 incidents** across all pages here were written more than ten
  minutes after the time they show. Writing up a short problem afterwards is
  normal; the time on the page is then just not when customers were told.

How far to trust this:

- Two AI readers (different models) judged each case without seeing the other's
  answer, and only cases where they agree count. They agreed on 53 of 63. Every
  verdict and its reason is in `dependents/labels.jsonl`; corrections are welcome.
- The numbers are a lower bound. Entries written while some other incident was
  open are not judged, and each feed holds only its latest 50 or so incidents.
- "No declaration in this record" does not mean a vendor hid anything. Some of
  these hit only certain apps, and the vendor may have told customers elsewhere.
- The writing time is the `created_at` of the first surviving update. On pages
  hosted by incident.io that is when the draft was started, so for dependents we
  take the later of `created_at` and `display_at` (found by Jose Franco,
  RealUptime). We could
  test it against our own snapshots once (Vercel, 1 to 3 Dec 2026) and it held.

## Why

Atlassian does not have a status page. It has nineteen, split by product, plus
`status.atlassian.com`, which still resolves but reports zero components and has
published nothing since 4 March 2025 — the page most people mean when they say
"the Atlassian status page".

So when a customer says an API is broken, there is no single place to look. A
Marketplace partner [described the consequence](https://community.developer.atlassian.com/t/12-hour-api-outage-with-no-incident-report/102601)
on 10 September 2026: a Confluence endpoint returned 503 for about twelve hours,
the status page showed nothing, support confirmed an active incident privately,
and no incident was ever published. Hours went into debugging a platform
failure.

This repository is the place to look. It is built only from what Atlassian
publishes itself — public Statuspage v2 endpoints, no credentials, no probing of
anyone's site, nothing installed anywhere.

## Use

```bash
python collect.py                 # rebuild incidents.jsonl (a few minutes)
python query.py --stats
python query.py --window 2026-09-01T12:00 2026-09-02T12:00
python query.py --grep "confluence cloud api" --since 2026-01
python query.py --page confluence --impact major
```

The window query is the one that matters. Given a time a customer reported
trouble, it answers: did Atlassian declare anything, anywhere, around then.
It lists every incident that was open at any point in the window, including
ones opened earlier and still running (marked "opened before the window").
Old `history.json` rows have no resolution time, so for them only the opening
time can be matched.

## Partner reports

To put an outage you saw next to what was declared:

```bash
python report.py add --product confluence --start 2026-09-01T18:55 \
    --end 2026-09-02T06:32 --status 503 --endpoint /wiki/rest/api/... --reporter you
python report.py check
```

`check` marks each report "declared" if an incident naming the product was
open on that product's status page or the developer page during the window
(with two hours of slack for slow declarations), "different subject" for other
overlapping incidents, and "NOT DECLARED" otherwise. A match does not prove it
was the same failure. Reports are stored in `reports.jsonl`, which is not
committed. In Git Bash, set `MSYS_NO_PATHCONV=1` or the endpoint path gets
rewritten into a Windows path.

## Other services

The question is not special to Atlassian. `providers.py` asks it of thirteen more
services that publish a public Statuspage feed:

```bash
python providers.py collect
python providers.py check --service github --start 2026-12-01T02:00 --end 2026-12-01T18:00 --about release
```

Services: `github`, `cloudflare`, `openai`, `claude`, `vercel`, `hubspot`,
`discord`, `zoom`, `digitalocean`, `shopify`, `figma`, `zid`, `xendit`. Times are UTC. `--about` is a word
the incident must mention in its name, components or updates.

There are four answers, and the difference between the last two matters:

- **MATCH**: an incident mentioning `--about` was open during the window.
- **INCIDENT OPEN**: some incident was open; without `--about` its subject is unknown.
- **NOT IN FEED**: our record covers the whole window and holds no such incident.
- **NO DATA**: our record does not cover the window, so nothing can be said.

These feeds hold only the latest 25 to 50 incidents, so for most services the
record starts recently: from 4 November 2026 for OpenAI and 18 November for
Cloudflare. `providers/coverage.json` says exactly where each one starts. An
incident opened before that start could still have been open later, so a window
is only answered once it is at least a week past the start, or longer if the
service has had longer incidents. Anything earlier is NO DATA, never "nothing
happened".

**NOT IN FEED is not "the provider said nothing".** A page can turn a component
yellow without opening an incident. On 15 September 2026 Shopify's admin failed
for many merchants and users saw its status page change, yet its incident feed
has nothing between June 2025 and November 2026. So `collect` also records every
component status change into `providers/components.jsonl`. It sees only what is
showing when it runs, and the scheduled job runs every few hours at best, so a
short outage can come and go unseen.

### Microsoft

Microsoft runs no Statuspage, and its public status has no history: it only
shows the state right now. `microsoft.py` reads it on the same schedule and
appends every change it sees to `providers/microsoft.jsonl`:

- `status.cloud.microsoft`: consumer Microsoft 365 services, the Microsoft 365
  admin center post (Microsoft writes there when admins cannot reach Service
  health, which means a wide enterprise incident), the Power Platform admin
  center, and an Azure summary;
- the Azure status RSS, one item per active incident.

The record starts on 16 December 2026. `seen_at` is our time and is only as
precise as the schedule. `authored_at` is Microsoft's own time when the source
gives one. Per-tenant Microsoft 365 incidents are not public and are not here.

## What the index shows

Declared incidents per year, normalised by how many status pages were live that
year — because the number of pages grew from 3 to 19 over the period, and a
raw count would mostly measure that.

| year | incidents | pages live | per page |
|-----:|----------:|-----------:|---------:|
| 2019 | 377 | 9 | 41.9 |
| 2020 | 337 | 8 | 42.1 |
| 2021 | 452 | 9 | 50.2 |
| 2022 | 504 | 12 | 42.0 |
| 2023 | 579 | 14 | 41.4 |
| 2024 | 631 | 15 | 42.1 |
| 2025 | 479 | 18 | 26.6 |
| 2026 | 259 | 19 | 13.6 |

2026 is partial (through 23 November). Even annualised it lands near 15.

Declared incidents per page have fallen by roughly half since 2024. **This index
cannot tell you why.** Fewer failures and less publishing produce exactly the
same line, and the partner report above is a documented case of the second:
support confirmed the incident, then declined to publish it because the cause
was a planned engineering change and so, by their definition, not a service
disruption.

Take the table as a measure of what Atlassian declares. Not of what breaks.

## Limitations

Stated plainly, because a record that overstates itself is worse than none.

- **Only declared incidents.** Anything not published is invisible here, by
  construction. That is the whole point of the partner's complaint and it
  applies to this dataset too.
- **The developer page files broadly.** `developer.status.atlassian.com` lists a
  median of 46 of its 53 components per incident. Component lists from that page
  indicate very little about actual scope. Other pages are specific.
- **Two sources, different detail.** Recent incidents come from the v2 API and
  carry the full update timeline. Older ones come from the `history.json`
  archive, which has no components and no updates. The `source` field says which.
- **history.json dates carry no year.** They are HTML fragments like
  `Sep <var...>11</var>, 07:46 UTC`; the year comes from the enclosing month
  object. `parse_history_ts` handles this and returns `None` rather than a guess
  when the shape is unfamiliar. The raw string is kept in `raw_timestamp`.
- **Trello's history.json prints US Eastern time** (`EST`/`EDT`), the other
  pages print UTC. The zone label is converted to UTC. Before 14 Dec 2026 the
  188 Trello history rows stored Eastern time labelled as UTC, 4 or 5 hours
  early; found by Jose Franco of RealUptime. History rows are also truncated
  to the minute. A daily job (`python collect.py --check-times`) compares
  history.json with the v2 feed wherever both list the same incident and fails
  on any gap.
- **v2 times keep the page's own offset.** Trello, Shopify and HubSpot write
  `-05:00`/`-04:00`, Zoom and Discord `-08:00`/`-07:00`, Zid `+03:00`, Xendit
  `+07:00`; the rest write `Z`. The values are the vendor's, unchanged. Parse
  them as timestamps before comparing or sorting: as strings they misorder.
- **Page discovery is by guessing subdomains.** `CANDIDATES` in `collect.py` is a
  list of probes; unknown names 404 and drop out. A status page whose subdomain
  is not in that list is missing. Additions welcome.
- **`access.` and `guard.` are the same page** under two names, de-duplicated by
  Statuspage page id. There may be other aliases.

## The record, not just the data

The index is collected on a schedule by a GitHub Action. That is not for freshness. It
is because a status page can be edited after publication, and an incident can be
withdrawn — which is precisely the complaint that prompted this.

Each run re-reads the live feeds and compares them against what was stored.
Differences are appended to `changes.jsonl` with both the before and after, and
the commit history keeps the rest. Once a version is committed it cannot be
quietly revised.

The first incremental run, minutes after the initial build, already caught two
incidents changing from ongoing to resolved. That is the mechanism working, not
a finding.

Notes on what the collector adds, including two things I got wrong at first:

- **It is not hourly.** The schedule asks for hourly. Over the first 41 hours
  GitHub ran it 12 times — a median of one run every 3.4 hours, the longest gap
  5.2 hours. GitHub deprioritises scheduled jobs on low-activity repositories.
  An edit that is made and reverted inside a few hours can be missed.
- **The first version recorded noise.** It stamped a `last_seen` time on every
  incident on every run, so each of the first 12 commits rewrote all ~720 rows
  and contained no real edit at all. A genuine change would have been buried.
  That field is gone; feed membership now lives in `feed_state.json`, which
  changes only when an incident actually enters or leaves a feed. A run where
  nothing happened now produces an empty diff and no commit.
- `first_seen` exists only for incidents that appeared while the collector was
  running. Everything from the initial build lacks it, because we genuinely do
  not know when it was first published.
- `left_feed_at` records that an incident stopped appearing in a page's feed. The
  v2 API returns only the 50 most recent per page, so ageing out is the ordinary
  explanation and the field is an observation, never a claim of withdrawal.

In those first 41 hours Atlassian declared no new incident on any of its
nineteen pages, confirmed against the live feeds directly rather than trusted
from the collector. That is a quiet stretch, not a finding: at this year's rate
of roughly one a day, two days without one is unremarkable.

## Published uptime

```bash
python uptime.py
python uptime.py --component yjqnzm0tkgsd --host developer.status.atlassian.com
```

Read on 13 September 2026, from the same endpoint the status pages use to draw
their 90-day bars (`/uptime_showcase`):

- **The core products publish no uptime at all.** Confluence, Jira Software,
  Jira Service Management and Jira Work Management show a figure for none of
  their components.
- **Where a figure is shown, it is almost always perfect.** 155 components
  publish a 90-day uptime; 149 of them read exactly 100.0%. The lowest is 97.72%.
- **Confluence Cloud APIs**, on the partner-facing developer page, reads 100.0%
  for 90, 60 and 30 days. In that window its own timeline attaches eight declared
  events, including one Atlassian rated critical, and records zero outage minutes
  on every one of them.

On 1-2 September a partner reported a Confluence Cloud REST endpoint returning
503 for about twelve hours, confirmed as an active incident by Atlassian support.
The component's timeline records no outage on either day. Had those twelve hours
counted as a full outage, the 30-day figure could not exceed 98.3%. It was one
endpoint rather than the whole API, so the true effect is smaller - but the
published number did not move at all.

What this shows is how the figure is computed: from outages declared against a
component, not from incidents, and not from anything measured. It is not
evidence of what the uptime actually was.

## Data

`providers/` holds the same `incidents.jsonl`, `changes.jsonl` and
`feed_state.json` for the other services, plus `coverage.json` (from when to
when each feed is held without a known gap) and `components.jsonl` (component
status changes as seen, with `before` empty on the first read).

`incidents.jsonl`, one JSON object per line:

```
host, id, name, impact, status, created_at, started_at, resolved_at,
shortlink, components[], updates[{at,status,body}], source, raw_timestamp
```

`hosts.json` lists the status pages found, their display names and component
counts. `feed_state.json` holds the incident ids currently in each page's feed.

## Corrections

If a number here is wrong, that is worth more to me than if it is right. Open an
issue with the query that shows it.
