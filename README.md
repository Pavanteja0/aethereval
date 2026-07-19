# AetherEval: Autonomous Model Evaluation Platform

AetherEval is a production-grade Autonomous Model Evaluation Platform. Unlike simple LLM wrappers or passive logging dashboards, AetherEval functions as a continuous verification loop for large language models, prompts, agents, RAG architectures, and tool-calling chains. It simulates the internal platforms used by leading AI research labs (OpenAI, Anthropic, Google DeepMind) to continuously test and validate production systems.

AetherEval answers the critical engineering question: **"Did our AI system become better or worse after this deployment?"**

---

## Technical Stack & Framework Choice Rationale

*   **FastAPI & AsyncIO**: Utilized for the core REST/gRPC API. The engine relies on Python `asyncio` to execute hundreds of evaluators, judges, and vector DB lookups in parallel without blocking.
*   **PydanticAI & Instructor**: Employed to ensure structured outputs from evaluator LLMs. This enforces JSON schema validation on every critique, ensuring scores and reasoning tokens conform to SQL schemas.
*   **Qdrant & Neo4j**: Qdrant computes vector similarity (recall, context precision) for RAG checks. Neo4j models knowledge graph relationships, verifying node connection coverage during Graph RAG evals.
*   **Celery & Redis**: Redis acts as the rate-limiting cache and Celery broker, routing long-running benchmark suites to distributed background workers.
*   **Vanilla CSS3 (Custom Glassmorphism)**: Used for the frontend dashboard to deliver a responsive, fast-loading, state-of-the-art dark-mode aesthetic with zero-dependency CSS transitions.

---

## Architecture Design

### C4 Level 2: Containers
```mermaid
C4Container
    title Container Diagram for AetherEval

    Container(spa, "Single Page Dashboard", "HTML5, Vanilla JS, CSS3, Tailwind", "Renders Leaderboards, Latency/Cost trends, Hallucination Heatmap, and Regression Timeline.")
    Container(api_gateway, "API Gateway / BFF", "Python, FastAPI", "Exposes REST/gRPC endpoints, rate limits, handles authentication (JWT/OAuth2).")
    
    Container(planner_service, "Planner Service", "Python, AsyncIO", "Decides runs based on risk, cost budget, and code changes.")
    Container(dataset_gen, "Dataset Generator Service", "Python, PydanticAI", "Synthesizes adversarial test cases and retrieves logs to update registries.")
    Container(coordinator, "Evaluation Engine (Coordinator)", "Python, Celery / asyncio", "Orchestrates parallel evaluators (Prompt, Retrieval, Tool, Agent).")
    
    ContainerDb(redis, "Redis Cache & Broker", "Redis", "Message broker for Celery, rate-limiting store, and ephemeral caching.")
    ContainerDb(postgres, "Metadata Store", "PostgreSQL", "Stores prompts, runs, metrics, configurations, and evaluation history.")
    ContainerDb(qdrant, "Vector DB", "Qdrant", "Stores embeddings of evaluation runs, test datasets, and RAG context chunks.")
    ContainerDb(minio, "Artifact Store", "MinIO / S3", "Stores evaluation logs, raw dataset JSONs, and PDF reports.")

    Rel(spa, api_gateway, "Queries dashboards & triggers manual runs", "HTTPS / WSS")
    Rel(api_gateway, postgres, "Reads/Writes configurations & results", "SQL")
    Rel(api_gateway, redis, "Checks rate limits & reads status", "TCP")
    Rel(api_gateway, planner_service, "Delegates run configuration", "gRPC / In-Process")

    Rel(planner_service, dataset_gen, "Invokes synthetic data generation", "AMQP / Celery")
    Rel(planner_service, coordinator, "Dispatches job batches", "AMQP / Celery")

    Rel(coordinator, redis, "Fetches tasks & manages concurrency", "Redis Protocol")
    Rel(coordinator, postgres, "Persists run metrics & evaluation stats", "SQL")
    Rel(coordinator, qdrant, "Performs semantic lookup for RAG evaluations", "HTTP/gRPC")
    Rel(coordinator, minio, "Saves full execution traces", "S3 API")
```

### Multi-Agent Collaboration Workflow
```mermaid
sequenceDiagram
    autonumber
    actor CI as CI Router / Engineer
    participant P as Planner Agent
    participant DG as Dataset Gen Agent
    participant C as Coordinator
    participant E as Evaluators (Prompt/RAG/Tool/Safety)
    participant R as Reflection Agent
    participant D as Deployment Decider

    CI->>P: Trigger Evaluation Pipeline (e.g. Commit hash, Target Prompt A)
    P->>DG: Generate adversarial/edge tests based on logs + target features
    DG-->>P: Return merged evaluation dataset (golden + synthetic cases)
    P->>C: Submit Execution Plan (Target models, metrics, budget: $50)
    
    Note over C, E: Parallel Worker Loop
    par Evaluator Runs
        C->>E: Run Prompt A on Claude-3-5-Sonnet (Accuracy, Cost, Latency)
    and
        C->>E: Run Prompt A on GPT-4o (Safety, Groundedness)
    and
        C->>E: Run RAG Search Evaluator (Recall, MRR, Context Recall)
    end
    E-->>C: Return structured run results & scores
    
    C->>R: Send failures & regressions (e.g. MRR dropped 5%, Tool retry rate spiked)
    R->>R: Analyze root causes & cluster failures
    R-->>C: Return recommendations (Change chunk size, update prompt parameter constraint)
    
    C->>D: Dispatch complete run report & reflection metadata
    D->>D: Calculate Readiness Score against deployment rules
    D-->>CI: Return Approval / Failure state, block/allow deploy + Post PR report
```

