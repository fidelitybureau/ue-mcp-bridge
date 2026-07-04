"""EpicMcpBridge - minimal client for Unreal Engine 5.8's native MCP server (Experimental).

Speaks MCP streamable-HTTP against 127.0.0.1:8000/mcp. UE ships ToolSearch mode by
default: tools/list returns only {list_toolsets, describe_toolset, call_tool}; domain
tools are dispatched through call_tool.

CLI:
    python epic_mcp_bridge.py selftest
    python epic_mcp_bridge.py toolsets
    python epic_mcp_bridge.py describe <ToolsetName>
    python epic_mcp_bridge.py py "import unreal; print(unreal.SystemLibrary.get_engine_version())"
    python epic_mcp_bridge.py soak --calls 200

MIT (c) 2026 Fidelity Bureau. See docs/keepalive-latency-analysis.md for why tools/call
latency is ~14.7s on stock 5.8 and what to do about it.
"""
from __future__ import annotations

import json
import sys
import time

import requests

# Windows stdout can be cp1252; toolset docs contain arrows/em-dashes (same fix as
# upstream tooling).
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:  # pragma: no cover
        pass

DEFAULT_URL = "http://127.0.0.1:8000/mcp"
PROTOCOL_VERSION = "2025-03-26"


class EpicMcpBridge:
    def __init__(self, url: str = DEFAULT_URL, timeout: float = 120.0):
        self.url = url
        self.timeout = timeout
        self.session_id: str | None = None
        self._id = 0
        self._http = requests.Session()

    # --- protocol plumbing -------------------------------------------------
    def _headers(self) -> dict:
        h = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.session_id:
            h["mcp-session-id"] = self.session_id
        return h

    def _parse(self, resp: requests.Response) -> dict | None:
        """Handle both plain-JSON and SSE-framed responses."""
        ctype = resp.headers.get("content-type", "")
        if "text/event-stream" in ctype:
            last = None
            for line in resp.text.splitlines():
                if line.startswith("data:"):
                    payload = line[5:].strip()
                    if payload:
                        last = json.loads(payload)
            return last
        if resp.text.strip():
            return resp.json()
        return None

    def rpc(self, method: str, params: dict | None = None, notify: bool = False) -> dict | None:
        body: dict = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            body["params"] = params
        if not notify:
            self._id += 1
            body["id"] = self._id
        resp = self._http.post(self.url, headers=self._headers(),
                               data=json.dumps(body), timeout=self.timeout)
        if sid := resp.headers.get("mcp-session-id"):
            self.session_id = sid
        resp.raise_for_status()
        out = self._parse(resp)
        if out and "error" in out:
            raise RuntimeError(f"MCP error on {method}: {out['error']}")
        return (out or {}).get("result") if out else None

    # --- lifecycle ----------------------------------------------------------
    def initialize(self) -> dict:
        result = self.rpc("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "ue-mcp-bridge", "version": "0.1"},
        })
        self.rpc("notifications/initialized", {}, notify=True)
        return result or {}

    # --- tools --------------------------------------------------------------
    def list_tools(self) -> list[dict]:
        return (self.rpc("tools/list") or {}).get("tools", [])

    def call_tool(self, name: str, arguments: dict) -> dict:
        return self.rpc("tools/call", {"name": name, "arguments": arguments}) or {}

    @staticmethod
    def text_of(result: dict) -> str:
        return "\n".join(c.get("text", "") for c in result.get("content", [])
                         if c.get("type") == "text")

    def list_toolsets(self) -> dict:
        return self.call_tool("list_toolsets", {})

    def describe_toolset(self, toolset: str) -> dict:
        return self.call_tool("describe_toolset", {"toolset_name": toolset})

    def dispatch(self, toolset: str, tool: str, args: dict) -> dict:
        """ToolSearch-mode dispatch of a domain tool through call_tool."""
        return self.call_tool("call_tool", {
            "toolset_name": toolset, "tool_name": tool, "tool_args": json.dumps(args),
        })


# --- experiment CLI ----------------------------------------------------------
def _stamp(event: str, note: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {event}: {note}")


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "selftest"
    b = EpicMcpBridge()

    t0 = time.time()
    info = b.initialize()
    _stamp("initialize", f"{(time.time()-t0)*1000:.0f}ms server={json.dumps(info.get('serverInfo', {}))} session={b.session_id}")

    if cmd == "selftest":
        tools = b.list_tools()
        _stamp("tools/list", f"{len(tools)} native tools: {[t['name'] for t in tools]}")
        ts = b.list_toolsets()
        _stamp("list_toolsets", b.text_of(ts)[:2000])
    elif cmd == "toolsets":
        ts = b.list_toolsets()
        print(b.text_of(ts))
    elif cmd == "describe":
        print(b.text_of(b.describe_toolset(argv[2])))
    elif cmd == "py":
        code = argv[2]
        t = time.time()
        out = b.dispatch(argv[3] if len(argv) > 3 else "PythonToolset",
                         "execute_python", {"code": code})
        _stamp("execute_python", f"{(time.time()-t)*1000:.0f}ms")
        print(b.text_of(out))
    elif cmd == "soak":
        n = int(argv[argv.index("--calls") + 1]) if "--calls" in argv else 200
        drops, lat = 0, []
        for i in range(n):
            t = time.time()
            try:
                b.list_tools()
                lat.append((time.time() - t) * 1000)
            except Exception as exc:  # noqa: BLE001
                drops += 1
                _stamp("DROP", f"call {i}: {type(exc).__name__}: {exc}")
        lat.sort()
        _stamp("soak", f"{n} calls, {drops} drops, p50={lat[len(lat)//2]:.0f}ms "
                       f"p95={lat[int(len(lat)*0.95)]:.0f}ms max={lat[-1]:.0f}ms")
    else:
        print(f"unknown cmd {cmd}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))


