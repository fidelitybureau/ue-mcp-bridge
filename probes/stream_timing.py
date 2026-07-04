"""When does the tools/call result frame ACTUALLY arrive? Stream-parse the SSE response.

This is the probe that falsifies "the client is buffering": headers arrive in ~30ms,
the first data: frame arrives ~14.7s later on stock UE 5.8.
Run from the repo root: python probes/stream_timing.py
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import requests
from epic_mcp_bridge import EpicMcpBridge

b = EpicMcpBridge()
b.initialize()

body = {"jsonrpc": "2.0", "id": 99, "method": "tools/call", "params": {
    "name": "execute_python_code",
    "arguments": {"code": "import unreal\nprint('STREAM_TEST')"}}}

t0 = time.time()
resp = requests.post(b.url, headers=b._headers(), data=json.dumps(body),
                     stream=True, timeout=60)
print(f"headers at {time.time()-t0:.2f}s  ctype={resp.headers.get('content-type')}")
for raw in resp.iter_lines(decode_unicode=True):
    t = time.time() - t0
    if raw:
        print(f"  [{t:6.2f}s] {raw[:120]}")
    if raw and raw.startswith("data:") and '"result"' in raw:
        print(f"RESULT FRAME AT {t:.2f}s")
        resp.close()
        break
