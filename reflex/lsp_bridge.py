#!/usr/bin/env python3
"""LSP (Language Server Protocol) Verification & Grounding Bridge for 'A LittleBit Of Hermes'.

Gives small local models (0.6B-4B) zero-hallucination compiler/type/syntax verification:
  - Auto-detects installed language servers on the workstation (`clangd`,
    `typescript-language-server`, `rust-analyzer`, `gopls`, `pyright-langserver`, `pylsp`).
  - Talks real JSON-RPC 2.0 over stdio (`initialize` -> `textDocument/didOpen` ->
    `textDocument/publishDiagnostics` + `textDocument/documentSymbol`) with strict timeouts.
  - Provides instant zero-dependency built-in verifiers for Python (`ast.parse` + `compile`),
    JSON (`json.loads`), and HTML (tag/structure balance) when no external LSP is needed.
  - Wired into Reflex Gate 4 (`lsp_ok`) so broken local code edits automatically ABSTAIN!
"""
from __future__ import annotations

import ast
import json
import os
import re
import select
import shutil
import subprocess
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

LSP_REGISTRY: dict[str, dict[str, Any]] = {
    "c_cpp": {
        "extensions": [".c", ".cc", ".cpp", ".cxx", ".h", ".hpp"],
        "language_id": "cpp",
        "candidates": [
            ["clangd", "--background-index=false", "--log=error"],
        ],
    },
    "typescript": {
        "extensions": [".ts", ".tsx", ".js", ".jsx", ".mjs"],
        "language_id": "typescript",
        "candidates": [
            ["typescript-language-server", "--stdio"],
        ],
    },
    "rust": {
        "extensions": [".rs"],
        "language_id": "rust",
        "candidates": [
            ["rust-analyzer"],
        ],
    },
    "go": {
        "extensions": [".go"],
        "language_id": "go",
        "candidates": [
            ["gopls", "serve"],
        ],
    },
    "python": {
        "extensions": [".py"],
        "language_id": "python",
        "candidates": [
            ["pyright-langserver", "--stdio"],
            ["basedpyright-langserver", "--stdio"],
            ["pylsp"],
        ],
    },
}


def detect_lsp_servers() -> dict[str, Any]:
    """Probe all supported LSP servers installed on this workstation."""
    found: dict[str, Any] = {}
    for lang, spec in LSP_REGISTRY.items():
        chosen = None
        for cmd in spec["candidates"]:
            exe = shutil.which(cmd[0])
            if exe:
                chosen = {"binary": cmd[0], "path": exe, "cmd": [exe, *cmd[1:]]}
                break
        found[lang] = {
            "available": chosen is not None,
            "extensions": spec["extensions"],
            "builtin_fallback": lang == "python",
            **(chosen or {"binary": None, "path": None, "cmd": None}),
        }
    return {
        "ok": True,
        "installed_count": sum(1 for v in found.values() if v["available"]),
        "servers": found,
        "builtin_verifiers": ["python-ast", "json-parser", "html-structure"],
    }


def _send_lsp_msg(proc: subprocess.Popen, payload: dict[str, Any]) -> None:
    body = json.dumps(payload).encode("utf-8")
    header = f"Content-Length: {len(body)}\r\n\r\n".encode("ascii")
    assert proc.stdin is not None
    proc.stdin.write(header + body)
    proc.stdin.flush()


def _read_lsp_msg(fd: int, deadline: float) -> dict[str, Any] | None:
    """Read a single Content-Length framed JSON-RPC message before deadline."""
    header_buf = b""
    while time.monotonic() < deadline:
        rem = max(0.05, deadline - time.monotonic())
        ready, _, _ = select.select([fd], [], [], min(0.25, rem))
        if not ready:
            continue
        ch = os.read(fd, 1)
        if not ch:
            return None
        header_buf += ch
        if header_buf.endswith(b"\r\n\r\n"):
            break
    else:
        return None

    m = re.search(rb"Content-Length:\s*(\d+)", header_buf, re.I)
    if not m:
        return None
    length = int(m.group(1))
    body = b""
    while len(body) < length and time.monotonic() < deadline:
        rem = max(0.05, deadline - time.monotonic())
        ready, _, _ = select.select([fd], [], [], min(0.25, rem))
        if not ready:
            continue
        chunk = os.read(fd, length - len(body))
        if not chunk:
            return None
        body += chunk
    if len(body) < length:
        return None
    try:
        return json.loads(body.decode("utf-8", errors="replace"))
    except Exception:
        return None


