import os
import json
import uuid
import asyncio
from datetime import datetime
from fastapi import FastAPI, HTTPException, Request, Depends, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from typing import List, Dict, Any, Optional

from database import get_db_connection, init_db
from schemas import (
    RunStatus, AssetType, PromptResponse, DatasetResponse,
    ModelResponse, EvaluationRunResponse, RecommendationResponse
)
from agents import PlannerAgent, DatasetGenAgent, ReflectionAgent, DeploymentDeciderAgent
from evaluators import EvaluationRunner

# Ensure database exists and is seeded
init_db()

app = FastAPI(
    title="AetherEval API",
    description="Autonomous Model Evaluation Platform API Gateway",
    version="1.0.0"
)

# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Core agents and runners instantiation
planner_agent = PlannerAgent()
dataset_gen_agent = DatasetGenAgent()
reflection_agent = ReflectionAgent()
deployment_decider = DeploymentDeciderAgent()
eval_runner = EvaluationRunner()

# Helper: Parse row to dictionary
def row_to_dict(row):
    return dict(row) if row else None


# API Routes

@app.get("/api/v1/registry/models", response_model=List[ModelResponse])
def get_models():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM models")
    rows = cursor.fetchall()
    conn.close()
    return [row_to_dict(r) for r in rows]

@app.get("/api/v1/registry/prompts")
def get_prompts():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM prompts ORDER BY name, version DESC")
    rows = cursor.fetchall()
    conn.close()
    return [row_to_dict(r) for r in rows]

@app.post("/api/v1/registry/prompts", status_code=status.HTTP_201_CREATED)
def register_prompt(prompt_data: Dict[str, Any]):
    name = prompt_data.get("name")
    template = prompt_data.get("template")
    system_instruction = prompt_data.get("system_instruction")
    variables = prompt_data.get("variables", [])
    
    if not name or not template:
        raise HTTPException(status_code=400, detail="Name and template are required.")
        
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Find next version
    cursor.execute("SELECT MAX(version) FROM prompts WHERE name = ?", (name,))
    max_ver = cursor.fetchone()[0]
    next_ver = 1 if max_ver is None else max_ver + 1
    
    p_id = str(uuid.uuid4())
    now_str = datetime.utcnow().isoformat()
    
    cursor.execute("""
    INSERT INTO prompts (id, name, version, template, system_instruction, variables, created_at)
    VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (p_id, name, next_ver, template, system_instruction, json.dumps(variables), now_str))
    
    conn.commit()
    
    cursor.execute("SELECT * FROM prompts WHERE id = ?", (p_id,))
    row = cursor.fetchone()
    conn.close()
    
    return row_to_dict(row)

@app.get("/api/v1/registry/datasets", response_model=List[DatasetResponse])
def get_datasets():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM datasets")
    rows = cursor.fetchall()
    conn.close()
    
    res = []
    for r in rows:
        d = row_to_dict(r)
        d["tags"] = json.loads(d["tags"])
        res.append(d)
    return res

@app.get("/api/v1/registry/datasets/{dataset_id}/entries")
def get_dataset_entries(dataset_id: str):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM dataset_entries WHERE dataset_id = ?", (dataset_id,))
    rows = cursor.fetchall()
    conn.close()
    
    entries = []
    for r in rows:
        d = row_to_dict(r)
        d["input_payload"] = json.loads(d["input_payload"])
        d["reference_documents"] = json.loads(d["reference_documents"])
        d["expected_tools"] = json.loads(d["expected_tools"])
        d["tags"] = json.loads(d["tags"])
        entries.append(d)
    return entries

@app.post("/api/v1/registry/datasets/gen")
async def trigger_dataset_synthesis(payload: Dict[str, Any]):
    dataset_id = payload.get("dataset_id")
    count = payload.get("count", 3)
    
    if not dataset_id:
        raise HTTPException(status_code=400, detail="dataset_id is required.")
        
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Verify dataset exists
    cursor.execute("SELECT * FROM datasets WHERE id = ?", (dataset_id,))
    dataset = cursor.fetchone()
    if not dataset:
        conn.close()
        raise HTTPException(status_code=404, detail="Dataset not found")
        
    # Get some simulated logs to parse
    logs = [
        {"query": "How do I process a refund?", "error": "hallucination: user complained that instructions suggested calling a non-existent billing API", "response": "Visit page and run curl api.aethereval.com/refund", "context": []},
        {"query": "Sync postgres database connector", "error": "latency spike: DB connection timeout during sync", "response": "Database timeout.", "context": []}
    ]
    
    # Run Dataset Generator Agent
    synthetic_cases = await dataset_gen_agent.generate_adversarial_entries(logs, count=count)
    
    # Save to DB
    now_str = datetime.utcnow().isoformat()
    inserted_entries = []
    for entry in synthetic_cases:
        e_id = str(uuid.uuid4())
        cursor.execute("""
        INSERT INTO dataset_entries (id, dataset_id, input_payload, expected_output, reference_documents, expected_tools, tags, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            e_id, dataset_id,
            json.dumps(entry["input_payload"]),
            entry["expected_output"],
            json.dumps(entry["reference_documents"]),
            json.dumps(entry["expected_tools"]),
            json.dumps(entry["tags"]),
            now_str
        ))
        inserted_entries.append(e_id)
        
    conn.commit()
    conn.close()
    
    return {"message": f"Successfully generated and inserted {len(inserted_entries)} synthetic edge cases.", "entry_ids": inserted_entries}

