"""MCP server: same verdicts as providers.py, never stronger; hostile input is refused."""
import io, json, os, subprocess, sys, tempfile, unittest
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "mcp"))
import mcp_tools  # noqa: E402
import server  # noqa: E402

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
GH = "www.githubstatus.com"


def inc(id_, created, resolved=None, status="resolved", name="Actions degraded", host=GH, **kw):
    row = {"host": host, "id": id_, "name": name, "impact": "minor", "status": status,
           "created_at": created, "started_at": created, "resolved_at": resolved,
           "shortlink": f"http://stspg.io/{id_}", "components": ["Actions"],
           "updates": [{"at": created, "status": "investigating", "body": "Looking into it"}]}
    row.update(kw)
    return row


FILES = {
    "providers/incidents.jsonl": [
        inc("a1", "2026-11-20T11:00:00.000Z", "2026-11-20T12:00:00.000Z"),
        inc("o1", "2026-12-08T09:00:00.000Z", None, status="investigating", name="Webhooks delayed"),
        inc("o2", "2026-12-07T09:00:00.000Z", None, status="monitoring", left_feed_at="2026-12-07T20:00:00Z"),
        inc("r1", "2026-12-08T07:00:00.000Z", "2026-12-08T08:00:00.000Z", name="Done already"),
        inc("rel", "2026-12-01T02:55:00.000Z", "2026-12-01T04:00:00.000Z", name="Release failures"),
    ],
    "providers/coverage.json": {
        GH: {"from": "2026-01-01T00:00:00Z", "to": "2026-12-08T04:00:00Z"},
        "www.cloudflarestatus.com": {"from": "2026-11-01T00:00:00Z", "to": "2026-12-08T04:00:00Z"},
    },
    "providers/components.jsonl": [
        {"seen_at": "2026-11-20T11:30:00Z", "host": GH, "id": "c1", "name": "Actions",
         "before": "operational", "after": "partial_outage"},
        {"seen_at": "2026-11-25T11:30:00Z", "host": GH, "id": "c1", "name": "Actions",
         "before": "partial_outage", "after": "operational"},
    ],
    "cases.jsonl": [
        {"date": "2026-12-01", "service": "GitHub", "first_seen": "2026-12-01T02:48:00Z",
         "source": "https://github.com/orgs/community/discussions/214425",
         "provider": "github", "about": "release"},
    ],
    "incidents.jsonl": [],
}


class Dir:
    """A local data directory built from FILES, optionally changed."""
    def __init__(self, **over):
        self.tmp = tempfile.TemporaryDirectory()
        files = dict(FILES, **over)
        for name, data in files.items():
            path = os.path.join(self.tmp.name, *name.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(data) if isinstance(data, dict)
                         else "".join(json.dumps(r) + "\n" for r in data))
        self.source = mcp_tools.LocalSource(self.tmp.name)

    def close(self):
        self.tmp.cleanup()


def window(**kw):
    a = {"service": "github", "start": "2026-11-20T10:00", "end": "2026-11-20T14:00"}
    a.update(kw)
    return a


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Dir()
        self.addCleanup(self.d.close)

    def call(self, name, args):
        return mcp_tools.call_tool(name, args, self.d.source, now=NOW)

    def refused(self, name, args, needle=None):
        with self.assertRaises(mcp_tools.ToolError) as cm:
            self.call(name, args)
        if needle:
            self.assertIn(needle, str(cm.exception))