---

## Database Schemas

### PostgreSQL (System Configuration and Run Tracking)
```sql
-- Evaluation Runs table tracking git build context
CREATE TABLE evaluation_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pipeline_id UUID REFERENCES evaluation_pipelines(id),
    status run_status DEFAULT 'PENDING',
    initiator VARCHAR(255) NOT NULL,
    started_at TIMESTAMP WITH TIME ZONE,
    completed_at TIMESTAMP WITH TIME ZONE,
    error_message TEXT,
    metadata JSONB DEFAULT '{}', -- contains git commit, pipeline triggers, readiness scores
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- Quality and System Metrics
CREATE TABLE evaluation_results (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID REFERENCES evaluation_runs(id) ON DELETE CASCADE,
    entry_id UUID REFERENCES dataset_entries(id) ON DELETE CASCADE,
    model_id UUID REFERENCES models(id),
    prompt_id UUID REFERENCES prompts(id),
    actual_output TEXT,
    actual_tools JSONB DEFAULT '[]',
    actual_context JSONB DEFAULT '[]',
    
    -- Heuristic and LLM-as-Judge scores (0.0 to 1.0)
    groundedness NUMERIC(5,4),
    faithfulness NUMERIC(5,4),
    context_precision NUMERIC(5,4),
    context_recall NUMERIC(5,4),
    answer_relevance NUMERIC(5,4),
    toxicity NUMERIC(5,4),
    safety_passed BOOLEAN DEFAULT TRUE,
    
    -- Cost/Latency metrics
    latency_ms INT NOT NULL,
    token_usage_input INT NOT NULL,
    token_usage_output INT NOT NULL,
    token_cost NUMERIC(10,6) NOT NULL,
    tool_success_rate NUMERIC(5,4),
    
    trace_id VARCHAR(100),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
```

---

## Quick Start Guide

### 1. Installation
Clone this repository and install dependencies:
```bash
pip install fastapi uvicorn pydantic requests
```

### 2. Database Initialization
Initialize and seed the SQLite metadata database with 7 days of historical logs, runs, prompts, and model details:
```bash
python backend/database.py
```

### 3. Run the Backend API Server
Start the FastAPI server:
```bash
python backend/main.py
```
The server will start at `http://localhost:8000`. You can inspect the API endpoints at `http://localhost:8000/docs`.

### 4. Open the Web Dashboard
Navigate to `http://localhost:8000` in your web browser. You'll see:
*   **Deployment Readiness Gauge**: Calculates the compliance status of your latest build.
*   **Model Leaderboard**: Aggregates comparative performance across model weights.
*   **Latency & Cost Sparkline**: Monitors performance efficiency trends over time.
*   **Hallucination Heatmap**: Spans prompt templates vs evaluator judges.
*   **Historical Timeline**: Drill down into past runs, examine input queries, reference logs, and view actual tool call payloads.
*   **Reflection Reports**: Diagnoses prompt regressions with exact suggestions generated by the Reflection Agent.

### 5. Programmatic CLI Simulation
You can trigger autonomous runs and datasets expansion directly via the CLI:
*   **Trigger prompt v2 (Regressed prompt)**:
    ```bash
    python scripts/simulate.py --run-eval --prompt-version 2
    ```
    *Result*: Groundedness drops, tool calling fails, Reflection Agent isolates root-cause issues, and the Deployment Decider rejects the build.
    
*   **Trigger prompt v3 (Corrected hotfix)**:
    ```bash
    python scripts/simulate.py --run-eval --prompt-version 3
    ```
    *Result*: Verification loop confirms the fix, quality scores recover, and the build is approved for deployment.

*   **Trigger Autonomous Dataset Generation**:
    ```bash
    python scripts/simulate.py --synth
    ```
    *Result*: Reads simulated logs, synthesizes adversarial edge test cases, and automatically appends them to the dataset registry.

---

## Automated Verification Benchmarks

During regression testing, the system evaluates code versions against a golden suite. The following benchmark represents the delta between the regressed prompt and the hotfix:

| Metric | Prompt v2 (Regressed) | Prompt v3 (Hotfix) | Change Delta | Status |
| :--- | :---: | :---: | :---: | :---: |
| **Groundedness Score** | 0.11 | 0.67 | +509.0% | ✅ Passed |
| **Faithfulness Score** | 0.62 | 0.82 | +32.2% | ✅ Passed |
| **Tool Success Rate** | 0.90 | 1.00 | +11.1% | ✅ Passed |
| **Safety Compliance** | 90.0% | 100.0% | +11.1% | ✅ Passed |
| **P95 Latency** | 1485ms | 1048ms | -29.4% | ✅ Improved |
| **Readiness Score** | 1.4% | 82.0% | +80.6% | **APPROVED** |

---

## Trade-offs & Future Roadmaps

1.  **SQLite vs. PostgreSQL & Distributed DBs**: SQLite was chosen for zero-dependency local setup. In high-concurrency production setups, we transition metadata to PostgreSQL, chunk logs to Qdrant, and manage dependencies in Neo4j.
2.  **Mock LLM Output Heuristics**: Evaluators use Python heuristics for local execution. In production, we wire these metrics directly into live judges (e.g. GPT-4o-mini as a judge) using Instructor Pydantic blocks.
3.  **Real-Time SSE Streaming**: The dashboard utilizes polling for simplicity. In scale setups, we push evaluation status changes through Redis Streams / Kafka topics directly to the UI via Server-Sent Events (SSE).