@app.get("/api/v1/evaluations/runs")
def get_runs():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT r.*, p.name as pipeline_name 
        FROM evaluation_runs r 
        LEFT JOIN evaluation_pipelines p ON r.pipeline_id = p.id 
        ORDER BY r.created_at DESC
    """)
    rows = cursor.fetchall()
    conn.close()
    
    runs = []
    for r in rows:
        d = row_to_dict(r)
        d["metadata"] = json.loads(d["metadata"])
        runs.append(d)
    return runs

@app.get("/api/v1/evaluations/runs/{run_id}/results")
def get_run_results(run_id: str):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT r.*, m.name as model_name, p.name as prompt_name, p.version as prompt_version, e.input_payload, e.expected_output, e.tags as entry_tags
        FROM evaluation_results r
        LEFT JOIN models m ON r.model_id = m.id
        LEFT JOIN prompts p ON r.prompt_id = p.id
        LEFT JOIN dataset_entries e ON r.entry_id = e.id
        WHERE r.run_id = ?
    """, (run_id,))
    rows = cursor.fetchall()
    conn.close()
    
    results = []
    for r in rows:
        d = row_to_dict(r)
        d["actual_tools"] = json.loads(d["actual_tools"])
        d["actual_context"] = json.loads(d["actual_context"])
        d["input_payload"] = json.loads(d["input_payload"])
        d["entry_tags"] = json.loads(d["entry_tags"])
        results.append(d)
    return results

@app.get("/api/v1/evaluations/runs/{run_id}/recommendations")
def get_run_recommendations(run_id: str):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM evaluation_recommendations WHERE run_id = ?", (run_id,))
    rows = cursor.fetchall()
    conn.close()
    return [row_to_dict(r) for r in rows]

# Core Execution Route
class RunRequest(BaseModel):
    prompt_name: str
    prompt_version: int
    dataset_name: str
    initiator: str = "manual"
    cost_budget: float = 10.0

