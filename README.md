# ue-mcp-bridge

A thin Python client and diagnostic harness for **Unreal Engine 5.8's native
Model Context Protocol (MCP) server** (the Experimental `ModelContextProtocol` plugin),
plus a root-cause analysis of the latency/"dropped connection" behavior the community
has been hitting.

Maintained by [Fidelity Bureau](https://github.com/fidelitybureau). We drive UE
programmatically in production (agent-orchestrated cinematic pipelines) and publish
what we learn when it seems useful to others.

## TL;DR of our findings

- UE 5.8's native MCP server is **functionally solid**: in our testing it survived
  200-call soaks with zero drops, a 33-minute idle, client kills mid-operation, and
  editor kills mid-operation (clean, fast client errors) — and it *delivers* results for
  long game-thread operations where Remote Control's return values are best-effort.
- **Every `tools/call` pays a constant ~14.7 s latency floor** — this is the bug behind
  community reports that the server "instantly drops connections" (any client with a
  timeout under ~15 s reads it as a drop). Protocol methods (`initialize`, `tools/list`)
  are unaffected (tens of ms).
- **Root cause** (full analysis in [`docs/keepalive-latency-analysis.md`](docs/keepalive-latency-analysis.md)):
  the MCP plugin answers `tools/call` with an immediate SSE header response and delivers
  the result as an *additional write* on that stream — but `FHttpServerModule`'s
  connection state machine only flushes queued additional writes when the connection's
  keep-alive expires: a hard-coded `ConnectionKeepAliveTimeout = 15.0f` (`constexpr`, not
  configurable). Server logs prove the result is handed to the HTTP layer in ~23 ms; the
  socket sits on it for the remaining ~14.7 s.
- **Workarounds**, in order of preference:
  1. Set client timeouts **well above 15 s** and batch work into fewer, larger tool calls
     (e.g., one substantial `execute_python` program per call). The floor is per-call,
     so batching amortizes it. This is fully viable for pipeline-style automation.
  2. For engine licensees: a 3-edit modification to the plugin's
     `ProcessToolsCallJsonRpcCall` makes synchronously-completing tools answer with a
     normal single-shot JSON response (spec-legal) instead of an SSE additional write —
     in our measurements this takes calls from **14,672 ms to 10–21 ms** (parity with
     Remote Control) with a 100-call soak at 0 drops. We can't redistribute engine source
     here (UE EULA); the edit is described precisely in the analysis doc, and we're
     happy to share the patch through Epic-licensed channels.
  3. We are reporting this upstream to Epic with a minimal repro.

## What's in the box

| Path | What it is |
|---|---|
| `epic_mcp_bridge.py` | Minimal MCP streamable-HTTP client for `127.0.0.1:8000/mcp` — initialize/tools/toolsets/dispatch + a CLI with `selftest`, `toolsets`, `describe`, `py`, `soak` |
| `probes/latency_ab.py` | A/B the same in-editor Python via Remote Control :30010 vs MCP :8000 |
| `probes/stream_timing.py` | Timestamps when SSE frames *actually* arrive (how we falsified the client-buffering hypothesis) |
| `probes/resilience.py` | Kill-the-client and kill-the-editor mid-call gates |
| `docs/keepalive-latency-analysis.md` | The full root-cause write-up with methodology and evidence chain |

## Quick start

```bash
pip install requests
# UE 5.8: enable the ModelContextProtocol plugin, launch with -ModelContextProtocolStartServer
python epic_mcp_bridge.py selftest
python epic_mcp_bridge.py py "import unreal; print(unreal.SystemLibrary.get_engine_version())"
python epic_mcp_bridge.py soak --calls 200
```

## Why we're publishing

Epic has said UE6 is being developed with MCP as one of its three major initiatives.
That makes the 5.8 Experimental plugin worth adopting early — and worth hardening now.
If this analysis saves you the debugging night it cost us, it did its job.

MIT licensed. Issues and PRs welcome.
