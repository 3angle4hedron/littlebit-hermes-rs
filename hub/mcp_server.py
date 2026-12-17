#!/usr/bin/env python3
"""Stdio MCP Server exposing 'A LittleBit Of Hermes' to ANY MCP client (Hermes, Claude Code, Codex, Cursor, VS Code).

Implements Model Context Protocol JSON-RPC 2.0 over stdio (initialize, tools/list, tools/call).
Zero external dependencies (pure Python stdlib).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(PROJECT_ROOT), str(PROJECT_ROOT / "hub"), str(PROJECT_ROOT / "littlebit3")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    from littlebit_version import __version__ as LITTLEBIT_VERSION
except ImportError:  # installed plugin without the repo root on path
    # Not a release number: inside the repository the import above always wins.
    LITTLEBIT_VERSION = "0.0.0"

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "littlebit_architect_plan",
        "description": "Plan a custom local model for any user goal: picks the optimal base model for hardware (RTX 3060 Ti / S25 Ultra), finds matching Business Packs & Hermes Skill Shop skills, and presents the Focused / Parts / All Hermes scope options.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "goal": {"type": "string", "description": "Plain-English description of what you want the local model to do."},
                "target_device": {"type": "string", "enum": ["linux", "s25_ultra"], "default": "linux"},
                "hermes_scope": {"type": "string", "enum": ["ask", "focused", "parts", "all"], "default": "ask"},
            },
            "required": ["goal"],
        },
    },
    {
        "name": "littlebit_reflex_evaluate",
        "description": "Evaluate a prompt through the Abstain-First Competence Gate (Skill Match, Muscle Memory, Schema/Safety, LSP Verification, Confidence Floor).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "Prompt to test against local muscle memory."},
                "dry_run": {"type": "boolean", "default": True},
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "littlebit_skill_shop_search",
        "description": "Search the live Hermes Skill Shop (skills.sh, ClawHub, browse-sh, GitHub) for skills to stage directly into local GPU training.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Topic or skill keyword to search."},
                "limit": {"type": "integer", "default": 10},
            },
            "required": ["query"],
        },
    },
    {
        "name": "littlebit_lsp_check",
        "description": "Verify code using installed local LSP servers (clangd, typescript-language-server, rust-analyzer, gopls) or built-in Python/JSON/HTML checkers.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "Filename with extension (e.g. app.py, index.html, main.cpp, app.ts)."},
                "content": {"type": "string", "description": "Source code text to verify."},
            },
            "required": ["filename", "content"],
        },
    },
    {
        "name": "littlebit_shadow_status",
        "description": "Inspect Shadow Mode agreement metrics across learning skills and see which skills are ready to auto-graduate to $0 local execution.",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "littlebit_packs_list",
        "description": "List all installed and available Business Skill Packs in A LittleBit Of Hermes.",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
]


def _handle_tool_call(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "littlebit_architect_plan":
        from reflex.architect import plan_model_for_goal
        return plan_model_for_goal(
            goal=str(args.get("goal") or ""),
            target_device=str(args.get("target_device") or "linux"),
            hermes_scope=str(args.get("hermes_scope") or "ask"),
            include_skill_shop=False,  # fast non-blocking response; call skill_shop_search for live lookup
        )
    if name == "littlebit_reflex_evaluate":
        from reflex.router import evaluate_reflex
        dec = evaluate_reflex(str(args.get("prompt") or ""), dry_run=bool(args.get("dry_run", True)))
        return {"ok": True, **dec.to_dict()}
    if name == "littlebit_skill_shop_search":
        from reflex.skill_shop import search_skill_shop
        return search_skill_shop(str(args.get("query") or ""), limit=int(args.get("limit") or 10))
    if name == "littlebit_lsp_check":
        from reflex.lsp_bridge import check_code_with_lsp
        return check_code_with_lsp(str(args.get("filename") or "check.py"), str(args.get("content") or ""))
    if name == "littlebit_shadow_status":
        from reflex.shadow import get_shadow_status
        return get_shadow_status()
    if name == "littlebit_packs_list":
        from reflex.competence import list_business_packs
        return {"ok": True, "packs": list_business_packs()}
    return {"ok": False, "error": f"Unknown tool: {name}"}


def _write_resp(obj: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def serve_stdio() -> None:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            continue
        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}

        if method == "initialize":
            _write_resp({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "a-littlebit-of-hermes", "version": LITTLEBIT_VERSION},
                },
            })
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            _write_resp({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"tools": MCP_TOOLS},
            })
        elif method == "tools/call":
            tname = str(params.get("name") or "")
            targs = params.get("arguments") or {}
            try:
                out = _handle_tool_call(tname, targs)
                _write_resp({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(out, indent=2, ensure_ascii=False)}],
                        "isError": not bool(out.get("ok", True)),
                    },
                })
            except Exception as e:
                _write_resp({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps({"ok": False, "error": str(e)})}],
                        "isError": True,
                    },
                })
        elif req_id is not None:
            _write_resp({
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            })


if __name__ == "__main__":
    serve_stdio()
