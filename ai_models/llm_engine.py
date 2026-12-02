from __future__ import annotations
import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

import httpx
import numpy as np
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_CHAT_MODEL = os.getenv("OLLAMA_CHAT_MODEL", os.getenv("OLLAMA_MODEL", "qwen2.5:7b-instruct"))


class IncidentReport(BaseModel):
    incident_summary: str = Field(min_length=10, max_length=2000)
    root_cause_chain: List[str] = Field(min_length=1, max_length=10)
    prioritized_actions: List[str] = Field(min_length=4, max_length=4)
    cited_sop_sections: List[str] = Field(default_factory=list)
    severity_estimate: Literal["WARNING", "HIGH", "CRITICAL"]


async def retrieve_sops(
    db: Any,
    zone: str,
    query_text: str,
    k: int = 3,
) -> Tuple[List[Dict[str, Any]], str]:
    from scripts.ingest_sops import deterministic_hash_embedding, load_all_sops

    q_vec = deterministic_hash_embedding(query_text)
    records = load_all_sops()
    filtered = [r for r in records if r.get("zone") in (zone, "ALL")]
    if not filtered:
        filtered = records

    scored = []
    for rec in filtered:
        emb = deterministic_hash_embedding(rec["content"])
        sim = float(np.dot(q_vec, emb))
        scored.append(
            {
                "doc_title": rec["doc_title"],
                "document_id": rec["document_id"],
                "section_ref": rec["section_ref"],
                "zone": rec["zone"],
                "hazard_tag": rec["hazard_tag"],
                "content": rec["content"],
                "similarity": round(sim, 4),
            }
        )
    scored.sort(key=lambda x: x["similarity"], reverse=True)
    return scored[:k], "in_memory"


