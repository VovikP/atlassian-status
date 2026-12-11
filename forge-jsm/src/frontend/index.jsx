import React, { useEffect, useState } from "react";
import ForgeReconciler, { Heading, Link, Lozenge, Stack, Strong, Text } from "@forge/react";
import { invoke } from "@forge/bridge";

// Neutral colours on purpose: "NOT IN FEED" must not look like "the service was fine".
const APPEARANCE = { "MATCH": "removed", "INCIDENT OPEN": "moved", "NOT IN FEED": "default", "NO DATA": "default" };

const PRIVACY = "Ticket data is not sent outside Atlassian: the app only downloads public files from raw.githubusercontent.com and matches them inside its Forge function.";

const App = () => {
  const [data, setData] = useState(null);
  useEffect(() => {
    invoke("getPanel").then(setData).catch(() => setData({ error: "failed" }));
  }, []);

  if (!data) return <Text>Checking vendor status feeds...</Text>;
  if (data.error) return <Text>Could not check: {data.error}.</Text>;
  if (!data.services.length) {
    return (
      <Stack space="space.100">
        <Text>No covered vendor was recognised in this request, so there is no verdict.</Text>
        <Text>Covered services: {(data.covered || []).join(", ")}.</Text>
        <Text>{PRIVACY}</Text>
      </Stack>
    );
  }

  return (
    <Stack space="space.200">
      {data.services.map((s) => (
        <Stack key={s.service} space="space.050">
          <Heading size="small">{s.service}</Heading>
          <Lozenge appearance={s.display ? "default" : (APPEARANCE[s.answer] || "default")} isBold>{s.display || s.answer}</Lozenge>
          {s.reason ? <Text>{s.reason}</Text> : null}
          {s.incidents.map((i, n) => (
            <Stack key={n} space="space.025">
              <Text><Strong>{i.name}</Strong> ({i.status}{i.impact ? ", " + i.impact : ""})</Text>
              <Text>Published {i.published}; open {i.opened} to {i.until}</Text>
              {i.url ? <Link href={i.url} openNewTab>{i.url}</Link> : null}
            </Stack>
          ))}
          {s.note ? <Text>{s.note}</Text> : null}
        </Stack>
      ))}
      <Text>{data.notProof}</Text>
      {data.stale ? <Text>The vendor feed could not be refreshed; showing the last copy.</Text> : null}
      <Text>Matched around the request creation time ({data.created}), two hours of slack on each side.</Text>
      <Text>{PRIVACY}</Text>
    </Stack>
  );
};

ForgeReconciler.render(<React.StrictMode><App /></React.StrictMode>);
