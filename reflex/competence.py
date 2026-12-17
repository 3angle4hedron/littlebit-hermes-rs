"""Skill Muscle-Memory & Competence Ledger for LittleBit-Hermes.

Tracks exactly which skills and tools the local model has actually learned and
verified — enforcing the Abstain-First invariant so untrained capabilities never
execute or hallucinate actions.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(os.environ.get("LITTLEBIT_ROOT") or Path(__file__).resolve().parents[1])
PACKS_DIR = PROJECT_ROOT / "packs"
LEDGER_PATH = PROJECT_ROOT / "reflex" / "competence_ledger.json"
DATASETS_DIR = PROJECT_ROOT / "littlebit3" / "datasets"

# Default safety thresholds for executing vs abstaining
DEFAULT_MIN_EXAMPLES = 5
DEFAULT_MIN_EVAL_PASS = 0.80
DEFAULT_MIN_CONFIDENCE = 0.72
DEFAULT_MIN_MATCH_SCORE = 0.22


@dataclass
class SkillRecord:
    skill_id: str
    title: str
    domain: str
    description: str
    triggers: list[str] = field(default_factory=list)
    allowed_tools: list[str] = field(default_factory=list)
    read_only: bool = True
    examples_collected: int = 0
    examples_trained: int = 0
    eval_pass_rate: float = 0.0
    confidence_floor: float = DEFAULT_MIN_CONFIDENCE
    min_examples_required: int = DEFAULT_MIN_EXAMPLES
    trained_model: str = ""
    last_trained_at: int = 0
    abstain_policy: str = "strict"  # strict | advisory

    @property
    def status(self) -> str:
        """Return 'mastered', 'learning', or 'untrained'."""
        if (
            self.examples_trained >= self.min_examples_required
            and self.eval_pass_rate >= DEFAULT_MIN_EVAL_PASS
        ):
            return "mastered"
        if self.examples_collected > 0 or self.examples_trained > 0:
            return "learning"
        return "untrained"

    @property
    def can_execute(self) -> bool:
        return self.status == "mastered"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["status"] = self.status
        d["can_execute"] = self.can_execute
        return d


_STOPWORDS = frozenset(
    "a an and are as at be by can do for from has have how if in into is it its of on or "
    "our that the their them then there these this to was were what when where which who "
    "will with your you".split()
)


def _tokenize(text: str) -> set[str]:
    return {
        t for t in re.findall(r"[a-z0-9_]+", (text or "").lower())
        if len(t) >= 2 and t not in _STOPWORDS
    }


class CompetenceLedger:
    """Persistent registry of local model muscle memory across Hermes skills & business packs."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else LEDGER_PATH
        self.skills: dict[str, SkillRecord] = {}
        self.load()

    def load(self) -> None:
        if not self.path.is_file():
            self.skills = {}
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self.skills = {}
            for sid, rec in (raw.get("skills") or {}).items():
                clean = {k: v for k, v in rec.items() if k in SkillRecord.__dataclass_fields__}
                self.skills[sid] = SkillRecord(**clean)
        except Exception:
            self.skills = {}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": 1,
            "updated_at": int(time.time()),
            "skills": {sid: rec.to_dict() for sid, rec in sorted(self.skills.items())},
        }
        tmp = self.path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def upsert_skill(self, rec: SkillRecord) -> SkillRecord:
        self.skills[rec.skill_id] = rec
        self.save()
        return rec

    def register_training_result(
        self,
        skill_id: str,
        *,
        examples_trained: int,
        eval_pass_rate: float,
        trained_model: str = "",
    ) -> SkillRecord:
        if skill_id not in self.skills:
            raise KeyError(f"Unknown skill_id: {skill_id}")
        rec = self.skills[skill_id]
        rec.examples_trained = max(rec.examples_trained, int(examples_trained))
        rec.eval_pass_rate = float(eval_pass_rate)
        if trained_model:
            rec.trained_model = trained_model
        rec.last_trained_at = int(time.time())
        self.save()
        return rec

    def increment_collected(self, skill_id: str, delta: int = 1) -> SkillRecord | None:
        rec = self.skills.get(skill_id)
        if not rec:
            return None
        rec.examples_collected += int(delta)
        self.save()
        return rec

    def match_skill(self, prompt: str) -> tuple[SkillRecord | None, float]:
        """Match a user prompt to the closest registered skill using trigger & domain overlap."""
        p_low = (prompt or "").lower()
        p_toks = _tokenize(p_low)
        if not p_toks or not self.skills:
            return None, 0.0

        best_rec: SkillRecord | None = None
        best_score = 0.0
        for rec in self.skills.values():
            # Word-boundary match: "all" must not hit "small", "set" not "reset".
            phrase_hits = sum(
                1 for tr in rec.triggers
                if tr and re.search(rf"(?<![a-z0-9]){re.escape(tr.lower())}(?![a-z0-9])", p_low)
            )
            trigger_toks = _tokenize(" ".join(rec.triggers + [rec.title, rec.domain, rec.description]))
            overlap = len(p_toks & trigger_toks)
            score = (phrase_hits * 0.45) + (overlap / max(len(p_toks), 3)) * 0.65
            if score > best_score:
                best_score = score
                best_rec = rec

        if best_score < DEFAULT_MIN_MATCH_SCORE:
            return None, round(best_score, 3)
        return best_rec, round(min(1.0, best_score), 3)

    def summary(self) -> dict[str, Any]:
        all_recs = [r.to_dict() for r in self.skills.values()]
        mastered = [r for r in all_recs if r["status"] == "mastered"]
        learning = [r for r in all_recs if r["status"] == "learning"]
        untrained = [r for r in all_recs if r["status"] == "untrained"]
        return {
            "ledger_path": str(self.path),
            "total_skills": len(all_recs),
            "mastered_count": len(mastered),
            "learning_count": len(learning),
            "untrained_count": len(untrained),
            "skills": all_recs,
        }