class LLMEngine:
    def __init__(self):
        self.client = None
        self.use_openai = bool(OPENAI_API_KEY)
        if self.use_openai:
            try:
                import openai
                self.client = openai.AsyncOpenAI(api_key=OPENAI_API_KEY)
            except ImportError:
                self.use_openai = False

    async def generate_structured_incident(
        self,
        zone: str,
        risk_score: int,
        risk_level: str,
        triggered_rules: List[Any],
        sensor_data: Dict[str, float],
        anomaly_score: float = 0.0,
        primary_driver: str = "unknown",
        ttf_minutes: Optional[float] = None,
        limiting_gas: str = "none",
        top_interaction: str = "unknown",
        db: Any = None,
    ) -> Dict[str, Any]:
        rule_codes = [getattr(r, "rule_code", str(r)) for r in triggered_rules]
        query = f"{zone} {risk_level} {' '.join(rule_codes)} {primary_driver} {limiting_gas}"
        sops, retrieval_provider = await retrieve_sops(db, zone, query, k=3)
        cited_refs = [s["section_ref"] for s in sops]

        prompt = (
            f"Zone: {zone} | Risk: {risk_score}/100 ({risk_level}) | Rules: {rule_codes} | "
            f"Driver: {primary_driver} | TTF: {ttf_minutes}m ({limiting_gas}) | Interaction: {top_interaction}\n"
            f"SOPs: {[(s['section_ref'], s['content'][:200]) for s in sops]}"
        )

        # Tier 1: OpenAI
        if self.use_openai and self.client is not None:
            try:
                resp = await self.client.beta.chat.completions.parse(
                    model=OPENAI_MODEL,
                    messages=[
                        {"role": "system", "content": "You are an industrial safety AI. Return structured IncidentReport JSON."},
                        {"role": "user", "content": prompt},
                    ],
                    response_format=IncidentReport,
                    temperature=0.0,
                )
                parsed = resp.choices[0].message.parsed
                return {
                    "generation_provider": "openai",
                    "retrieval_provider": retrieval_provider,
                    "model_name": OPENAI_MODEL,
                    "retrieved_sections": sops,
                    "report": parsed,
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                    "validation_status": "valid",
                }
            except Exception as exc:
                logger.warning("OpenAI structured generation failed, falling back: %s", exc)

        # Tier 2: Ollama
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.post(
                    f"{OLLAMA_BASE_URL}/api/chat",
                    json={
                        "model": OLLAMA_CHAT_MODEL,
                        "stream": False,
                        "format": IncidentReport.model_json_schema(),
                        "options": {"temperature": 0.0},
                        "messages": [
                            {"role": "system", "content": "Return valid JSON matching the IncidentReport schema."},
                            {"role": "user", "content": prompt},
                        ],
                    },
                )
                r.raise_for_status()
                content = r.json()["message"]["content"]
                parsed = IncidentReport.model_validate_json(content)
                return {
                    "generation_provider": "ollama",
                    "retrieval_provider": retrieval_provider,
                    "model_name": OLLAMA_CHAT_MODEL,
                    "retrieved_sections": sops,
                    "report": parsed,
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                    "validation_status": "valid",
                }
        except Exception as exc:
            logger.debug("Ollama structured generation unavailable, using deterministic fallback: %s", exc)

        # Tier 3: Deterministic fallback
        sev: Literal["WARNING", "HIGH", "CRITICAL"] = (
            "CRITICAL" if risk_level == "CRITICAL" else ("HIGH" if risk_level == "HIGH" else "WARNING")
        )
        actions = [
            f"Verify {primary_driver} sensor readings in {zone} and notify control-room operator.",
            f"Follow {cited_refs[0] if cited_refs else 'site SOP'} for immediate hazard containment.",
            "Suspend nearby ignition sources and confirm ventilation status.",
            "Escalate to authorized site safety officer before any re-entry or reset.",
        ]
        report = IncidentReport(
            incident_summary=(
                f"Compound {sev} hazard detected in {zone} (risk_score={risk_score}/100). "
                f"Model-indicated driver: {primary_driver}; limiting gas: {limiting_gas} (TTF={ttf_minutes}m)."
            ),
            root_cause_chain=[
                f"Model-indicated relationship: {top_interaction}",
                f"Potential contributing condition: {primary_driver} anomaly (score={anomaly_score:.2f})",
                f"Requires operator verification against rules: {', '.join(rule_codes) or 'none'}",
            ],
            prioritized_actions=actions,
            cited_sop_sections=cited_refs,
            severity_estimate=sev,
        )
        return {
            "generation_provider": "deterministic_fallback",
            "retrieval_provider": retrieval_provider,
            "model_name": "deterministic-v1",
            "retrieved_sections": sops,
            "report": report,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "validation_status": "valid",
        }

    async def generate_incident_report(
        self,
        zone: str,
        risk_score: int,
        risk_level: str,
        triggered_rules: List[Any],
        sensor_data: Dict[str, float],
        anomaly_flag: bool = False,
        anomaly_score: float = 0.0,
        permits: Optional[List[Dict]] = None,
        equipment: Optional[Dict[str, Any]] = None,
        timestamp: str = "",
    ) -> Dict[str, Any]:
        res = await self.generate_structured_incident(
            zone=zone,
            risk_score=risk_score,
            risk_level=risk_level,
            triggered_rules=triggered_rules,
            sensor_data=sensor_data,
            anomaly_score=anomaly_score,
        )
        rep: IncidentReport = res["report"]
        return {
            "title": f"{rep.severity_estimate} Incident in {zone}",
            "summary": rep.incident_summary,
            "ai_explanation": " -> ".join(rep.root_cause_chain),
            "risk_score": risk_score,
            "severity": rep.severity_estimate,
            "zone": zone,
            "recommended_actions": rep.prioritized_actions,
            "cited_sop_sections": rep.cited_sop_sections,
            "generation_provider": res["generation_provider"],
            "retrieval_provider": res["retrieval_provider"],
            "generated_at": res["generated_at"],
        }


_llm_engine: Optional[LLMEngine] = None


def get_llm_engine() -> LLMEngine:
    global _llm_engine
    if _llm_engine is None:
        _llm_engine = LLMEngine()
    return _llm_engine