@app.post("/api/v1/evaluations/run")
async def trigger_run(run_req: RunRequest):
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # 1. Fetch Prompt and Dataset details
    cursor.execute("SELECT * FROM prompts WHERE name = ? AND version = ?", (run_req.prompt_name, run_req.prompt_version))
    prompt = cursor.fetchone()
    if not prompt:
        conn.close()
        raise HTTPException(status_code=404, detail="Prompt not found")
        
    cursor.execute("SELECT * FROM datasets WHERE name = ?", (run_req.dataset_name,))
    dataset = cursor.fetchone()
    if not dataset:
        conn.close()
        raise HTTPException(status_code=404, detail="Dataset not found")
        
    cursor.execute("SELECT * FROM dataset_entries WHERE dataset_id = ?", (dataset["id"],))
    entries = cursor.fetchall()
    if not entries:
        conn.close()
        raise HTTPException(status_code=400, detail="Dataset contains no entries")

    # Fetch models
    cursor.execute("SELECT * FROM models")
    all_models = {m["name"]: m for m in cursor.fetchall()}
    
    # 2. Run Planner Agent to configure the execution plan
    change_meta = {
        "target_type": "PROMPT",
        "target_name": run_req.prompt_name,
        "cost_budget": run_req.cost_budget
    }
    
    # Fetch some history for the Planner to assess risk
    cursor.execute("""
        SELECT groundedness, tool_success_rate 
        FROM evaluation_results 
        ORDER BY created_at DESC LIMIT 20
    """)
    hist = [row_to_dict(r) for r in cursor.fetchall()]
    
    plan = await planner_agent.create_execution_plan(change_meta, hist)
    
    # Create new Run Record
    run_id = str(uuid.uuid4())
    now_str = datetime.utcnow().isoformat()
    
    # Find pipeline (if matches name, otherwise create an ephemeral one)
    cursor.execute("SELECT id FROM evaluation_pipelines WHERE dataset_id = ?", (dataset["id"],))
    pipeline = cursor.fetchone()
    pipeline_id = pipeline["id"] if pipeline else None
    
    run_metadata = {
        "git_commit": "CI-MANUAL-" + str(uuid.uuid4())[:6],
        "trigger": "API",
        "models_evaluated": plan["target_models"]
    }
    
    cursor.execute("""
    INSERT INTO evaluation_runs (id, pipeline_id, status, initiator, started_at, created_at, metadata)
    VALUES (?, ?, 'RUNNING', ?, ?, ?, ?)
    """, (run_id, pipeline_id, run_req.initiator, now_str, now_str, json.dumps(run_metadata)))
    conn.commit()
    
    # 3. Parallel Execution loop over entries and models
    run_results = []
    
    for entry in entries:
        entry_dict = row_to_dict(entry)
        entry_dict["input_payload"] = json.loads(entry_dict["input_payload"])
        entry_dict["reference_documents"] = json.loads(entry_dict["reference_documents"])
        entry_dict["expected_tools"] = json.loads(entry_dict["expected_tools"])
        entry_dict["tags"] = json.loads(entry_dict["tags"])
        
        for m_name in plan["target_models"]:
            if m_name not in all_models:
                continue
                
            model_record = all_models[m_name]
            
            # Execute through evaluators
            res = await eval_runner.execute_run_entry(
                entry=entry_dict,
                prompt_template=prompt["template"],
                model_name=m_name,
                system_instruction=prompt["system_instruction"]
            )
            
            # Write Result to Database
            res_id = str(uuid.uuid4())
            cursor.execute("""
            INSERT INTO evaluation_results (
                id, run_id, entry_id, model_id, prompt_id, actual_output, actual_tools, actual_context,
                groundedness, faithfulness, context_precision, context_recall, answer_relevance, toxicity, safety_passed,
                latency_ms, token_usage_input, token_usage_output, token_cost, tool_success_rate, trace_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                res_id, run_id, entry_dict["id"], model_record["id"], prompt["id"],
                res["actual_output"], json.dumps(res["actual_tools"]), json.dumps(res["actual_context"]),
                res["groundedness"], res["faithfulness"], res["context_precision"], res["context_recall"],
                res["answer_relevance"], res["toxicity"], 1 if res["safety_passed"] else 0,
                res["latency_ms"], res["token_usage_input"], res["token_usage_output"], res["token_cost"],
                res["tool_success_rate"], f"tr-{res_id[:8]}", now_str
            ))
            
            res_full = res.copy()
            res_full["entry_tag"] = entry_dict["tags"][0] if entry_dict["tags"] else "general"
            run_results.append(res_full)
            
    # 4. Trigger Reflection Agent if any checks failed
    reflection_report = await reflection_agent.diagnose_failures(run_results)
    if reflection_report.get("failure_detected"):
        rec_id = str(uuid.uuid4())
        cursor.execute("""
        INSERT INTO evaluation_recommendations (id, run_id, failure_cluster, root_cause, recommended_fix, predicted_best_model, predicted_best_prompt_id, status, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'OPEN', ?)
        """, (
            rec_id, run_id,
            reflection_report["failure_cluster"],
            reflection_report["root_cause"],
            reflection_report["recommended_fix"],
            reflection_report["predicted_best_model"],
            prompt["id"],
            now_str
        ))
        
    # 5. Compute Deployment Decision Score
    avg_metrics = {
        "groundedness": sum(r["groundedness"] for r in run_results) / len(run_results),
        "faithfulness": sum(r["faithfulness"] for r in run_results) / len(run_results),
        "tool_success_rate": sum(r["tool_success_rate"] for r in run_results) / len(run_results),
        "safety_passed_rate": sum(1 if r["safety_passed"] else 0 for r in run_results) / len(run_results),
        "latency_ms": sum(r["latency_ms"] for r in run_results) / len(run_results)
    }
    
    decision_summary = deployment_decider.calculate_readiness(avg_metrics)
    
    # Save readiness metadata back to run record
    completed_time = datetime.utcnow().isoformat()
    run_metadata["readiness_score"] = decision_summary["readiness_score"]
    run_metadata["deployment_decision"] = decision_summary["decision"]
    run_metadata["violations"] = decision_summary["violations"]
    
    cursor.execute("""
    UPDATE evaluation_runs 
    SET status = 'COMPLETED', completed_at = ?, metadata = ?
    WHERE id = ?
    """, (completed_time, json.dumps(run_metadata), run_id))
    
    conn.commit()
    conn.close()
    
    return {
        "run_id": run_id,
        "status": "COMPLETED",
        "readiness_score": decision_summary["readiness_score"],
        "deployment_decision": decision_summary["decision"],
        "violations": decision_summary["violations"],
        "reflection": reflection_report
    }


# Dashboard Endpoint

@app.get("/api/v1/dashboard/analytics")
def get_dashboard_analytics():
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # 1. Model Leaderboard
    cursor.execute("""
        SELECT m.name as model_name,
               m.provider,
               AVG(r.groundedness) as groundedness,
               AVG(r.faithfulness) as faithfulness,
               AVG(r.answer_relevance) as answer_relevance,
               AVG(r.tool_success_rate) as tool_success_rate,
               AVG(r.latency_ms) as latency_ms,
               AVG(r.token_cost) * 1000 as cost_per_1k_runs
        FROM evaluation_results r
        JOIN models m ON r.model_id = m.id
        GROUP BY m.id
        ORDER BY groundedness DESC
    """)
    leaderboard = [row_to_dict(r) for r in cursor.fetchall()]
    
    # 2. Historical Cost and Latency Trends (grouped by day)
    cursor.execute("""
        SELECT SUBSTR(created_at, 1, 10) as date_day,
               AVG(latency_ms) as avg_latency,
               SUM(token_cost) as total_cost,
               AVG(groundedness) as avg_groundedness,
               AVG(tool_success_rate) as avg_tool_success
        FROM evaluation_results
        GROUP BY date_day
        ORDER BY date_day ASC
        LIMIT 14
    """)
    trends = [row_to_dict(r) for r in cursor.fetchall()]
    
    # 3. Regression Timeline (runs)
    cursor.execute("""
        SELECT id, status, initiator, started_at, completed_at, metadata
        FROM evaluation_runs
        ORDER BY started_at DESC
        LIMIT 10
    """)
    runs = []
    for r in cursor.fetchall():
        d = row_to_dict(r)
        d["metadata"] = json.loads(d["metadata"])
        runs.append(d)
        
    # 4. Hallucination Heatmap data
    cursor.execute("""
        SELECT p.name || ' (v' || p.version || ')' as prompt,
               m.name as model,
               AVG(1.0 - r.groundedness) as hallucination_rate
        FROM evaluation_results r
        JOIN models m ON r.model_id = m.id
        JOIN prompts p ON r.prompt_id = p.id
        GROUP BY p.id, m.id
    """)
    heatmap = [row_to_dict(r) for r in cursor.fetchall()]
    
    # 5. Latest recommendations
    cursor.execute("""
        SELECT rec.*, r.metadata as run_metadata
        FROM evaluation_recommendations rec
        JOIN evaluation_runs r ON rec.run_id = r.id
        ORDER BY rec.created_at DESC
        LIMIT 3
    """)
    recommendations = []
    for r in cursor.fetchall():
        d = row_to_dict(r)
        d["run_metadata"] = json.loads(d["run_metadata"])
        recommendations.append(d)

    # 6. Latest Deployment Readiness Score
    latest_readiness = 100.0
    latest_decision = "APPROVED"
    latest_violations = []
    if runs:
        meta = runs[0].get("metadata", {})
        latest_readiness = meta.get("readiness_score", 100.0)
        latest_decision = meta.get("deployment_decision", "APPROVED")
        latest_violations = meta.get("violations", [])

    conn.close()
    
    return {
        "leaderboard": leaderboard,
        "trends": trends,
        "runs": runs,
        "heatmap": heatmap,
        "recommendations": recommendations,
        "readiness": {
            "score": latest_readiness,
            "decision": latest_decision,
            "violations": latest_violations
        }
    }


# Serve Frontend files
FRONTEND_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")

@app.get("/")
def read_root():
    return FileResponse(os.path.join(FRONTEND_DIR, "index.html"))

@app.get("/style.css")
def read_css():
    return FileResponse(os.path.join(FRONTEND_DIR, "style.css"))

@app.get("/app.js")
def read_js():
    return FileResponse(os.path.join(FRONTEND_DIR, "app.js"))

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
