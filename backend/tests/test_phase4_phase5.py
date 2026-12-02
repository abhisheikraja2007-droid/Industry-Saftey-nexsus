from __future__ import annotations
import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import numpy as np

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(ROOT_DIR / "backend"))

from ai_models.llm_engine import IncidentReport, LLMEngine, retrieve_sops
from scripts.ingest_sops import deterministic_hash_embedding, load_all_sops


def test_sop_ingestion_and_embeddings():
    records = load_all_sops()
    assert len(records) == 10
    v1 = deterministic_hash_embedding(records[0]["content"])
    v2 = deterministic_hash_embedding(records[0]["content"])
    assert v1.shape == (768,)
    assert np.all(np.isfinite(v1))
    assert np.allclose(v1, v2)
    assert abs(float(np.linalg.norm(v1)) - 1.0) < 1e-5


def test_sop_retrieval_and_llm_cascade():
    async def _run():
        sops, prov = await retrieve_sops(None, "Zone-D", "methane leak hot work fan failure", k=3)
        assert len(sops) == 3
        assert prov == "in_memory"

        engine = LLMEngine()
        # Deterministic fallback when OpenAI & Ollama are offline
        with patch("httpx.AsyncClient.post", side_effect=RuntimeError("offline")):
            res = await engine.generate_structured_incident(
                zone="Zone-D",
                risk_score=88,
                risk_level="CRITICAL",
                triggered_rules=[],
                sensor_data={"gas_ch4": 28.0},
                anomaly_score=0.91,
                primary_driver="gas_ch4",
                ttf_minutes=4.2,
                limiting_gas="gas_ch4",
                top_interaction="permit_type x gas_forecast_intelligence",
            )
        assert res["generation_provider"] == "deterministic_fallback"
        assert isinstance(res["report"], IncidentReport)
        assert len(res["report"].prioritized_actions) == 4
        assert res["report"].severity_estimate == "CRITICAL"

    asyncio.run(_run())
