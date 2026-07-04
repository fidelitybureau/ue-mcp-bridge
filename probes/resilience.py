"""Resilience gates: kill the client mid-call, kill the editor mid-call.

Gate A (client-kill):  python probes/resilience.py client-kill
    Spawns a child client that starts a 20s game-thread-blocking call, kills it at
    t=3s, then verifies the editor survives and answers a fresh call.

Gate B (editor-kill):  python probes/resilience.py editor-kill
    Starts a long call, force-kills UnrealEditor at t=3s, verifies the client gets a
    fast clean connection error (not a hang). WARNING: kills your editor.
"""
import json
import os
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from epic_mcp_bridge import EpicMcpBridge

CHILD = f"""
import sys, time
sys.path.insert(0, r'{ROOT}')
from epic_mcp_bridge import EpicMcpBridge
b = EpicMcpBridge(timeout=120)
b.initialize()
print('CHILD_CALLING', flush=True)
b.call_tool('execute_python_code', {{'code': 'import unreal, time\\ntime.sleep(20)\\nprint("SLEPT")'}})
"""

mode = sys.argv[1] if len(sys.argv) > 1 else "client-kill"

if mode == "client-kill":
    p = subprocess.Popen([sys.executable, "-c", CHILD], stdout=subprocess.PIPE, text=True)
    time.sleep(3)
    p.kill()
    print("child killed at t=3s (op had ~17s left on the game thread)")
    time.sleep(22)
    b = EpicMcpBridge(timeout=60)
    b.initialize()
    env = json.loads(EpicMcpBridge.text_of(
        b.call_tool("execute_python_code", {"code": "import unreal\nprint('EDITOR_SURVIVED')"})))
    print(f"GATE A: {env.get('output')} -> "
          f"{'PASS' if 'SURVIVED' in str(env.get('output')) else 'FAIL'}")

elif mode == "editor-kill":
    b = EpicMcpBridge(timeout=120)
    b.initialize()
    result = {}

    def call():
        t0 = time.time()
        try:
            b.call_tool("execute_python_code",
                        {"code": "import unreal, time\ntime.sleep(30)\nprint('X')"})
            result["outcome"] = f"completed?! {time.time()-t0:.1f}s"
        except Exception as exc:  # noqa: BLE001
            result["outcome"] = f"{type(exc).__name__} after {time.time()-t0:.1f}s"

    th = threading.Thread(target=call)
    th.start()
    time.sleep(3)
    subprocess.run(["taskkill", "/IM", "UnrealEditor.exe", "/F"], capture_output=True)
    print("editor killed at t=3s")
    th.join(timeout=90)
    print(f"GATE B: client outcome = {result.get('outcome', 'STILL HANGING -> FAIL')}")
