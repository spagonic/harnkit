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
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path


def _start_readers(proc):
    stdout_q: queue.Queue[str | None] = queue.Queue()
    stderr_buf: list[str] = []

    def _read_out():
        try:
            for ln in proc.stdout:
                stdout_q.put(ln)
        except Exception:
            pass
        finally:
            stdout_q.put(None)

    def _read_err():
        try:
            for ln in proc.stderr:
                if len(stderr_buf) < 200:
                    stderr_buf.append(ln)
        except Exception:
            pass

    threading.Thread(target=_read_out, daemon=True).start()
    threading.Thread(target=_read_err, daemon=True).start()
    return stdout_q, stderr_buf


def rpc(proc, msg_id, method, params=None, stdout_q=None, stderr_buf=None, timeout=30.0):
    msg = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if msg_id is not None:
        msg["id"] = msg_id
    proc.stdin.write(json.dumps(msg) + "\n")
    proc.stdin.flush()
    if msg_id is None:
        return None
    deadline = time.monotonic() + timeout
    while True:
        if stdout_q is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError(f"MCP server timeout after {timeout}s waiting for {method}")
            try:
                line = stdout_q.get(timeout=remaining)
            except queue.Empty as exc:
                raise RuntimeError(f"MCP server timeout after {timeout}s waiting for {method}") from exc
        else:
            line = proc.stdout.readline()
        if not line:
            err_txt = "".join(stderr_buf or []) if stderr_buf is not None else (proc.stderr.read() if proc.stderr else "")
            raise RuntimeError("server chiuso: " + err_txt)
        try:
            res = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(res, dict) and res.get("id") == msg_id:
            return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True)
    ap.add_argument("--server", required=True)
    ap.add_argument("--call", help="nome tool da invocare")
    ap.add_argument("--args", default="{}", help="argomenti JSON del tool")
    ap.add_argument("--args-file", help="file JSON con argomenti del tool (evita problemi di quoting shell)")
    ap.add_argument("--timeout", type=float, default=30.0, help="timeout per RPC in secondi (default: 30)")
    a = ap.parse_args()
    if a.args_file:
        try:
            with open(a.args_file, encoding="utf-8-sig") as f:
                a.args = f.read()
        except OSError as exc:
            print(f"error reading --args-file {a.args_file}: {exc}", file=sys.stderr)
            return 1
    try:
        with open(a.config, encoding="utf-8-sig") as f:
            cfg = json.load(f)
    except OSError as exc:
        print(f"error reading --config {a.config}: {exc}", file=sys.stderr)
        return 1
    except json.JSONDecodeError as exc:
        print(f"invalid JSON in --config {a.config}: {exc}", file=sys.stderr)
        return 1
    if not isinstance(cfg, dict):
        print(f"invalid --config {a.config}: top-level JSON must be an object", file=sys.stderr)
        return 1
    servers = cfg.get("servers") if isinstance(cfg.get("servers"), dict) else cfg.get("mcpServers")
    if not isinstance(servers, dict) or a.server not in servers or not isinstance(servers[a.server], dict):
        print(f"server '{a.server}' not found in {a.config}", file=sys.stderr)
        return 1
    srv = servers[a.server]
    for _stream in (sys.stdout, sys.stderr):
        _reconf = getattr(_stream, "reconfigure", None)
        if callable(_reconf):
            _reconf(encoding="utf-8", errors="replace")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", **(srv.get("env") or {})}
    cmd = shutil.which(srv["command"]) or srv["command"]
    proc = subprocess.Popen([cmd, *(srv.get("args") or [])], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, env=env, encoding="utf-8", errors="replace")
    stdout_q, stderr_buf = _start_readers(proc)
    try:
        init = rpc(proc, 1, "initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                           "clientInfo": {"name": "mcp_probe", "version": "1"}},
                   stdout_q=stdout_q, stderr_buf=stderr_buf, timeout=a.timeout) or {}
        print("initialize:", (init.get("result") or {}).get("serverInfo"))
        rpc(proc, None, "notifications/initialized", stdout_q=stdout_q, stderr_buf=stderr_buf, timeout=a.timeout)
        tools = rpc(proc, 2, "tools/list", stdout_q=stdout_q, stderr_buf=stderr_buf, timeout=a.timeout) or {}
        if tools.get("error"):
            print("tools/list error:", tools["error"], file=sys.stderr)
            return 1
        print("tools:", [t["name"] for t in (tools.get("result") or {}).get("tools", [])])
        if a.call:
            res = rpc(proc, 3, "tools/call", {"name": a.call, "arguments": json.loads(a.args)},
                      stdout_q=stdout_q, stderr_buf=stderr_buf, timeout=a.timeout) or {}
            print(json.dumps(res.get("result", res), ensure_ascii=False, indent=1)[:4000])
            if res.get("error") or (res.get("result") or {}).get("isError"):
                return 1
    finally:
        if proc.stdin is not None:
            try:
                proc.stdin.close()
            except OSError:
                pass
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            try:
                proc.kill()
                proc.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                pass
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass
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
