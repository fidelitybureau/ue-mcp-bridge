# UE 5.8 native MCP: the ~14.7s tools/call latency floor (root cause analysis)

**Fidelity Bureau, 2026-07-04.** Environment: UE 5.8.0 (installed build), first-party
`ModelContextProtocol` plugin (Experimental), Windows 11, server started with
`-ModelContextProtocolStartServer`, defaults (port 8000, ToolSearch mode on).

## Symptom

- Protocol methods are fast: `initialize` ~40 ms; `tools/list` p50 21 ms / p95 23 ms
  over a 200-call soak, zero drops.
- **Every `tools/call` takes ~14.67 s wall time** — measured 14,672 / 14,673 / 14,675 /
  14,675 / 14,681 ms across repeated calls. The constancy (±10 ms) holds regardless of:
  which tool, payload size, empty map vs a 33k-actor city level, session age, or the
  `Accept` header.
- Community reports of the server "instantly dropping connections" are this same defect
  seen through client timeouts shorter than ~15 s.

## Evidence chain (in falsification order)

1. **Client-side SSE buffering?** Refuted. Stream-parsing the response shows HTTP
   headers arrive at 0.03 s but the first `data:` frame itself arrives at 14.67 s —
   the delay is server-side. (`probes/stream_timing.py`)
2. **Editor tick starvation / background throttling?** Refuted. With
   `bThrottleCPUWhenNotForeground=False`, Remote Control on the *same editor session*
   answers `ExecutePythonCommandEx` in 29–71 ms while MCP takes ~14.67 s for identical
   Python. (`probes/latency_ab.py`)
3. **Slow tool execution?** Refuted. Timestamping *inside* the executed Python shows it
   runs 0.03 s after the request is sent; the gap is entirely between tool completion
   and result delivery.
4. **Server-side flush scheduling — confirmed.** With `Log LogModelContextProtocol
   VeryVerbose`, the plugin's result serialization and analytics land in the log ~23 ms
   after the request. The client receives the frame ~14.4 s later. The delay is below
   the plugin, in the engine's HTTP server.
5. **Wake behavior:** a second connection issuing requests does NOT flush the stalled
   write (rules out a selector-wake explanation).

## Root cause

`ProcessToolsCallJsonRpcCall` (plugin's `ModelContextProtocolServer.cpp`) responds to a
tool call in two steps: an immediate SSE header response
(`MultipleWriteStream | HasAdditionalWrites`), then the JSON-RPC result as an
**additional write** on that stream (`SkipHeaderWrite`) when the tool completes.

`FHttpServerModule`'s connection state machine (engine module `HTTPServer`,
`HttpConnection.cpp/.h`) parks the connection in its keep-alive await-read state after
the initial response and does not pump queued additional writes in that state. The
queued result frame leaves the socket only when the keep-alive expires and the
connection tears down:

```
HttpConnection.h:  static constexpr float ConnectionKeepAliveTimeout = 15.0f;
```

Observed 14.67 s ≈ 15.0 s minus request processing jitter. `constexpr` → there is no
ini/CVar to tune. This also cleanly explains the "instant drop" reports: any client
with a sub-15 s timeout abandons every tools/call before the flush.

## Fix directions

- **Client-side (works today, no engine changes):** timeouts > 15 s; batch work into
  fewer, larger tool calls. Fine for pipeline automation; painful for interactive use.
- **Plugin-side (engine licensees):** make tools that complete synchronously answer
  single-shot. Concretely, in `ProcessToolsCallJsonRpcCall`: (1) don't set the stream
  callback or send the SSE header response before `RunAsync`; (2) in the result handler,
  if the stream was never opened, respond via the existing `CompleteWithResult` helper
  (a normal, immediately-flushed JSON response — legal under MCP streamable-HTTP) and
  return; (3) after `RunAsync` returns, only if the request is still pending, open the
  SSE stream as before (truly-async tools keep original behavior, including progress
  notifications). Measured result: 14,672 ms → 10–21 ms; 100-call soak, 0 drops,
  p50 12 ms. We cannot post engine source publicly; licensees can request the patch
  through Epic-licensed channels or reproduce it from this description in minutes.
- **Engine-side (the real fix, Epic):** pump pending additional writes for connections
  in the keep-alive await-read state, or bypass the await-read parking when a response
  has `HasAdditionalWrites` pending.

## Robustness notes (things that are NOT broken)

Credit where due — in our gates the Experimental server survived: 200-call and 100-call
soaks (0 drops), a 33-minute idle, a Python exception inside a tool (clean structured
error, next call fine), the client process killed mid-call (editor unaffected), and the
editor killed mid-call (client got a clean connection error in 3.3 s). The structured
result envelopes with real tracebacks are a genuine step up over log-scraping.

## Prior art

First public symptom reports: Anlag, Epic forums threads 2729488 / 2729403 (June 2026,
unanswered at time of writing). Related but distinct: vladSirin's fix for a
game-thread-bound SSE keepalive stall in ChiR24's third-party `Unreal_mcp` plugin
(ChiR24/Unreal_mcp #488/#491) — different codebase and mechanism (their plugin's
30s notification keepalive dying during editor freezes, fixed with a dedicated thread)
from the engine-level `FHttpServerModule` flush floor documented here. To our knowledge
this document is the first publication of the root cause, the ~14.7s signature, and a
plugin-side fix.

---
*Measurements from our production evaluation, 2026-07-04. Methodology scripts are in
`probes/`. Corrections welcome — file an issue.*
