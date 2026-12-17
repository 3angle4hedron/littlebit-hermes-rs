"""LittleBit-Hermes Abstain-First Reflex Engine.

Core invariant:
  If the local model does not have verified muscle memory for a task or its
  calibrated token confidence is below threshold, it MUST NOT guess or execute
  actions — it abstains honestly, explains why, and offers escalation + learning.
"""
from .architect import build_model_pipeline, list_architect_jobs, plan_model_for_goal, start_architect_job
from .competence import CompetenceLedger, SkillRecord, install_business_pack, list_business_packs
from .crystallizer import crystallize_workflow
from .evaluator import evaluate_multiple_skills, evaluate_skill_live, load_eval_cases_for_skill
from .hotload import capture_cloud_turn, hotload_status, sync_existing_skills_and_history
from .lsp_bridge import check_code_with_lsp, detect_lsp_servers
from .mcp_bridge import discover_hermes_mcp_servers, introspect_mcp_to_pack, list_mcp_server_tools, validate_mcp_tool_call
from .router import ReflexDecision, evaluate_reflex, local_api_base, record_mastery_example
from .shadow import get_shadow_status, run_shadow_comparison, set_shadow_mode
from .skill_shop import inspect_and_stage_skill, search_skill_shop, stage_topic_from_shop
from .swarm import (
    build_swarm_preset,
    dispatch_swarm_task,
    ensure_base_gguf,
    get_swarm_status,
    list_swarm_presets,
    plan_swarm,
    scan_trained_swarm_assets,
    start_multi_port_swarm,
    start_shared_lora_swarm,
    stop_swarm,
)

__all__ = [
    "CompetenceLedger",
    "SkillRecord",
    "ReflexDecision",
    "evaluate_reflex",
    "local_api_base",
    "record_mastery_example",
    "install_business_pack",
    "list_business_packs",
    "sync_existing_skills_and_history",
    "capture_cloud_turn",
    "hotload_status",
    "crystallize_workflow",
    "search_skill_shop",
    "inspect_and_stage_skill",
    "stage_topic_from_shop",
    "evaluate_skill_live",
    "evaluate_multiple_skills",
    "load_eval_cases_for_skill",
    "run_shadow_comparison",
    "get_shadow_status",
    "set_shadow_mode",
    "detect_lsp_servers",
    "check_code_with_lsp",
    "discover_hermes_mcp_servers",
    "list_mcp_server_tools",
    "introspect_mcp_to_pack",
    "validate_mcp_tool_call",
    "plan_model_for_goal",
    "build_model_pipeline",
    "start_architect_job",
    "list_architect_jobs",
    "list_swarm_presets",
    "plan_swarm",
    "start_multi_port_swarm",
    "start_shared_lora_swarm",
    "stop_swarm",
    "get_swarm_status",
    "dispatch_swarm_task",
    "scan_trained_swarm_assets",
    "ensure_base_gguf",
    "build_swarm_preset",
]
