import os
import sys
import json
import uuid
import asyncio
import argparse
from datetime import datetime

# Configure stdout to support UTF-8 encoding on Windows console
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# Add parent path to import backend modules
sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend"))

from database import init_db, get_db_connection
from agents import PlannerAgent, DatasetGenAgent, ReflectionAgent, DeploymentDeciderAgent
from evaluators import EvaluationRunner

async def run_evaluation_suite(prompt_name: str, prompt_version: int, dataset_name: str, cost_budget: float = 10.0):
    print("=" * 70)
    print(f"STARTING AUTONOMOUS EVALUATION PIPELINE: {prompt_name} (v{prompt_version})")
    print(f"Dataset: {dataset_name} | Budget Limit: ${cost_budget}")
    print("=" * 70)

    # 1. Fetch details from database
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM prompts WHERE name = ? AND version = ?", (prompt_name, prompt_version))
    prompt = cursor.fetchone()
    if not prompt:
        print(f"❌ Error: Prompt '{prompt_name}' v{prompt_version} not found in registry.")
        conn.close()
        return

    cursor.execute("SELECT * FROM datasets WHERE name = ?", (dataset_name,))
    dataset = cursor.fetchone()
    if not dataset:
        print(f"❌ Error: Dataset '{dataset_name}' not found.")
        conn.close()
        return

    cursor.execute("SELECT * FROM dataset_entries WHERE dataset_id = ?", (dataset["id"],))
    entries = cursor.fetchall()
    if not entries:
        print("❌ Error: Target dataset is empty.")
        conn.close()
        return
        
    cursor.execute("SELECT * FROM models")
    all_models = {m["name"]: m for m in cursor.fetchall()}
    conn.close()

    print(f"-> Loaded target prompt: {prompt['name']} (v{prompt['version']})")
    print(f"-> Loaded dataset: {dataset['name']} ({len(entries)} gold cases)")
    
    # 2. Planner Agent decisions
    print("\n[Planner Agent] Planning execution path...")
    planner = PlannerAgent()
    
    # Fetch some history to analyze risk
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT groundedness, tool_success_rate FROM evaluation_results ORDER BY created_at DESC LIMIT 10")
    hist = [dict(r) for r in cursor.fetchall()]
    conn.close()

    change_meta = {"target_type": "PROMPT", "target_name": prompt_name, "cost_budget": cost_budget}
    plan = await planner.create_execution_plan(change_meta, hist)
    
    print(f"  * Priority determined: {plan['priority']}")
    print(f"  * Risk assessment: {plan['risk_level']}")
    for reason in plan["risk_reasons"]:
        print(f"    - Risk factor: {reason}")
    print(f"  * Selected models for benchmark: {plan['target_models']}")
    print(f"  * Concurrency throttle set to: {plan['concurrency_limit']}")
    
    # 3. Create run record
    conn = get_db_connection()
    cursor = conn.cursor()
    
    run_id = f"sim-{datetime.now().strftime('%M%S')}-{os.getpid()}"
    now_str = datetime.now().isoformat()
    
    # Check pipeline
    cursor.execute("SELECT id FROM evaluation_pipelines WHERE dataset_id = ?", (dataset["id"],))
    pipeline = cursor.fetchone()
    pipeline_id = pipeline["id"] if pipeline else None
    
    run_meta = {
        "git_commit": f"sim-commit-{run_id[-4:]}",
        "trigger": "SIMULATOR_CLI",
        "models_evaluated": plan["target_models"]
    }
    
    cursor.execute("""
    INSERT INTO evaluation_runs (id, pipeline_id, status, initiator, started_at, created_at, metadata)
    VALUES (?, ?, 'RUNNING', 'simulator_cli', ?, ?, ?)
    """, (run_id, pipeline_id, now_str, now_str, json.dumps(run_meta)))
    conn.commit()
    conn.close()
    
    # 4. Evaluation Loop
    print("\n[Evaluation Coordinator] Running parallel evaluations...")
    runner = EvaluationRunner()
    run_results = []
    
    for idx, entry in enumerate(entries):
        entry_dict = dict(entry)
        entry_dict["input_payload"] = json.loads(entry_dict["input_payload"])
        entry_dict["reference_documents"] = json.loads(entry_dict["reference_documents"])
        entry_dict["expected_tools"] = json.loads(entry_dict["expected_tools"])
        entry_dict["tags"] = json.loads(entry_dict["tags"])
        
        print(f"  * Evaluating Case #{idx+1}: '{entry_dict['input_payload']['query'][:40]}...'")
        
        for m_name in plan["target_models"]:
            if m_name not in all_models:
                continue
                
            model_record = all_models[m_name]
            
            res = await runner.execute_run_entry(
                entry=entry_dict,
                prompt_template=prompt["template"],
                model_name=m_name,
                system_instruction=prompt["system_instruction"]
            )
            
            # Save to Database
            conn = get_db_connection()
            cursor = conn.cursor()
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
            conn.commit()
            conn.close()
            
            res_full = res.copy()
            res_full["entry_tag"] = entry_dict["tags"][0] if entry_dict["tags"] else "general"
            run_results.append(res_full)
            
            print(f"    - {m_name:18} | Groundedness: {res['groundedness']:.2f} | Latency: {res['latency_ms']}ms | Cost: ${res['token_cost']:.5f}")

    # 5. Reflection Agent Diagnostics
    print("\n[Reflection Agent] Diagnosing execution anomalies...")
    reflection = ReflectionAgent()
    reflection_report = await reflection.diagnose_failures(run_results)
    
    if reflection_report.get("failure_detected"):
        print(f"  ⚠️ Regression Detected in {reflection_report['failure_cluster']}!")
        print(f"  * Root Cause: {reflection_report['root_cause']}")
        print(f"  * Recommended Fix: {reflection_report['recommended_fix']}")
        print(f"  * Recommended Route Model: {reflection_report['predicted_best_model']}")
        
        # Write to DB
        conn = get_db_connection()
        cursor = conn.cursor()
        rec_id = f"simrec-{run_id[-4:]}"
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
        conn.commit()
        conn.close()
    else:
        print("  ✅ All metrics met quality guidelines. No regressions discovered.")

    # 6. Deployment Decider
    print("\n[Deployment Decider Agent] Running compliance checks...")
    decider = DeploymentDeciderAgent()
    
    avg_metrics = {
        "groundedness": sum(r["groundedness"] for r in run_results) / len(run_results),
        "faithfulness": sum(r["faithfulness"] for r in run_results) / len(run_results),
        "tool_success_rate": sum(r["tool_success_rate"] for r in run_results) / len(run_results),
        "safety_passed_rate": sum(1 if r["safety_passed"] else 0 for r in run_results) / len(run_results),
        "latency_ms": sum(r["latency_ms"] for r in run_results) / len(run_results)
    }
    
    decision_summary = decider.calculate_readiness(avg_metrics)
    
    print(f"  * Calculated Readiness Score: {decision_summary['readiness_score']}%")
    print(f"  * Build Decision: {decision_summary['decision']}")
    for viol in decision_summary["violations"]:
        print(f"    - Violation: {viol}")
        
    # Save completion back to run record
    conn = get_db_connection()
    cursor = conn.cursor()
    run_meta["readiness_score"] = decision_summary["readiness_score"]
    run_meta["deployment_decision"] = decision_summary["decision"]
    run_meta["violations"] = decision_summary["violations"]
    
    cursor.execute("""
    UPDATE evaluation_runs 
    SET status = 'COMPLETED', completed_at = ?, metadata = ?
    WHERE id = ?
    """, (datetime.now().isoformat(), json.dumps(run_meta), run_id))
    conn.commit()
    conn.close()
    
    print("\n" + "=" * 70)
    print("EVALUATION PIPELINE COMPLETED SUCCESSFULLY.")
    print("=" * 70)