def list_business_packs(packs_dir: Path | None = None) -> list[dict[str, Any]]:
    pdir = Path(packs_dir) if packs_dir else PACKS_DIR
    out: list[dict[str, Any]] = []
    if not pdir.is_dir():
        return out
    for p in sorted(pdir.glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            out.append({
                "pack_id": d.get("pack_id", p.stem),
                "name": d.get("name", p.stem),
                "domain": d.get("domain", "general"),
                "description": d.get("description", ""),
                "skill_count": len(d.get("skills", [])),
                "example_count": len(d.get("examples", [])),
                "path": str(p),
            })
        except Exception:
            continue
    return out


def install_business_pack(
    pack_id: str,
    *,
    ledger: CompetenceLedger | None = None,
    packs_dir: Path | None = None,
    datasets_dir: Path | None = None,
) -> dict[str, Any]:
    """Install a business skill pack: register its skills in the CompetenceLedger (initially 'learning'
    until trained & eval-verified!) and stage its curated starter examples into the training queue."""
    pdir = Path(packs_dir) if packs_dir else PACKS_DIR
    ddir = Path(datasets_dir) if datasets_dir else DATASETS_DIR
    pack_path = pdir / f"{pack_id}.json"
    if not pack_path.is_file():
        return {"ok": False, "error": f"Pack not found: {pack_id} (available: {[x['pack_id'] for x in list_business_packs(pdir)]})"}

    data = json.loads(pack_path.read_text(encoding="utf-8"))
    led = ledger or CompetenceLedger()
    examples = data.get("examples", [])

    # Count starter examples per skill
    ex_per_skill: dict[str, int] = {}
    for ex in examples:
        sid = ex.get("skill_id", "")
        if sid:
            ex_per_skill[sid] = ex_per_skill.get(sid, 0) + 1

    installed_skills = []
    for sk in data.get("skills", []):
        sid = sk["skill_id"]
        existing = led.skills.get(sid)
        rec = SkillRecord(
            skill_id=sid,
            title=sk["title"],
            domain=sk.get("domain", data.get("domain", "business")),
            description=sk.get("description", ""),
            triggers=list(sk.get("triggers", [])),
            allowed_tools=list(sk.get("allowed_tools", [])),
            read_only=bool(sk.get("read_only", True)),
            examples_collected=max(existing.examples_collected if existing else 0, ex_per_skill.get(sid, 0)),
            examples_trained=existing.examples_trained if existing else 0,
            eval_pass_rate=existing.eval_pass_rate if existing else 0.0,
            confidence_floor=float(sk.get("confidence_floor", DEFAULT_MIN_CONFIDENCE)),
            min_examples_required=int(sk.get("min_examples_required", DEFAULT_MIN_EXAMPLES)),
            trained_model=existing.trained_model if existing else "",
            last_trained_at=existing.last_trained_at if existing else 0,
            abstain_policy=sk.get("abstain_policy", "strict"),
        )
        led.upsert_skill(rec)
        installed_skills.append(rec.to_dict())

    # Write pack examples to teacher_traces.jsonl (deduplicated by pack tag)
    ddir.mkdir(parents=True, exist_ok=True)
    pack_jsonl = ddir / f"pack_{pack_id}.jsonl"
    with open(pack_jsonl, "w", encoding="utf-8") as fh:
        for ex in examples:
            fh.write(json.dumps({
                "source": f"pack:{pack_id}",
                "skill_id": ex.get("skill_id", ""),
                "messages": ex["messages"],
            }, ensure_ascii=False) + "\n")

    return {
        "ok": True,
        "pack_id": pack_id,
        "name": data.get("name", pack_id),
        "installed_skills": installed_skills,
        "examples_staged": len(examples),
        "pack_dataset": str(pack_jsonl),
        "note": "Skills start in 'learning' status and will strictly ABSTAIN until trained & verified above pass threshold.",
    }