class Verdicts(Base):
    def test_match_with_about(self):
        r = self.call("check_window", window(about="actions"))
        self.assertEqual(r["answer"], "MATCH")
        self.assertEqual(r["incidents"][0]["name"], "Actions degraded")
        self.assertEqual(r["incidents"][0]["opened"], "2026-11-20T11:00:00Z")
        self.assertEqual(r["incidents"][0]["ended"], "2026-11-20T12:00:00Z")
        self.assertEqual(r["incidents"][0]["shortlink"], "http://stspg.io/a1")

    def test_incident_open_without_about(self):
        self.assertEqual(self.call("check_window", window())["answer"], "INCIDENT OPEN")

    def test_about_that_nothing_mentions_is_not_a_match(self):
        r = self.call("check_window", window(about="billing"))
        self.assertEqual(r["answer"], "NOT IN FEED")

    def test_not_in_feed(self):
        r = self.call("check_window", window(start="2026-10-01T10:00", end="2026-10-01T14:00"))
        self.assertEqual(r["answer"], "NOT IN FEED")
        self.assertEqual(r["incidents"], [])
        self.assertTrue(any("without one" in s for s in r["limits"]))

    def test_no_data_before_record_starts_has_reason(self):
        r = self.call("check_window", window(start="2025-12-01T10:00", end="2025-12-01T14:00"))
        self.assertEqual(r["answer"], "NO DATA")
        self.assertIn("record starts", r["reason"])
        self.assertTrue(any("not the same as" in s or "NO DATA" in s for s in r["limits"]))

    def test_no_data_service_never_collected(self):
        r = self.call("check_window", window(service="openai"))
        self.assertEqual(r["answer"], "NO DATA")
        self.assertIn("not been collected", r["reason"])

    def test_no_data_after_last_collection(self):
        r = self.call("check_window", window(service="cloudflare", start="2026-12-08T10:00",
                                             end="2026-12-08T11:00"))
        self.assertEqual(r["answer"], "NO DATA")
        self.assertIn("last collection", r["reason"])

    def test_component_changes_in_window_plus_slack(self):
        r = self.call("check_window", window())
        self.assertEqual([c["after"] for c in r["component_changes"]], ["partial_outage"])

    def test_limits_carry_the_same_warnings_as_providers_py(self):
        r = self.call("check_window", window())
        text = " ".join(r["limits"])
        self.assertIn("An incident open at the same time is not proof of the same failure", text)
        self.assertIn("NOT IN FEED does not mean", text)
        self.assertIn("NO DATA is not", text)
        self.assertIn(GH, r["source"])

    def test_agrees_with_providers_verdict(self):
        import providers, report
        cov = FILES["providers/coverage.json"]
        for w in [window(), window(about="actions"), window(start="2026-10-01T10:00", end="2026-10-01T14:00"),
                  window(start="2025-12-01T10:00", end="2025-12-01T14:00")]:
            expect, _, _ = providers.verdict(GH, report.parse_ts(w["start"]), report.parse_ts(w["end"]),
                                             w.get("about"), FILES["providers/incidents.jsonl"], cov)
            self.assertEqual(self.call("check_window", w)["answer"], expect)

    def test_vendor_text_is_truncated(self):
        d = Dir(**{"providers/incidents.jsonl": [inc("x", "2026-11-20T11:00:00.000Z", "2026-11-20T12:00:00.000Z",
                                                      name="A" * 5000)]})
        self.addCleanup(d.close)
        r = mcp_tools.call_tool("check_window", window(), d.source, now=NOW)
        self.assertLessEqual(len(r["incidents"][0]["name"]), 300)


class OpenIncidents(Base):
    def test_lists_only_open_and_still_in_feed(self):
        r = self.call("open_incidents", {"service": "github"})
        self.assertEqual([i["name"] for i in r["incidents"]], ["Webhooks delayed"])
        self.assertEqual(r["last_collection"], "2026-12-08T04:00:00Z")
        self.assertEqual(r["left_feed_while_open"], 1)

    def test_says_it_is_not_real_time(self):
        r = self.call("open_incidents", {"service": "github"})
        self.assertIn("not real time", " ".join(r["limits"]))

    def test_uncollected_service(self):
        r = self.call("open_incidents", {"service": "openai"})
        self.assertEqual(r["incidents"], [])
        self.assertIsNone(r["last_collection"])
        self.assertIn("NO DATA", " ".join(r["limits"]))

    def test_unknown_service(self):
        self.refused("open_incidents", {"service": "nope"}, "service")


