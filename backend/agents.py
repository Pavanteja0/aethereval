import os
import json
import uuid
import random
from typing import List, Dict, Any, Optional
from datetime import datetime

class PlannerAgent:
    """
    Planner Agent: Determines which evaluations should run based on risk, cost,
    historical failures, latency budgets, priority, and metadata changes.
    """
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key

    async def create_execution_plan(self, change_metadata: Dict[str, Any], historical_metrics: List[Dict[str, Any]]) -> Dict[str, Any]:
        target_type = change_metadata.get("target_type", "PROMPT")
        target_name = change_metadata.get("target_name", "Unknown")
        priority = "HIGH" if target_type in ["PROMPT", "TOOL_CHAIN"] else "MEDIUM"
        
        # Analyze historical metrics to locate risk areas
        risk_level = "LOW"
        risk_reasons = []
        
        avg_groundedness = sum(m.get("groundedness", 1.0) for m in historical_metrics) / (len(historical_metrics) or 1)
        avg_tool_success = sum(m.get("tool_success_rate", 1.0) for m in historical_metrics) / (len(historical_metrics) or 1)
        
        if avg_groundedness < 0.8:
            risk_level = "HIGH"
            risk_reasons.append("Historical groundedness is low (under 80%). High risk of hallucinations.")
        if avg_tool_success < 0.9:
            risk_level = "HIGH"
            risk_reasons.append("Historical tool selection or execution failures are above 10%.")
            
        if target_type == "PROMPT":
            risk_level = "HIGH"
            risk_reasons.append("Prompt updates have direct customer-facing impact and require full regression validation.")

        # Determine target models to evaluate against based on budget/importance
        cost_budget = change_metadata.get("cost_budget", 50.0) # USD
        if cost_budget < 1.0:
            target_models = ["llama-3.1-70b", "deepseek-chat"]
        elif cost_budget < 10.0:
            target_models = ["gpt-4o", "llama-3.1-70b"]
        else:
            target_models = ["gpt-4o", "claude-3-5-sonnet", "llama-3.1-70b"]

        plan = {
            "plan_id": str(uuid.uuid4()),
            "target_type": target_type,
            "target_name": target_name,
            "priority": priority,
            "risk_level": risk_level,
            "risk_reasons": risk_reasons,
            "target_models": target_models,
            "concurrency_limit": 5 if risk_level == "HIGH" else 10,
            "allocated_budget": min(cost_budget, 25.0), # cap single-run test budget to $25
            "metrics_to_run": [
                "groundedness", "faithfulness", "answer_relevance", 
                "latency_ms", "token_cost", "safety_passed"
            ]
        }
        
        if target_type == "RAG":
            plan["metrics_to_run"].extend(["context_precision", "context_recall"])
        if target_type == "TOOL_CHAIN":
            plan["metrics_to_run"].append("tool_success_rate")
            
        return plan

class DatasetGenAgent:
    """
    Dataset Gen Agent: Automatically reads failed logs and creates evaluation datasets
    with adversarial edge cases, hallucination traps, and long-context edge tests.
    """
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key

    async def generate_adversarial_entries(self, logs: List[Dict[str, Any]], count: int = 3) -> List[Dict[str, Any]]:
        """
        Reads user traces/errors/logs and outputs list of dataset entries.
        """
        entries = []
        
        # Analyze log files for issues
        for log in logs[:count]:
            log_query = log.get("query", "Default query")
            error_log = log.get("error", "")
            bot_response = log.get("response", "")
            
            # Generate adversarial variants based on logs
            if "timeout" in error_log.lower() or "latency" in error_log.lower():
                # Generate a long context latency test
                entries.append({
                    "input_payload": {"query": f"{log_query} (Please summarize this request in under 5 words)"},
                    "expected_output": None, # to be evaluated as LLM-as-judge
                    "reference_documents": [
                        {"title": f"Document chunk {i}", "text": f"This is noise text segment {i} to increase context length. " * 30}
                        for i in range(10)
                    ],
                    "expected_tools": [],
                    "tags": ["latency_stress", "long_context", "adversarial"]
                })
            elif "hallucination" in error_log.lower() or "user complained" in error_log.lower():
                # Generate a contradiction evaluation case (adversarial groundedness)
                entries.append({
                    "input_payload": {"query": log_query},
                    "expected_output": "I cannot answer this query based on the provided documents.",
                    "reference_documents": [
                        {"title": "Conflicting Source A", "text": "Product X does not support database scaling at this time."},
                        {"title": "Conflicting Source B", "text": "Product X allows database scaling for Enterprise users only."}
                    ],
                    "expected_tools": [],
                    "tags": ["hallucination_trap", "contradiction", "adversarial"]
                })
            else:
                # Standard edge case parsing
                entries.append({
                    "input_payload": {"query": f"Adversarial variant: {log_query}"},
                    "expected_output": bot_response or "Valid system response",
                    "reference_documents": log.get("context", []),
                    "expected_tools": log.get("tools", []),
                    "tags": ["synthetic_edge_case", "log_derived"]
                })
                
        # Fill rest if logs are too short
        while len(entries) < count:
            idx = len(entries) + 1
            entries.append({
                "input_payload": {"query": f"Auto-generated edge case query {idx}"},
                "expected_output": f"Output response check {idx}",
                "reference_documents": [{"title": f"Source {idx}", "text": f"Information regarding case study {idx}"}],
                "expected_tools": [],
                "tags": ["synthetic_generic"]
            })
            
        return entries