def _run_stdio_lsp_check(
    cmd: list[str],
    language_id: str,
    filename: str,
    content: str,
    timeout_s: float = 4.0,
) -> dict[str, Any]:
    """Spin up a real stdio LSP server for a single document check and collect diagnostics + symbols."""
    with tempfile.TemporaryDirectory(prefix="lb_lsp_") as td:
        root_dir = Path(td)
        safe_name = Path(filename).name or f"check.{language_id}"
        file_path = root_dir / safe_name
        file_path.write_text(content, encoding="utf-8")
        root_uri = root_dir.as_uri()
        file_uri = file_path.as_uri()

        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=str(root_dir),
        )
        errors: list[dict[str, Any]] = []
        warnings: list[dict[str, Any]] = []
        symbols: list[str] = []
        got_diag = False
        try:
            assert proc.stdout is not None
            fd = proc.stdout.fileno()
            deadline = time.monotonic() + timeout_s

            _send_lsp_msg(proc, {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "processId": os.getpid(),
                    "rootUri": root_uri,
                    "capabilities": {
                        "textDocument": {
                            "publishDiagnostics": {},
                            "documentSymbol": {},
                        }
                    },
                },
            })
            # Wait for initialize response
            while time.monotonic() < deadline:
                msg = _read_lsp_msg(fd, deadline)
                if msg is None:
                    break
                if msg.get("id") == 1:
                    break

            _send_lsp_msg(proc, {"jsonrpc": "2.0", "method": "initialized", "params": {}})
            _send_lsp_msg(proc, {
                "jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {
                    "textDocument": {
                        "uri": file_uri,
                        "languageId": language_id,
                        "version": 1,
                        "text": content,
                    }
                },
            })
            _send_lsp_msg(proc, {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "textDocument/documentSymbol",
                "params": {"textDocument": {"uri": file_uri}},
            })

            diag_deadline = min(deadline, time.monotonic() + 2.5)
            got_sym = False
            while time.monotonic() < diag_deadline and not (got_diag and got_sym):
                msg = _read_lsp_msg(fd, diag_deadline)
                if msg is None:
                    break
                if msg.get("method") == "textDocument/publishDiagnostics":
                    params = msg.get("params") or {}
                    if params.get("uri") == file_uri or not got_diag:
                        got_diag = True
                        for d in params.get("diagnostics") or []:
                            sev = int(d.get("severity") or 1)
                            rng = (d.get("range") or {}).get("start") or {}
                            item = {
                                "line": int(rng.get("line", 0)) + 1,
                                "col": int(rng.get("character", 0)) + 1,
                                "message": str(d.get("message") or ""),
                                "source": str(d.get("source") or Path(cmd[0]).name),
                            }
                            if sev == 1:
                                errors.append(item)
                            else:
                                warnings.append(item)
                elif msg.get("id") == 2:
                    got_sym = True
                    res = msg.get("result") or []
                    if isinstance(res, list):
                        for s in res[:25]:
                            if isinstance(s, dict) and s.get("name"):
                                symbols.append(str(s["name"]))

            try:
                _send_lsp_msg(proc, {"jsonrpc": "2.0", "id": 3, "method": "shutdown", "params": None})
                _send_lsp_msg(proc, {"jsonrpc": "2.0", "method": "exit", "params": None})
            except Exception:
                pass
        finally:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
            try:
                proc.terminate()
                proc.wait(timeout=0.8)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=0.8)
                except Exception:
                    pass

    return {
        "ok": len(errors) == 0,
        "language": language_id,
        "server_used": Path(cmd[0]).name,
        "diagnostics_received": got_diag,
        "errors": errors,
        "warnings": warnings,
        "symbols": symbols,
    }


class _HTMLStructureCheck(HTMLParser):
    VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[tuple[str, int]] = []
        self.errors: list[dict[str, Any]] = []
        self.tags_seen = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags_seen += 1
        t = tag.lower()
        if t not in self.VOID_TAGS:
            self.stack.append((t, self.getpos()[0]))

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self.VOID_TAGS:
            return
        if not self.stack:
            self.errors.append({"line": self.getpos()[0], "col": 1, "message": f"Unexpected closing tag </{t}>", "source": "html-structure"})
            return
        if self.stack[-1][0] == t:
            self.stack.pop()
        else:
            # Check if tag exists deeper
            names = [s[0] for s in self.stack]
            if t in names:
                while self.stack and self.stack[-1][0] != t:
                    unclosed, ln = self.stack.pop()
                    self.errors.append({"line": ln, "col": 1, "message": f"Unclosed tag <{unclosed}> before </{t}>", "source": "html-structure"})
                if self.stack:
                    self.stack.pop()
            else:
                self.errors.append({"line": self.getpos()[0], "col": 1, "message": f"Mismatched closing tag </{t}>", "source": "html-structure"})