class Lag(Base):
    def test_lag_from_created_at(self):
        r = self.call("status_lag", {"case": "2026-12-01 GitHub"})
        row = r["results"][0]
        self.assertEqual(row["lag"], "7 min")
        self.assertEqual(row["declared"], "2026-12-01T02:55:00Z")
        self.assertEqual(r["source"], "https://github.com/orgs/community/discussions/214425")
        self.assertEqual(r["first_seen"], "2026-12-01T02:48:00Z")

    def test_backdated_started_at_does_not_hide_the_lag(self):
        rows = [inc("rel", "2026-12-01T02:55:00.000Z", "2026-12-01T04:00:00.000Z",
                    name="Release failures", started_at="2026-12-01T01:00:00.000Z")]
        d = Dir(**{"providers/incidents.jsonl": rows})
        self.addCleanup(d.close)
        r = mcp_tools.call_tool("status_lag", {"case": "2026-12-01 github"}, d.source, now=NOW)
        self.assertEqual(r["results"][0]["lag"], "7 min")

    def test_limits(self):
        self.assertIn("not proof of the same failure", " ".join(self.call("status_lag", {"case": "2026-12-01 GitHub"})["limits"]))

    def test_unknown_case(self):
        self.refused("status_lag", {"case": "2026-01-01 Nobody"}, "unknown case")

    def test_malformed_case_never_reaches_a_lookup(self):
        for bad in ["../../etc/passwd", "", "x" * 200, 5, None, "2026-12-01\nGitHub"]:
            self.refused("status_lag", {"case": bad})


class Validation(Base):
    def test_unknown_service(self):
        self.refused("check_window", window(service="made-up"), "service")

    def test_unknown_service_error_and_descriptions_list_every_service(self):
        import providers
        with self.assertRaises(mcp_tools.ToolError) as cm:
            self.call("check_window", window(service="made-up"))
        for name in providers.SERVICES:
            self.assertIn(name, str(cm.exception))
        for t in mcp_tools.list_tools():
            if t["name"] != "status_lag":
                self.assertTrue(all(n in t["description"] for n in providers.SERVICES), t["name"])

    def test_service_not_a_string(self):
        self.refused("check_window", window(service=["github"]), "service")

    def test_end_not_after_start(self):
        self.refused("check_window", window(end="2026-11-20T10:00"), "after")

    def test_window_over_14_days(self):
        self.refused("check_window", window(start="2026-11-01T00:00", end="2026-11-16T00:01"), "14 days")

    def test_window_exactly_14_days_ok(self):
        self.call("check_window", window(start="2026-11-01T00:00", end="2026-11-15T00:00"))

    def test_window_in_future(self):
        self.refused("check_window", window(start="2026-12-09T00:00", end="2026-12-09T02:00"), "future")

    def test_bad_time(self):
        for bad in ["yesterday", "2026-13-40T99:99", "2026-11-20", "", 5, None, "2026-11-20T10:00" + "0" * 50]:
            self.refused("check_window", window(start=bad))
            self.refused("check_window", window(end=bad))

    def test_about_too_long(self):
        self.refused("check_window", window(about="a" * 65), "64")

    def test_about_not_a_string(self):
        for bad in [5, ["x"], {"a": 1}, True]:
            self.refused("check_window", window(about=bad), "about")

    def test_about_empty_or_control_chars(self):
        for bad in ["", "   ", "a\x00b", "a\nb"]:
            self.refused("check_window", window(about=bad), "about")

    def test_extra_fields(self):
        self.refused("check_window", window(path="../../x"), "unexpected")
        self.refused("open_incidents", {"service": "github", "url": "http://evil"}, "unexpected")
        self.refused("status_lag", {"case": "2026-12-01 GitHub", "file": "x"}, "unexpected")

    def test_missing_fields(self):
        self.refused("check_window", {"service": "github"}, "required")

    def test_arguments_not_an_object(self):
        for bad in [None, [], "x", 5]:
            self.refused("check_window", bad)

    def test_unknown_tool(self):
        self.refused("rm_rf", {}, "unknown tool")

    def test_no_shell_or_path_symbols_used(self):
        src = ""
        for name in ("mcp_tools.py", "server.py"):
            with open(os.path.join(ROOT, "mcp", name), encoding="utf-8") as fh:
                src += fh.read()
        for banned in ["subprocess", "os.system", "shell=True", "eval(", "exec(", "pickle"]:
            self.assertNotIn(banned, src)


