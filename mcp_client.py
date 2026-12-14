#!/usr/bin/env python3
"""Minimal MCP stdio client (JSON-RPC 2.0, newline-delimited).

No SDK dependency: the point of these PoCs is to show that the request goes
through the ordinary MCP entry point (initialize -> tools/call).
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time

PROTOCOL_VERSION = "2024-11-05"


def text_of(result: dict | None) -> str:
    """Concatenate the text content items of a tools/call result."""
    if not result:
        return ""
    out = []
    for item in result.get("content", []) or []:
        if isinstance(item, dict) and item.get("type") == "text":
            out.append(item.get("text", ""))
    return "\n".join(out)


class Client:
    def __init__(self, command, cwd=None, env=None, startup_timeout=30.0):
        self.command = [str(c) for c in command]
        self.cwd = cwd
        self.extra_env = dict(env or {})
        self.startup_timeout = startup_timeout
        self._q: queue.Queue = queue.Queue()
        self._stderr: list[str] = []
        self._next_id = 0
        self.proc: subprocess.Popen | None = None

    # -- lifecycle -----------------------------------------------------
    def __enter__(self) -> "Client":
        env = os.environ.copy()
        env.update(self.extra_env)
        env.setdefault("PYTHONUNBUFFERED", "1")
        self.proc = subprocess.Popen(
            self.command,
            cwd=self.cwd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        threading.Thread(target=self._pump_stdout, daemon=True).start()
        threading.Thread(target=self._pump_stderr, daemon=True).start()
        self._request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "mcp-guard-bypass-poc", "version": "1.0"},
        }, timeout=self.startup_timeout)
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return self

    def __exit__(self, *exc):
        if self.proc is None:
            return
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()

    # -- plumbing ------------------------------------------------------
    def _pump_stdout(self):
        assert self.proc and self.proc.stdout
        for raw in iter(self.proc.stdout.readline, b""):
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            try:
                self._q.put(json.loads(line))
            except Exception:
                self._stderr.append("stdout(non-json): " + line)

    def _pump_stderr(self):
        assert self.proc and self.proc.stderr
        for raw in iter(self.proc.stderr.readline, b""):
            self._stderr.append(raw.decode("utf-8", "replace").rstrip("\n"))

    def _send(self, msg: dict):
        assert self.proc and self.proc.stdin
        self.proc.stdin.write((json.dumps(msg) + "\n").encode())
        self.proc.stdin.flush()

    def _request(self, method: str, params: dict | None = None, timeout: float = 60.0) -> dict:
        self._next_id += 1
        rid = self._next_id
        msg = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            msg["params"] = params
        self._send(msg)
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                reply = self._q.get(timeout=max(0.1, min(1.0, deadline - time.time())))
            except queue.Empty:
                if self.proc and self.proc.poll() is not None:
                    raise RuntimeError(
                        f"server exited ({self.proc.returncode}); stderr: {''.join(self._stderr)[-800:]}"
                    )
                continue
            if "method" in reply and "id" in reply:  # server -> client request
                self._send({"jsonrpc": "2.0", "id": reply["id"],
                            "error": {"code": -32601, "message": "not supported by PoC client"}})
                continue
            if reply.get("id") == rid:
                if "error" in reply:
                    raise RuntimeError(f"{method} failed: {reply['error']}")
                return reply.get("result", {})
        raise TimeoutError(f"{method}: no response in {timeout}s; stderr: {''.join(self._stderr)[-800:]}")

    # -- public --------------------------------------------------------
    def list_tools(self, timeout: float = 60.0) -> list[dict]:
        return self._request("tools/list", {}, timeout=timeout).get("tools", [])

    def call(self, tool: str, arguments: dict, timeout: float = 120.0) -> dict:
        return self._request("tools/call", {"name": tool, "arguments": arguments}, timeout=timeout)

    def stderr_tail(self, n: int = 20) -> str:
        return "\n".join(self._stderr[-n:])


if __name__ == "__main__":
    # Tiny smoke test: python mcp_client.py <server-cmd...>
    if len(sys.argv) < 2:
        raise SystemExit("usage: mcp_client.py <server command...>")
    with Client(sys.argv[1:]) as c:
        print(json.dumps(c.list_tools(), indent=2)[:4000])
