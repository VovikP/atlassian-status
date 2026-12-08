# status MCP server

Answers, for an AI agent, the questions `providers.py check` and `lag.py` answer: was a status-page
incident open for a service in a time window, what is open now, and how late was a status page.
Python standard library only, no install. Read-only. It never contacts any service's status page.

Three tools (the verdicts come from `providers.verdict()` and `lag.rows_for()` unchanged):

- `check_window` - `service`, `start`, `end` (ISO 8601 UTC, at most 14 days, not in the future), optional `about`
  (at most 64 characters). Answer: MATCH, INCIDENT OPEN, NOT IN FEED or NO DATA (with the reason).
- `open_incidents` - `service`. Incidents open at the last collection, with that time. Not real time.
- `status_lag` - `case`, e.g. `2026-12-01 GitHub`. Lag from the first public sign to `created_at`.

Services: the 12 in `providers.SERVICES`. Atlassian's own 19 pages are not offered yet (see below).

Every answer carries its limits: NOT IN FEED is not "the provider said nothing", NO DATA is not "nothing
happened", an incident open at the same time is not proof of the same failure.

## Run

One line, no dependencies, no API key, no account:

    python mcp/server.py

## Connect

Claude Code:

    claude mcp add atlassian-status -- python /path/to/atlassian-status/mcp/server.py

Claude Desktop, `claude_desktop_config.json`:

    {"mcpServers": {"atlassian-status": {"command": "python",
                    "args": ["C:/path/to/atlassian-status/mcp/server.py"]}}}

## What NO DATA means

Most status tools answer "no incident" when they have nothing. This one says which of two things it is:

- `NOT IN FEED`: we hold the provider's feed for the whole window and no matching incident is in it.
  Even this is not "nothing happened": a page can show a problem without creating an incident.
- `NO DATA`: our record does not cover the whole window (the service was not collected yet, the window
  starts before our record, or it ends after the last collection). We cannot say anything. The `reason`
  field tells which. NO DATA is never "nothing happened".

## Data

By default it reads the files of the local checkout. To read the public repository instead, set
`ATLASSIAN_STATUS_REMOTE=1`. It then fetches only five fixed files under
`https://raw.githubusercontent.com/VovikP/atlassian-status/master/`, caches them for 15 minutes
(`ATLASSIAN_STATUS_TTL`, seconds, 60 to 86400) and falls back to the last copy if the network fails.
Input can never name a file or a URL.

## Not yet: Atlassian pages

`report.py` has no coverage record for `incidents.jsonl`, so there is no honest NO DATA / NOT IN FEED for
Atlassian. Adding `atlassian:<page>` would mean inventing that rule; it is left until it is decided.

## Tests

    python -m unittest discover tests
