"""Probe di un server MCP stdio definito in un file mcp.json.

Avvia il server con command/args/env del file, esegue initialize, tools/list
e (opzionale) una tools/call. Utile per verificare cfg MCP senza un client.

Esempi:
  python scripts/mcp_probe.py --config .vscode/mcp.json --server team-memory
  python scripts/mcp_probe.py --config .mcp.json --server team-memory --call team_memory_status
  python scripts/mcp_probe.py --config .mcp.json --server team-memory --call team_recall --args "{\"query\": \"MARS\"}"
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


def rpc(proc, msg_id, method, params=None):
    msg = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if msg_id is not None:
        msg["id"] = msg_id
    proc.stdin.write(json.dumps(msg) + "\n")
    proc.stdin.flush()
    if msg_id is None:
        return None
    while True:
        line = proc.stdout.readline()
        if not line:
            raise RuntimeError("server chiuso: " + proc.stderr.read())
        res = json.loads(line)
        if res.get("id") == msg_id:
            return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True)
    ap.add_argument("--server", required=True)
    ap.add_argument("--call", help="nome tool da invocare")
    ap.add_argument("--args", default="{}", help="argomenti JSON del tool")
    ap.add_argument("--args-file", help="file JSON con argomenti del tool (evita problemi di quoting shell)")
    a = ap.parse_args()
    if a.args_file:
        a.args = open(a.args_file, encoding="utf-8-sig").read()
    cfg = json.load(open(a.config, encoding="utf-8"))
    srv = (cfg.get("servers") or cfg.get("mcpServers"))[a.server]
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", **srv.get("env", {})}
    proc = subprocess.Popen([srv["command"], *srv.get("args", [])], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, env=env, encoding="utf-8")
    try:
        init = rpc(proc, 1, "initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                           "clientInfo": {"name": "mcp_probe", "version": "1"}})
        print("initialize:", init.get("result", {}).get("serverInfo"))
        rpc(proc, None, "notifications/initialized")
        tools = rpc(proc, 2, "tools/list")
        print("tools:", [t["name"] for t in tools["result"]["tools"]])
        if a.call:
            res = rpc(proc, 3, "tools/call", {"name": a.call, "arguments": json.loads(a.args)})
            print(json.dumps(res.get("result", res), ensure_ascii=False, indent=1)[:4000])
            if res.get("error") or res.get("result", {}).get("isError"):
                return 1
    finally:
        proc.stdin.close()
        proc.terminate()
    return 0


if __name__ == "__main__":
    try:
        _here = str(Path(__file__).resolve().parent)
        if _here not in sys.path:
            sys.path.insert(0, _here)
        from ai_kit_log import run_logged  # noqa: WPS433

        sys.exit(run_logged("mcp_probe.py", main))
    except ImportError:
        try:
            sys.exit(main())
        except KeyboardInterrupt:
            sys.exit(130)
    except KeyboardInterrupt:
        sys.exit(130)