class Remote(unittest.TestCase):
    def make(self, ttl=100):
        self.clock = [1000.0]
        self.calls = []

        def fetch(url):
            self.calls.append(url)
            return "{}"
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        return mcp_tools.RemoteSource(self.tmp.name, ttl=ttl, fetch=fetch, clock=lambda: self.clock[0])

    def test_fixed_prefix_and_cache(self):
        s = self.make()
        s.read_text("providers/coverage.json")
        s.read_text("providers/coverage.json")
        self.assertEqual(self.calls, ["https://raw.githubusercontent.com/VovikP/atlassian-status/master/providers/coverage.json"])

    def test_cache_expires(self):
        s = self.make(ttl=100)
        s.read_text("cases.jsonl")
        self.clock[0] += 101
        s.read_text("cases.jsonl")
        self.assertEqual(len(self.calls), 2)

    def test_only_allowlisted_names(self):
        s = self.make()
        for bad in ["../x", "providers/../../x", "https://evil/x", "C:/x", "providers/other.jsonl", "", None]:
            with self.assertRaises(mcp_tools.ToolError):
                s.read_text(bad)
        self.assertEqual(self.calls, [])

    def test_stale_cache_used_when_network_fails(self):
        s = self.make(ttl=100)
        s.read_text("cases.jsonl")
        self.clock[0] += 500

        def boom(url):
            raise OSError("down")
        s.fetch = boom
        self.assertEqual(s.read_text("cases.jsonl"), "{}")

    def test_network_down_and_no_cache_is_a_tool_error(self):
        s = self.make()

        def boom(url):
            raise OSError("down")
        s.fetch = boom
        with self.assertRaises(mcp_tools.ToolError):
            s.read_text("cases.jsonl")

    def test_env_selects_source(self):
        self.assertIsInstance(mcp_tools.make_source({}), mcp_tools.LocalSource)
        self.assertIsInstance(mcp_tools.make_source({"ATLASSIAN_STATUS_REMOTE": "1"}), mcp_tools.RemoteSource)

    def test_default_fetch_refuses_other_urls(self):
        with self.assertRaises(mcp_tools.ToolError):
            mcp_tools.fetch_raw("https://example.com/x")
        with self.assertRaises(mcp_tools.ToolError):
            mcp_tools.fetch_raw("http://raw.githubusercontent.com/VovikP/atlassian-status/master/cases.jsonl")


