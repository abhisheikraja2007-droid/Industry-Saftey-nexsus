# 🏭 Industrial Safety Nexus — AI-Powered Compound Hazard Detection

> **Production-grade industrial safety intelligence system** correlating real-time sensor streams, equipment telemetry, work permits, shift rosters and CCTV PPE detection to identify compound hazards before they escalate.

Industrial Safety Nexus combines multivariate anomaly detection, probabilistic gas forecasting, multimodal risk fusion and SOP-grounded incident intelligence in a low-latency inference pipeline.

[![CI/CD](https://github.com/abhisheikraja2007-droid/industrial-safety-nexus/actions/workflows/ci.yml/badge.svg)](https://github.com/abhisheikraja2007-droid/industrial-safety-nexus/actions/workflows/ci.yml)
[![Security](https://img.shields.io/badge/security-scanning-enabled-blue)](https://github.com/abhisheikraja2007-droid/industrial-safety-nexus/actions/workflows/ci.yml)
[![Docker](https://img.shields.io/badge/docker-ghcr.io-blue)](https://github.com/abhisheikraja2007-droid/industrial-safety-nexus/pkgs/container/industrial-safety-nexus)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

---

## 🎯 Key Highlights

Industrial Safety Nexus has evolved from a conventional rule-based monitoring system into a six-phase ML-powered compound hazard intelligence platform.

| Capability | Architecture | Verified Performance |
|---|---|---:|
| Multivariate anomaly detection | MTAD-GAT + Redis sliding window | 0.9987 ROC-AUC |
| Anomaly classification | MTAD-GAT | 0.9770 F1 |
| MTAD-GAT inference | ONNX Runtime | 0.469 ms P50 / 0.792 ms P95 |
| Gas trajectory forecasting | PatchTST + RevIN + quantile regression | 0.562 ms P50 / 0.963 ms P95 |
| Compound risk fusion | Cross-Attention multimodal model | 0.282 ms P50 / 0.418 ms P95 |
| Combined three-model inference | Sequential ONNX Runtime pipeline | **2.463 ms P95** |
| Target combined inference latency | End-to-end three-model inference | <5.0 ms P95 |

<text>

</text>

> **Performance note:** These are the reported measurements from the completed ML upgrade. The combined three-model P95 is measured separately from database operations, WebSocket delivery, Celery processing, SOP retrieval and LLM generation. Benchmark results depend on hardware, execution provider, batch size and runtime configuration.

---

## 🏗️ Six-Phase System Architecture

The system is organized into six implementation phases.

| Phase | Component | Primary Responsibility |
|---|---|---|
| 0 | Infrastructure and multimodal data pipeline | PostgreSQL, pgvector, Redis, telemetry schemas and sequence preparation |
| 1 | MTAD-GAT anomaly detection | Multivariate temporal and feature-level anomaly detection |
| 2 | PatchTST gas forecasting | Probabilistic gas trajectories and analytical time-to-threshold |
| 3 | Cross-Attention risk fusion | Correlation of operational context with telemetry-derived features |
| 4 | SOP RAG and incident intelligence | pgvector retrieval and structured OpenAI/Ollama incident generation |
| 5 | Dashboard and HITL integration | Async Celery workflows, operator feedback and end-to-end benchmarking |

### High-level architecture

```mermaid
flowchart TD
    A["MQTT Sensors / Equipment / Operational Events"] --> B["Mosquitto MQTT Broker"]
    B --> C["Async Telemetry Listener"]
    C --> D["Redis Zone Sliding Window"]
    D --> E["MTAD-GAT Anomaly Detector"]
    E --> F["PatchTST Gas Forecaster"]
    F --> G["Cross-Attention Risk Fusion"]
    G --> H["Deterministic Safety Rules"]
    H --> I["Risk and Alert Persistence"]
    I --> J["WebSocket Manager"]
    J --> K["React Dashboard"]

    H --> L{"HIGH / CRITICAL?"}
    L -->|Yes| M["Celery Incident Task"]
    M --> N["pgvector SOP Retrieval"]
    N --> O["Structured Incident Engine"]
    O --> P["OpenAI GPT-4o"]
    O --> Q["Local Ollama Qwen2.5"]
    O --> R["Deterministic Fallback"]
    P --> S["Validated IncidentReport"]
    Q --> S
    R --> S
    S --> T["incident_reports"]
    T --> J

    U["Operator Feedback"] --> V["HITL Feedback API"]
    V --> I
```

### Real-time and asynchronous execution

The architecture deliberately separates safety inference from language-model processing.

**Real-time path**

```text
MQTT
  ↓
Redis Feature Buffer
  ↓
MTAD-GAT
  ↓
PatchTST
  ↓
Cross-Attention Fusion
  ↓
Deterministic Safety Rules
  ↓
Alert Persistence + WebSocket Broadcast
```

**Asynchronous incident intelligence path**

```text
HIGH / CRITICAL Alert
  ↓
Celery Task Queue
  ↓
SOP Retrieval (pgvector)
  ↓
OpenAI → Ollama → Deterministic Fallback
  ↓
Pydantic IncidentReport Validation
  ↓
PostgreSQL incident_reports
  ↓
WebSocket Notification
```

LLM generation does not block the MQTT telemetry inference path.

---

## 🧠 Core ML Architecture

### Phase 0 — Infrastructure and multimodal sequence pipeline

**Technology:** PostgreSQL 16, pgvector, Redis, SQLAlchemy, Alembic, Python.

Responsibilities:

- PostgreSQL persistence and schema synchronization.
- pgvector extension and HNSW vector indexing.
- Redis-based per-zone sliding-window storage.
- Multimodal sensor and equipment sequence preparation.
- Training and validation dataset generation.
- Normal-training-only normalization statistics.
- Versioned model and feature contracts.

The Phase 1 temporal input uses a sliding sequence with the shape:

```text
(Batch, Sequence Length, Features)
(B, 30, 10)
```

The feature contract includes gas concentrations, temperature, fan RPM, vibration and temporal/differential features.

### Phase 1 — MTAD-GAT Multivariate Anomaly Detection

<text weight="semibold" size="md">Architecture</text>

**MTAD-GAT — Multivariate Time-Series Anomaly Detection using Graph Attention Networks**

The legacy stateless Isolation Forest detector has been upgraded to a temporal and feature-aware neural architecture.

```mermaid
flowchart TD
    A["Redis Sliding Window (B, 30, 10)"] --> B["Temporal Convolution"]
    B --> C["Feature GATv2"]
    B --> D["Temporal GATv2"]
    C --> E["GRU Representation"]
    D --> E
    E --> F["Forecasting Head"]
    E --> G["Reconstruction Head"]
    F --> H["Composite Anomaly Score"]
    G --> H
    H --> I["POT / GPD Threshold Calibration"]
    I --> J["ONNX Runtime Detection"]
```

**Key characteristics**

- Feature-level graph attention.
- Temporal graph attention.
- GRU-based temporal representation.
- Forecasting and reconstruction objectives.
- Composite anomaly scoring.
- POT/GPD threshold calibration.
- ONNX Runtime inference.

**Reported validation results**

| Metric | Result |
|---|---:|
| ROC-AUC | **0.9987** |
| F1 Score | **0.9770** |
| Recall | **1.0000** |
| P50 inference latency | 0.469 ms |
| P95 inference latency | 0.792 ms |

The reported evaluation covered exhaust fan stall, bearing degradation and H₂S leak scenarios.

### Phase 2 — PatchTST Probabilistic Gas Forecasting

**Architecture:** Channel-Independent PatchTST + RevIN + Quantile Forecasting.

Unlike reactive threshold-only monitoring, PatchTST predicts future gas concentration trajectories and supports analytical time-to-threshold estimation.

```mermaid
flowchart TD
    A["Gas Input (B, 30, 3)"] --> B["RevIN Normalization"]
    B --> C["Overlapping Patches"]
    C --> D["Patch Projection"]
    D --> E["Positional Embedding"]
    E --> F["Transformer Encoder"]
    F --> G["Quantile Prediction Head"]
    G --> H["P10 / P50 / P90"]
    H --> I["RevIN Denormalization"]
    I --> J["Gas Trajectory"]
    J --> K["Analytical TTF Calculation"]
```

**Core features**

- Channel-independent PatchTST.
- Reversible Instance Normalization (RevIN).
- Overlapping temporal patches.
- Multi-horizon forecasting.
- P10, P50 and P90 prediction bounds.
- Quantile pinball loss.
- Physical-unit forecast outputs.
- Analytical time-to-threshold calculation.

**Forecast outputs**

```text
Gas Channels:
  CH4
  CO
  H2S

Forecast Horizons:
  T + 5 minutes
  T + 15 minutes
  T + 30 minutes

Quantiles:
  P10
  P50
  P90
```

The TTF engine estimates the time until a configured site threshold is reached, using the current concentration and predicted future trajectory.

TTF output must distinguish an immediate threshold condition, a crossing within the forecast horizon, and a condition beyond the forecast horizon.

| Metric | Result |
|---|---:|
| P50 inference latency | 0.562 ms |
| P95 inference latency | 0.963 ms |

### Phase 3 — Cross-Attention Multimodal Compound Risk Fusion

**Architecture:** Two-layer cross-attention fusion network with temperature-scaled risk calibration.

The system combines discrete operational context with continuous telemetry-derived representations.

**Operational context**

- `permit_type`
- `equipment_status`
- `shift_fatigue`
- `ppe_violation`

**Telemetry context**

- MTAD-GAT anomaly information.
- PatchTST gas trajectory and TTF.
- Equipment condition features.
- Rule-engine severity and active rule information.

```mermaid
flowchart TD
    A["Permit Type"] --> Q["Context Query Encoder"]
    B["Equipment Status"] --> Q
    C["Shift Fatigue"] --> Q
    D["PPE Violation"] --> Q

    E["Anomaly Features"] --> K["Telemetry Key / Value Encoder"]
    F["Gas Forecast + TTF"] --> K
    G["Equipment Telemetry"] --> K
    H["Rule Severity"] --> K

    Q --> X["Cross-Attention Fusion"]
    K --> X
    X --> Y["Residual + Feed Forward Layers"]
    Y --> Z["Risk Classification"]
    Z --> R["Temperature Calibration"]
    R --> S["Risk Score + Top Interaction"]
```

**Key characteristics**

- Explicit operational-context encoding.
- Telemetry key/value representations.
- Multi-head cross-attention.
- Residual connections and normalization.
- Risk classification.
- Temperature scaling.
- Model interaction attribution.
- HITL feedback integration.

Attention-derived interactions are model attribution signals, not proof of physical causation. Deterministic safety rules remain authoritative for configured emergency conditions.

| Metric | Result |
|---|---:|
| P50 inference latency | 0.282 ms |
| P95 inference latency | 0.418 ms |

### Combined ONNX inference performance

<badge color="success">Reported P95: 2.463 ms</badge>

| Model | P50 | P95 |
|---|---:|---:|
| MTAD-GAT | 0.469 ms | 0.792 ms |
| PatchTST | 0.562 ms | 0.963 ms |
| Cross-Attention Fusion | 0.282 ms | 0.418 ms |
| **Combined sequential pipeline** | Not separately specified | **2.463 ms** |
| **Target** | — | **<5.0 ms** |

The combined P95 is measured independently. It should not be calculated by adding the individual model P95 values because percentile statistics are not additive.

---

## 📚 Phase 4 — pgvector SOP RAG and Structured Incident Intelligence

Industrial Safety Nexus uses a retrieval-augmented generation pipeline to produce incident reports grounded in facility SOP documents.

### SOP knowledge base

Documents are maintained under:

```text
data/
└── sops/
    ├── SOP-GAS-01_methane_leak_isolation.md
    ├── SOP-VENT-02_exhaust_fan_failure_loto.md
    ├── SOP-HOT-03_hot_work_permit_suspension.md
    ├── SOP-TOX-04_h2s_co_evacuation_scba.md
    └── SOP-MECH-05_bearing_vibration_shutdown.md
```

SOP sections are indexed with metadata including:

- `doc_title`
- `document_id`
- `section_ref`
- `zone`
- `hazard_tag`
- `content`
- `document_version`

### Embedding and retrieval

| Component | Technology |
|---|---|
| Vector database | PostgreSQL 16 + pgvector |
| Embedding model | Ollama `nomic-embed-text` |
| Embedding dimension | 768 |
| Index | HNSW |
| Similarity | Cosine distance |
| Retrieval | Top-3 zone-aware SOP sections |
| Offline support | Deterministic feature-hashing fallback |

Embedding providers are tracked so vectors from incompatible embedding spaces are never mixed during retrieval.

### Three-tier structured incident engine

```mermaid
flowchart TD
    A["Alert + Model Context"] --> B["Zone-Aware SOP Retrieval"]
    B --> C["Retrieved SOP Excerpts"]
    C --> D{"Generation Provider"}
    D -->|Primary| E["OpenAI GPT-4o"]
    D -->|Air-Gapped| F["Ollama Qwen2.5 7B"]
    D -->|Fallback| G["Deterministic Synthesis"]
    E --> H["Pydantic Validation"]
    F --> H
    G --> H
    H --> I["Structured Incident Report"]
    I --> J["PostgreSQL Persistence"]
```

**Generation priority**

1. OpenAI `gpt-4o` structured output.
2. Local Ollama `qwen2.5:7b-instruct`.
3. Deterministic SOP-grounded fallback.

The common `IncidentReport` schema contains:

| Field | Description |
|---|---|
| `incident_summary` | Concise incident explanation |
| `root_cause_chain` | Ordered model-supported hypotheses |
| `prioritized_actions` | Four ordered SOP-grounded response actions |
| `cited_sop_sections` | Retrieved SOP section references |
| `severity_estimate` | WARNING, HIGH or CRITICAL |

The deterministic fallback preserves incident reporting capability when external AI services or database retrieval are unavailable, subject to available SOP context.

---

## 👨‍🚒 Phase 5 — Dashboard Integration and Human-in-the-Loop Feedback

### React dashboard

The dashboard integrates model outputs into the operator workflow.

| Component | Function |
|---|---|
| `RiskGauge.jsx` | Live risk score, TTF, anomaly attribution and cross-attention interaction |
| `Alerts.jsx` | Alert management and false-positive feedback |
| `IncidentReports.jsx` | Structured incident reports, root-cause chain and SOP citations |
| WebSocket hooks | Real-time telemetry and incident updates |

### Time-to-Threshold visualization

Example:

```text
CH4 LEL in 11.4m
```

The UI displays the limiting gas and forecast-based time-to-threshold when valid. Conditions beyond the forecast horizon are represented explicitly rather than as falsely precise countdowns.

### Human-in-the-loop feedback

Operators can submit false-positive feedback through:

```http
PATCH /api/alerts/{alert_id}/false-positive
```

Feedback is persisted for later review and model improvement.

A false-positive report is not automatically treated as a confirmed ground-truth label. Model retraining must use reviewed data, validation and version control.

### Asynchronous incident reports

HIGH and CRITICAL events can trigger Celery tasks.

The task performs:

1. Incident context retrieval.
2. SOP retrieval.
3. Structured incident generation.
4. Pydantic validation.
5. Report persistence.
6. WebSocket notification.

This keeps LLM generation outside the real-time inference path.

---

## 🎭 Live Demo — Compound Hazard Scenario

The simulator supports compound hazard escalation across sensor, equipment and operational context.

Example scenario progression:

| Stage | Event | Expected System Behavior |
|---|---|---|
| 1 | Normal operations | Establish baseline telemetry |
| 2 | Rising methane concentration | Detect developing gas trend |
| 3 | Hot-work permit active | Evaluate operational context |
| 4 | Exhaust fan degradation | Detect ventilation-related anomaly |
| 5 | Shift fatigue context changes | Update compound risk |
| 6 | PPE zone violation | Integrate vision/operational context |
| 7 | CO or H₂S escalation | Apply configured deterministic safety rules |
| 8 | HIGH / CRITICAL risk | Enqueue asynchronous incident generation |
| 9 | Remediation and operator review | Update risk state and feedback |

Run the existing simulator using the repository's supported commands:

```bash
docker-compose exec simulator python scenario_runner.py --speed 2.0
```

For MQTT mode:

```bash
docker-compose exec simulator python main.py --speed 2.0
```

The exact command and simulator options should match the current simulator implementation.

---

## 📡 API Reference

The following documents the existing project API surface. Verify route availability against the FastAPI OpenAPI specification for the current deployment.

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health` | Liveness probe |
| `GET` | `/ready` | Readiness probe |
| `GET` | `/live` | Process health |
| `GET` | `/metrics` | Prometheus metrics |
| `GET` | `/api/dashboard` | Dashboard state |
| `GET` | `/api/risk/score` | Current risk score |
| `GET` | `/api/risk/zones` | Zone-level risk |
| `POST` | `/api/sensor-data` | Ingest sensor reading |
| `GET` | `/api/sensors/history` | Sensor history |
| `POST` | `/api/equipment-status` | Equipment telemetry |
| `GET` | `/api/equipment` | Equipment status |
| `POST` | `/api/permits` | Create permit |
| `GET` | `/api/permits` | List permits |
| `PATCH` | `/api/permits/{id}` | Update permit |
| `POST` | `/api/shifts` | Record shift information |
| `GET` | `/api/alerts` | List alerts |
| `PATCH` | `/api/alerts/{id}/acknowledge` | Acknowledge alert |
| `PATCH` | `/api/alerts/{id}/false-positive` | Submit false-positive feedback |
| `GET` | `/api/incident-reports` | List incident reports |
| `POST` | `/api/incident-report/generate` | Trigger manual report generation |
| `WS` | `/ws` | Real-time updates |

### API documentation

```text
http://localhost:8000/docs
```

### Authentication

Use the configured authentication system and environment-specific credentials.

Do not use development default credentials in production. Change default passwords and JWT secrets before deployment.

---

## 📊 Performance and Benchmarking

### Three-model ONNX inference

| Operation | P50 | P95 |
|---|---:|---:|
| MTAD-GAT | 0.469 ms | 0.792 ms |
| PatchTST | 0.562 ms | 0.963 ms |
| Cross-Attention Fusion | 0.282 ms | 0.418 ms |
| **Combined inference** | — | **2.463 ms** |

<badge color="success">Below the 5 ms P95 target</badge>

### Anomaly detection evaluation

| Metric | Result |
|---|---:|
| ROC-AUC | 0.9987 |
| F1 | 0.9770 |
| Recall | 1.0000 |

### Benchmark methodology

The combined benchmark measures the sequential ONNX inference pipeline.

It does not include:

- MQTT network transmission.
- Redis network latency.
- PostgreSQL queries.
- Celery queue waiting time.
- SOP embedding generation.
- LLM generation.
- Browser rendering.
- WebSocket client-side rendering.

These must be measured separately when evaluating complete operational response time.

Run the benchmark:

```bash
python scripts/benchmark.py
```

The benchmark should report P50, P95 and P99 for individual models and the combined pipeline, together with the execution provider and environment metadata.

---

## 🐳 Deployment

### Prerequisites

- Docker Desktop or Docker Engine.
- Docker Compose v2.
- Python 3.11 for local development.
- Node.js and npm for frontend development.
- Sufficient RAM and disk space for PostgreSQL, Redis, ONNX models and optional Ollama models.

### 1. Clone the repository

```powershell
git clone https://github.com/abhisheikraja2007-droid/industrial-safety-nexus.git

cd industrial-safety-nexus/industrial-safety-nexus-main
```

### 2. Configure environment

```powershell
Copy-Item .env.example .env
```

Configure database credentials, Redis, MQTT, JWT secrets and optional AI provider settings.

### 3. Start the application stack

```powershell
docker-compose up -d --build
```

### 4. Start optional local Ollama service

```powershell
docker-compose --profile llm up -d ollama
```

Pull the required models:

```powershell
docker-compose exec ollama ollama pull nomic-embed-text

docker-compose exec ollama ollama pull qwen2.5:7b-instruct
```

If the Ollama service uses a different Compose service name, use the actual service name from `docker-compose.yml`.

### 5. Apply database migrations

```powershell
docker-compose exec backend alembic upgrade head
```

### 6. Ingest SOP documents

```powershell
docker-compose exec backend python scripts/ingest_sops.py --provider ollama
```

For offline deterministic ingestion:

```powershell
docker-compose exec backend python scripts/ingest_sops.py --provider fallback
```

### 7. Verify service health

```powershell
docker-compose ps

docker-compose logs -f backend
```

### Access points

| Service | Local URL |
|---|---|
| React Dashboard | `http://localhost:3000` |
| FastAPI Swagger | `http://localhost:8000/docs` |
| Health Check | `http://localhost:8000/health` |
| Prometheus | `http://localhost:9090` |
| Grafana | `http://localhost:3001` |
| Ollama API | `http://localhost:11434` |

Actual ports depend on the active Docker Compose configuration.

---

## ⚙️ Environment Configuration

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection |
| `REDIS_URL` | Redis connection |
| `MQTT_BROKER` | MQTT broker host |
| `MQTT_PORT` | MQTT broker port |
| `OPENAI_API_KEY` | Optional OpenAI structured generation |
| `OPENAI_MODEL` | OpenAI model selection |
| `OLLAMA_BASE_URL` | Local Ollama endpoint |
| `OLLAMA_CHAT_MODEL` | Structured incident generation model |
| `OLLAMA_EMBED_MODEL` | SOP embedding model |
| `SOP_EMBEDDING_PROVIDER` | Embedding provider selection |
| `SOP_RETRIEVAL_TOP_K` | Number of SOP sections retrieved |
| `JWT_SECRET` | Authentication signing secret |
| `LOG_LEVEL` | Application logging level |

Refer to `.env.example` for the authoritative configuration names and defaults.

---

## 🧪 Testing and Verification

### Backend tests

```bash
python -m pytest backend/tests/ -v -o addopts=""
```

### Phase-specific regression tests

```bash
python -m pytest \
  backend/tests/test_phase0_phase1.py \
  backend/tests/test_phase2_phase3.py \
  backend/tests/test_phase4_phase5.py \
  -v -o addopts=""
```

### SOP ingestion

```bash
python scripts/ingest_sops.py --provider fallback
```

### ONNX benchmark

```bash
python scripts/benchmark.py
```

### Frontend build

```bash
cd frontend
npm install
npm run build
```

### E2E testing

Run integration tests against a configured Docker stack, including MQTT ingestion, model inference, alert generation, Celery processing, report persistence and WebSocket delivery.

---

## 📁 Project Structure

```text
industrial-safety-nexus-main/
│
├── .github/
│   └── workflows/
│       └── ci.yml
│
├── ai_models/
│   ├── architectures/
│   │   ├── mtad_gat.py
│   │   ├── patchtst.py
│   │   └── cross_attn_risk.py
│   │
│   ├── anomaly_detector.py
│   ├── forecaster.py
│   ├── risk_scorer.py
│   ├── llm_engine.py
│   ├── train_mtad_gat.py
│   ├── train_patchtst.py
│   ├── train_risk_fusion.py
│   │
│   └── saved/
│       ├── model_manifest.json
│       ├── patchtst_ttf.onnx
│       ├── risk_fusion.onnx
│       └── ...
│
├── backend/
│   ├── api/
│   ├── models/
│   ├── services/
│   │   ├── feature_buffer.py
│   │   └── correlation_engine.py
│   ├── websocket/
│   ├── celery_tasks.py
│   ├── main.py
│   └── tests/
│
├── data/
│   ├── raw/
│   ├── processed/
│   ├── synthetic/
│   ├── sops/
│   └── schemas.py
│
├── database/
│   ├── init.sql
│   └── alembic/
│
├── frontend/
│   └── src/
│       ├── components/
│       │   └── RiskGauge.jsx
│       ├── hooks/
│       └── pages/
│           ├── Alerts.jsx
│           └── IncidentReports.jsx
│
├── infrastructure/
│   ├── prometheus/
│   ├── grafana/
│   ├── load_test/
│   └── helm/
│
├── rule_engine/
│   ├── rules.py
│   └── state_aggregator.py
│
├── simulator/
│   ├── data_simulator.py
│   └── scenario_runner.py
│
├── scripts/
│   ├── ingest_sops.py
│   └── benchmark.py
│
├── docs/
├── docker-compose.yml
├── Dockerfile.backend
├── Dockerfile.simulator
└── README.md
```

*This is a representative architecture tree; consult the repository for the exact current filenames and directories.*

---

## 📈 Observability

Prometheus and Grafana provide infrastructure and application monitoring.

Suggested metrics include:

| Metric | Type | Description |
|---|---|---|
| `http_requests_total` | Counter | HTTP request volume |
| `http_request_duration_seconds` | Histogram | API latency |
| `current_risk_score` | Gauge | Current risk score |
| `ws_active_clients` | Gauge | Connected WebSocket clients |
| `alerts_total` | Counter | Alerts by severity |
| `anomaly_inference_duration_seconds` | Histogram | MTAD-GAT latency |
| `forecast_inference_duration_seconds` | Histogram | PatchTST latency |
| `risk_fusion_duration_seconds` | Histogram | Cross-Attention latency |
| `incident_generation_duration_seconds` | Histogram | Asynchronous report generation |
| `sop_retrieval_duration_seconds` | Histogram | SOP retrieval latency |
| `celery_task_failures_total` | Counter | Failed asynchronous tasks |

### Recommended Grafana dashboards

- **System Overview:** Service health, risk score and active alerts.
- **API Performance:** Latency, throughput and error rates.
- **ML Inference:** Model latency, anomaly scores and forecast behavior.
- **Compound Risk:** Risk levels, model interactions and zone activity.
- **Incident Intelligence:** SOP retrieval, generation providers and task latency.
- **HITL Feedback:** Operator feedback and reviewed labels.

---

## 🛡️ Safety, Security and Operational Limitations

Industrial Safety Nexus is a decision-support and hazard-monitoring system. It is not a replacement for certified safety instrumentation, facility emergency procedures or authorized human operators.

- Deterministic emergency rules must not be suppressed by ML predictions.
- Site-specific alarm thresholds must be reviewed and configured by qualified safety personnel.
- SOP documents must be reviewed and approved before operational use.
- Model attention weights represent learned attribution, not proof of physical causation.
- Forecast intervals represent predictive uncertainty and should not be treated as guaranteed outcomes.
- Acknowledged alerts are not automatically confirmed hazards.
- False-positive feedback requires review before use as a training label.
- LLM-generated actions must remain grounded in retrieved and approved procedures.
- Air-gapped and offline fallback modes must preserve alerting functionality.
- Authentication secrets and development credentials must be replaced before production deployment.

---

## 🤝 Contributing

1. Fork the repository.
2. Create a feature branch:

```bash
git checkout -b feat/amazing-feature
```

3. Implement the feature with tests.
4. Run relevant backend tests and frontend builds.
5. Commit using Conventional Commits:

```bash
git commit -m "feat: add compound hazard feature"
```

6. Push and open a pull request.

### Code style

- Python: Ruff.
- JavaScript: ESLint and Prettier.
- Tests: Pytest.
- Commits: Conventional Commits.

---

## 📄 License

MIT License — see [LICENSE](LICENSE) for details.

---

## 🙏 Acknowledgments

- **PyTorch** — Deep learning model development and training.
- **ONNX Runtime** — Optimized model inference.
- **MTAD-GAT** — Multivariate time-series anomaly detection architecture.
- **PatchTST** — Long-term time-series forecasting architecture.
- **PostgreSQL + pgvector** — Relational and vector-based SOP retrieval.
- **Ollama** — Local structured language-model inference.
- **FastAPI** — Asynchronous backend services.
- **Celery** — Distributed asynchronous task processing.
- **React + Vite** — Interactive monitoring dashboard.
- **Redis + Mosquitto** — Real-time data infrastructure.
- **Prometheus + Grafana** — Observability and monitoring.

---

## 📞 Support

- **Issues:** [GitHub Issues](https://github.com/abhisheikraja2007-droid/industrial-safety-nexus/issues)
- **Discussions:** [GitHub Discussions](https://github.com/abhisheikraja2007-droid/industrial-safety-nexus/discussions)
- **Email:** abhisheikraja2007@gmail.com

---

**Industrial Safety Nexus — From isolated sensor anomalies to predictive, compound-hazard intelligence.** 🏭🛡️

## Live Deployments

- **Frontend (Vercel):** https://industry-saftey-nexsus.vercel.app
- **Backend (Render):** https://industrial-safety-nexus-backend.onrender.com
- **Environment Variables (Vercel):**
  - `VITE_API_URL=https://industrial-safety-nexus-backend.onrender.com`
  - `VITE_WS_URL=wss://industrial-safety-nexus-backend.onrender.com/ws`
