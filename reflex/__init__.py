"""LittleBit-Hermes Abstain-First Reflex Engine.

Core invariant:
  If the local model does not have verified muscle memory for a task or its
  calibrated token confidence is below threshold, it MUST NOT guess or execute
  actions — it abstains honestly, explains why, and offers escalation + learning.
"""
from .competence import CompetenceLedger, SkillRecord, install_business_pack, list_business_packs
from .crystallizer import crystallize_workflow
from .hotload import capture_cloud_turn, hotload_status, sync_existing_skills_and_history
from .router import ReflexDecision, evaluate_reflex, record_mastery_example

__all__ = [
    "CompetenceLedger",
    "SkillRecord",
    "ReflexDecision",
    "evaluate_reflex",
    "record_mastery_example",
    "install_business_pack",
    "list_business_packs",
    "sync_existing_skills_and_history",
    "capture_cloud_turn",
    "hotload_status",
    "crystallize_workflow",
]