class Protocol(Base):
    def rpc(self, method, params=None, id_=1):
        msg = {"jsonrpc": "2.0", "method": method}
        if id_ is not None:
            msg["id"] = id_
        if params is not None:
            msg["params"] = params
        return server.handle(msg, self.d.source, now=NOW)

    def test_initialize(self):
        r = self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "t", "version": "1"}})
        self.assertEqual(r["result"]["protocolVersion"], "2025-06-18")
        self.assertIn("tools", r["result"]["capabilities"])

    def test_initialize_unknown_version_gets_ours(self):
        r = self.rpc("initialize", {"protocolVersion": "1999-01-01"})
        self.assertEqual(r["result"]["protocolVersion"], "2025-06-18")

    def test_initialized_notification_has_no_reply(self):
        self.assertIsNone(self.rpc("notifications/initialized", id_=None))

    def test_ping(self):
        self.assertEqual(self.rpc("ping")["result"], {})

    def test_tools_list_is_exactly_three(self):
        tools = self.rpc("tools/list")["result"]["tools"]
        self.assertEqual(sorted(t["name"] for t in tools), ["check_window", "open_incidents", "status_lag"])
        for t in tools:
            self.assertFalse(t["inputSchema"]["additionalProperties"])
            self.assertTrue(t["annotations"]["readOnlyHint"])

    def test_tools_call_ok(self):
        r = self.rpc("tools/call", {"name": "check_window", "arguments": window(about="actions")})["result"]
        self.assertFalse(r["isError"])
        self.assertEqual(r["structuredContent"]["answer"], "MATCH")
        self.assertEqual(json.loads(r["content"][0]["text"])["answer"], "MATCH")

    def test_tools_call_error_is_iserror_with_text(self):
        r = self.rpc("tools/call", {"name": "check_window", "arguments": window(service="zzz")})["result"]
        self.assertTrue(r["isError"])
        self.assertIn("service", r["content"][0]["text"])
        self.assertNotIn("Traceback", r["content"][0]["text"])

    def test_unknown_tool_is_iserror(self):
        r = self.rpc("tools/call", {"name": "delete_all", "arguments": {}})["result"]
        self.assertTrue(r["isError"])

    def test_unexpected_exception_does_not_leak_traceback(self):
        class Broken:
            def read_text(self, name):
                raise RuntimeError("secret internals C:\\Users\\x")
        msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": "check_window", "arguments": window()}}
        r = server.handle(msg, Broken(), now=NOW)["result"]
        self.assertTrue(r["isError"])
        self.assertNotIn("secret", r["content"][0]["text"])

    def test_unknown_method(self):
        self.assertEqual(self.rpc("resources/list")["error"]["code"], -32601)

    def test_bad_requests(self):
        for bad in [[], "x", 5, None, {"jsonrpc": "2.0", "id": 1}, {"jsonrpc": "2.0", "id": 1, "method": 5},
                    {"jsonrpc": "2.0", "id": {"a": 1}, "method": "ping"}]:
            r = server.handle(bad, self.d.source, now=NOW)
            self.assertEqual(r["error"]["code"], -32600)

    def test_params_not_object(self):
        r = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": []}, self.d.source, now=NOW)
        self.assertEqual(r["error"]["code"], -32602)


class RawStdin(unittest.TestCase):
    def run_server(self, text):
        p = subprocess.run([sys.executable, os.path.join(ROOT, "mcp", "server.py")],
                           input=text.encode("utf-8"), capture_output=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr.decode())
        self.assertNotIn(b"Traceback", p.stderr)
        return [json.loads(l) for l in p.stdout.decode("utf-8").splitlines() if l.strip()]

    def test_bad_json_does_not_kill_the_process(self):
        out = self.run_server('{not json\n{"jsonrpc":"2.0","id":2,"method":"ping"}\n')
        self.assertEqual(out[0]["error"]["code"], -32700)
        self.assertIsNone(out[0]["id"])
        self.assertEqual(out[1], {"jsonrpc": "2.0", "id": 2, "result": {}})

    def test_oversized_line_is_refused_and_next_line_still_served(self):
        out = self.run_server("x" * 2_000_000 + '\n{"jsonrpc":"2.0","id":3,"method":"ping"}\n')
        self.assertEqual(out[0]["error"]["code"], -32600)
        self.assertEqual(out[1]["id"], 3)

    def test_session_on_real_data(self):
        lines = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "check_window", "arguments": {
                "service": "github", "start": "2026-12-01T02:00", "end": "2026-12-01T05:00", "about": "release"}}},
        ]
        out = self.run_server("".join(json.dumps(l) + "\n" for l in lines))
        self.assertEqual([o["id"] for o in out], [1, 2, 3])
        self.assertEqual(len(out[1]["result"]["tools"]), 3)
        self.assertFalse(out[2]["result"]["isError"])
        self.assertIn(out[2]["result"]["structuredContent"]["answer"],
                      ("MATCH", "INCIDENT OPEN", "NOT IN FEED", "NO DATA"))


if __name__ == "__main__":
    unittest.main()