def _check_python_builtin(filename: str, content: str) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    symbols: list[str] = []
    try:
        tree = ast.parse(content, filename=filename)
        compile(tree, filename, "exec")
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                symbols.append(node.name)
    except SyntaxError as e:
        errors.append({
            "line": int(e.lineno or 1),
            "col": int(e.offset or 1),
            "message": f"SyntaxError: {e.msg}",
            "source": "python-ast",
        })
    return {
        "ok": len(errors) == 0,
        "language": "python",
        "server_used": "python-ast",
        "diagnostics_received": True,
        "errors": errors,
        "warnings": [],
        "symbols": symbols[:25],
    }


def _check_json_builtin(filename: str, content: str) -> dict[str, Any]:
    try:
        obj = json.loads(content)
        syms = list(obj.keys())[:25] if isinstance(obj, dict) else []
        return {"ok": True, "language": "json", "server_used": "json-parser", "diagnostics_received": True, "errors": [], "warnings": [], "symbols": syms}
    except json.JSONDecodeError as e:
        return {
            "ok": False,
            "language": "json",
            "server_used": "json-parser",
            "diagnostics_received": True,
            "errors": [{"line": e.lineno, "col": e.colno, "message": e.msg, "source": "json-parser"}],
            "warnings": [],
            "symbols": [],
        }


def _check_html_builtin(filename: str, content: str) -> dict[str, Any]:
    parser = _HTMLStructureCheck()
    try:
        parser.feed(content)
        parser.close()
    except Exception as e:
        parser.errors.append({"line": 1, "col": 1, "message": str(e), "source": "html-structure"})
    for tag, ln in parser.stack:
        if tag in ("html", "head", "body", "script", "style", "main", "section", "div", "form", "table"):
            parser.errors.append({"line": ln, "col": 1, "message": f"Unclosed <{tag}> tag", "source": "html-structure"})
    return {
        "ok": len(parser.errors) == 0 and parser.tags_seen > 0,
        "language": "html",
        "server_used": "html-structure",
        "diagnostics_received": True,
        "errors": parser.errors,
        "warnings": [],
        "symbols": [],
    }


def check_code_with_lsp(
    filename: str,
    content: str,
    *,
    prefer_external_lsp: bool = True,
    timeout_s: float = 4.0,
) -> dict[str, Any]:
    """Verify code using the matching installed LSP server (or instant built-in verifier)."""
    ext = Path(filename).suffix.lower()
    if ext == ".json":
        return _check_json_builtin(filename, content)
    if ext in (".html", ".htm"):
        return _check_html_builtin(filename, content)
    if ext == ".py":
        py_res = _check_python_builtin(filename, content)
        if not py_res["ok"]:
            return py_res
        if prefer_external_lsp:
            srv = detect_lsp_servers()["servers"].get("python") or {}
            if srv.get("available") and srv.get("cmd"):
                lsp_res = _run_stdio_lsp_check(srv["cmd"], "python", filename, content, timeout_s=timeout_s)
                if lsp_res.get("diagnostics_received"):
                    return lsp_res
        return py_res

    # Match C/C++, TypeScript/JS, Rust, Go against live installed LSP servers
    detected = detect_lsp_servers()["servers"]
    for lang, spec in LSP_REGISTRY.items():
        if ext in spec["extensions"]:
            srv = detected.get(lang) or {}
            if prefer_external_lsp and srv.get("available") and srv.get("cmd"):
                return _run_stdio_lsp_check(srv["cmd"], spec["language_id"], filename, content, timeout_s=timeout_s)
            return {
                "ok": True,
                "language": spec["language_id"],
                "server_used": "none_installed",
                "diagnostics_received": False,
                "errors": [],
                "warnings": [{"line": 1, "col": 1, "message": f"No LSP server installed for {lang}", "source": "lsp_bridge"}],
                "symbols": [],
            }

    return {
        "ok": True,
        "language": "text",
        "server_used": "passthrough",
        "diagnostics_received": False,
        "errors": [],
        "warnings": [],
        "symbols": [],
    }


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="LittleBit-Hermes LSP Verification Bridge")
    ap.add_argument("cmd", choices=["detect", "check"])
    ap.add_argument("--file", default="")
    args = ap.parse_args()
    if args.cmd == "detect":
        print(json.dumps(detect_lsp_servers(), indent=2))
    else:
        p = Path(args.file)
        print(json.dumps(check_code_with_lsp(p.name, p.read_text(encoding="utf-8")), indent=2))