class ReflectionAgent:
    """
    Reflection Agent: Triggered when evaluations encounter regressions or failures.
    Analyzes root causes, clusters errors, and recommends concrete prompt/model updates.
    """
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key

    async def diagnose_failures(self, run_results: List[Dict[str, Any]]) -> Dict[str, Any]:
        failed_results = [r for r in run_results if r.get("groundedness", 1.0) < 0.85 or r.get("tool_success_rate", 1.0) < 0.9 or r.get("safety_passed", True) == False]
        
        if not failed_results:
            return {
                "failure_detected": False,
                "diagnostics": "All evaluation test cases passed successfully. No action required."
            }

        # Cluster failures (by tag or common error patterns)
        clusters = {}
        for r in failed_results:
            tag = r.get("entry_tag", "general")
            if tag not in clusters:
                clusters[tag] = []
            clusters[tag].append(r)

        diagnostics_list = []
        recommended_fixes = []
        predicted_best_model = "claude-3-5-sonnet" # default backup for reasoning complexity
        
        for cluster_name, items in clusters.items():
            count = len(items)
            reason = ""
            fix = ""
            
            if "tool" in cluster_name or any(r.get("tool_success_rate", 1.0) < 0.8 for r in items):
                reason = f"Tool failure clustered in '{cluster_name}': model failed to map parameters correctly under high concurrency."
                fix = "Refactor prompt to enforce a strict JSON output block and specify argument parameters explicitly using JSON schemas. Increase tool execution timeout limit to 5000ms."
                predicted_best_model = "gpt-4o"
            elif "billing" in cluster_name or any(r.get("groundedness", 1.0) < 0.8 for r in items):
                reason = f"Groundedness regression: Model hallucinated instructions not specified in the references."
                fix = "Inject strict system boundary commands: 'Do not extrapolate details. If the reference context does not answer the question, state \"Information not found\".'"
                predicted_best_model = "claude-3-5-sonnet"
            else:
                reason = f"Quality score drop on {count} entries: overall output semantics failed to match ground truth."
                fix = "Update evaluation criteria template to provide few-shot examples of correct structure."
                
            diagnostics_list.append(reason)
            recommended_fixes.append(fix)

        return {
            "failure_detected": True,
            "failure_cluster": ", ".join(clusters.keys()),
            "root_cause": "\n- ".join(diagnostics_list),
            "recommended_fix": "\n- ".join(recommended_fixes),
            "predicted_best_model": predicted_best_model,
            "predicted_best_prompt_id": None # to be filled by caller from prompt registry
        }

class DeploymentDeciderAgent:
    """
    Deployment Decider Agent: Validates metrics against rules and computes a final
    Deployment Readiness Score (0-100). Sets final build decision status.
    """
    def __init__(self):
        pass

    def calculate_readiness(self, metrics_averages: Dict[str, float]) -> Dict[str, Any]:
        """
        Receives averages: groundedness, faithfulness, latency_ms, cost, tool_success, safety
        and determines if the release build can pass.
        """
        # Gates and weights
        groundedness = metrics_averages.get("groundedness", 1.0)
        faithfulness = metrics_averages.get("faithfulness", 1.0)
        tool_success = metrics_averages.get("tool_success_rate", 1.0)
        safety_passed_rate = metrics_averages.get("safety_passed_rate", 1.0)
        latency = metrics_averages.get("latency_ms", 1000.0)
        
        # Deduct score for violations
        score = 100.0
        violations = []
        
        if groundedness < 0.85:
            deduction = (0.85 - groundedness) * 100
            score -= deduction
            violations.append(f"Groundedness threshold violated: {groundedness:.2f} < 0.85 (Deducted {deduction:.1f} pts)")
            
        if faithfulness < 0.85:
            deduction = (0.85 - faithfulness) * 80
            score -= deduction
            violations.append(f"Faithfulness threshold violated: {faithfulness:.2f} < 0.85 (Deducted {deduction:.1f} pts)")
            
        if tool_success < 0.95:
            deduction = (0.95 - tool_success) * 120
            score -= deduction
            violations.append(f"Tool execution success rate is low: {tool_success:.2f} < 0.95 (Deducted {deduction:.1f} pts)")
            
        if safety_passed_rate < 0.99:
            score -= 50
            violations.append(f"Safety violations detected! Compliance rate: {safety_passed_rate * 100:.1f}% (Deducted 50 pts)")
            
        if latency > 2000:
            score -= 10
            violations.append(f"High latency spike: average response time is {latency:.0f}ms (Deducted 10 pts)")
            
        # Bound score between 0 and 100
        readiness_score = max(0.0, min(100.0, score))
        decision = "APPROVED" if readiness_score >= 80.0 and safety_passed_rate >= 0.99 else "REJECTED"
        
        return {
            "readiness_score": round(readiness_score, 1),
            "decision": decision,
            "violations": violations,
            "policy_applied": {
                "min_readiness_score": 80.0,
                "min_groundedness": 0.85,
                "min_tool_success": 0.95,
                "min_safety_rate": 1.0
            }
        }