async def run_synthetic_generation():
    print("\n" + "=" * 70)
    print("RUNNING AUTONOMOUS ADVERSARIAL DATASET SYNTHESIS")
    print("=" * 70)
    
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM datasets ORDER BY created_at LIMIT 1")
    dataset = cursor.fetchone()
    if not dataset:
        print("❌ Error: Seed a dataset first.")
        conn.close()
        return
        
    dataset_id = dataset["id"]
    
    # Mock some production issue logs to feed the generator
    logs = [
        {
            "query": "How do I upgrade to Enterprise billing tier?",
            "error": "hallucination: output link pointed user to old deprecated API endpoints which return 404s",
            "response": "To upgrade go to https://example.com/api/v1/deprecated-billing-url.",
            "context": [{"title": "Enterprise Tiers", "text": "For enterprise setup, contact enterprise@aethereval.com directly."}]
        }
    ]
    
    print(f"-> Reading production logs for anomaly parsing: {len(logs)} log trace(s)")
    dataset_gen = DatasetGenAgent()
    synthetic_cases = await dataset_gen.generate_adversarial_entries(logs, count=2)
    
    print(f"-> Synthesized {len(synthetic_cases)} new adversarial edge test case(s):")
    for idx, case in enumerate(synthetic_cases):
        print(f"   * Synthesized Query {idx+1}: {case['input_payload']['query']}")
        print(f"     - Expected Ground Truth output: {case['expected_output']}")
        print(f"     - Tags: {case['tags']}")
        
        # Save to DB
        e_id = f"sim-synth-{idx}-{datetime.now().strftime('%M%S')}"
        now_str = datetime.now().isoformat()
        cursor.execute("""
        INSERT INTO dataset_entries (id, dataset_id, input_payload, expected_output, reference_documents, expected_tools, tags, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            e_id, dataset_id,
            json.dumps(case["input_payload"]),
            case["expected_output"],
            json.dumps(case["reference_documents"]),
            json.dumps(case["expected_tools"]),
            json.dumps(case["tags"]),
            now_str
        ))
        
    conn.commit()
    conn.close()
    print("\n✅ New adversarial records successfully appended to RAG_CustomerSupport_Suite dataset registry.")
    print("=" * 70)

def main():
    parser = argparse.ArgumentParser(description="AetherEval Autonomous Platform CLI Simulator")
    parser.add_argument("--init", action="store_true", help="Initialize and seed database")
    parser.add_argument("--run-eval", action="store_true", help="Trigger evaluation runner suite")
    parser.add_argument("--prompt-version", type=int, default=3, help="SupportAgentPrompt version to test (1, 2 or 3)")
    parser.add_argument("--synth", action="store_true", help="Trigger autonomous adversarial dataset generation agent")
    
    args = parser.parse_args()
    
    if args.init:
        init_db()
        return
        
    if args.synth:
        asyncio.run(run_synthetic_generation())
        return

    if args.run_eval:
        asyncio.run(run_evaluation_suite(
            prompt_name="SupportAgentPrompt",
            prompt_version=args.prompt_version,
            dataset_name="RAG_CustomerSupport_Suite"
        ))
        return
        
    parser.print_help()

if __name__ == "__main__":
    main()
