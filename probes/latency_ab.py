"""A/B: identical editor Python via Remote Control :30010 vs native MCP :8000.

Requires both endpoints on the SAME editor (RemoteControl plugin + MCP server started).
Run from the repo root: python probes/latency_ab.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import requests
from epic_mcp_bridge import EpicMcpBridge

CODE = ("import unreal\nprint('PING %d' % len(unreal.get_editor_subsystem("
        "unreal.EditorActorSubsystem).get_all_level_actors()))")

for i in range(3):
    t0 = time.time()
    r = requests.put("http://127.0.0.1:30010/remote/object/call", json={
        "objectPath": "/Script/PythonScriptPlugin.Default__PythonScriptLibrary",
        "functionName": "ExecutePythonCommandEx",
        "parameters": {"PythonCommand": CODE, "ExecutionMode": "ExecuteFile"},
    }, timeout=120)
    print(f"RC  call{i}: {(time.time()-t0)*1000:.0f}ms status={r.status_code}")

b = EpicMcpBridge(timeout=300)
b.initialize()
for i in range(3):
    t0 = time.time()
    b.call_tool("execute_python_code", {"code": CODE})
    print(f"MCP call{i}: {(time.time()-t0)*1000:.0f}ms")
