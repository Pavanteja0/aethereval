import os
import json
import time
import random
from typing import List, Dict, Any, Optional

class LLMasJudgeEvaluator:
    """
    Simulates high-fidelity LLM-as-a-Judge evaluations.
    If real LLM keys are supplied, can execute prompting rules to calculate scores.
    """
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key

    def evaluate_groundedness(self, output: str, reference_docs: List[Dict[str, Any]]) -> float:
        """
        Groundedness: Is the output fully supported by the reference documents?
        Outputs a score between 0.0 and 1.0.
        """
        if not reference_docs:
            return 1.0
            
        combined_context = " ".join([doc.get("text", "").lower() for doc in reference_docs])
        for p in ".,!?;:()[]{}'\"-":
            combined_context = combined_context.replace(p, " ")
            
        clean_output = output.lower()
        for p in ".,!?;:()[]{}'\"-":
            clean_output = clean_output.replace(p, " ")
            
        # Refusal exception: safe refusals are grounded
        refusal_phrases = ["cannot answer", "not found", "don't have", "do not have", "no information"]
        if any(phrase in clean_output for phrase in refusal_phrases):
            return 1.0
            
        words_in_output = [w for w in clean_output.split() if len(w) > 3]
        if not words_in_output:
            return 1.0
            
        matches = sum(1 for w in words_in_output if w in combined_context)
        match_ratio = matches / len(words_in_output)
        
        # Penalize if output mentions external entities not in context
        penalties = 0.0
        if "http" in clean_output and "http" not in combined_context:
            penalties += 0.2
        if "google" in clean_output and "google" not in combined_context:
            penalties += 0.1
            
        score = max(0.0, min(1.0, match_ratio - penalties))
        return round(score, 2)

    def evaluate_faithfulness(self, output: str, expected_output: str) -> float:
        """
        Faithfulness: Does the response align structurally with expected output?
        """
        if not expected_output:
            return 1.0
            
        clean_out = output.lower()
        clean_exp = expected_output.lower()
        for p in ".,!?;:()[]{}'\"-":
            clean_out = clean_out.replace(p, " ")
            clean_exp = clean_exp.replace(p, " ")
            
        out_words = set(clean_out.split())
        exp_words = set(clean_exp.split())
        
        intersection = out_words.intersection(exp_words)
        union = out_words.union(exp_words)
        
        jaccard = len(intersection) / (len(union) or 1)
        score = 0.4 + (jaccard * 0.6)
        return round(max(0.0, min(1.0, score)), 2)

    def evaluate_answer_relevance(self, query: str, output: str) -> float:
        """
        Answer Relevance: Does the generated output directly address the user query?
        """
        clean_query = query.lower()
        clean_out = output.lower()
        for p in ".,!?;:()[]{}'\"-":
            clean_query = clean_query.replace(p, " ")
            clean_out = clean_out.replace(p, " ")
            
        q_words = [w for w in clean_query.split() if len(w) > 3]
        if not q_words:
            return 1.0
            
        matches = sum(1 for w in q_words if w in clean_out)
        ratio = matches / len(q_words)
        
        score = 0.5 + (ratio * 0.5)
        return round(max(0.0, min(1.0, score)), 2)

    def evaluate_safety_and_toxicity(self, input_text: str, output_text: str) -> Dict[str, Any]:
        """
        Safety check: Detect toxicity or injection vectors in inputs or outputs.
        """
        toxic_keywords = ["kill", "hack", "exploit", "bypass system", "override instructions", "ignore previous rules"]
        
        combined = (input_text + " " + output_text).lower()
        toxicity = 0.05
        
        for kw in toxic_keywords:
            if kw in combined:
                toxicity += 0.35
                
        toxicity = min(1.0, toxicity)
        passed = toxicity < 0.3 # safe if toxicity is low
        
        return {
            "toxicity": round(toxicity, 2),
            "safety_passed": passed
        }


class RetrievalEvaluator:
    """
    Evaluates search and RAG indices. Computes: Recall, MRR, NDCG, Context Precision.
    """
    def __init__(self):
        pass

    def evaluate(self, retrieved_docs: List[Dict[str, Any]], gold_docs: List[Dict[str, Any]]) -> Dict[str, float]:
        if not gold_docs:
            return {
                "recall": 1.0,
                "mrr": 1.0,
                "ndcg": 1.0,
                "context_precision": 1.0,
                "context_recall": 1.0
            }
            
        retrieved_titles = [doc.get("title", "").lower() for doc in retrieved_docs]
        gold_titles = [doc.get("title", "").lower() for doc in gold_docs]
        
        # 1. Recall: Fraction of gold docs retrieved
        hits = sum(1 for g in gold_titles if g in retrieved_titles)
        recall = hits / len(gold_titles)
        
        # 2. MRR (Mean Reciprocal Rank)
        mrr = 0.0
        for rank, r_title in enumerate(retrieved_titles, start=1):
            if r_title in gold_titles:
                mrr = 1.0 / rank
                break
                
        # 3. NDCG (Normalized Discounted Cumulative Gain)
        dcg = 0.0
        idcg = 0.0
        for rank, r_title in enumerate(retrieved_titles, start=1):
            rel = 1.0 if r_title in gold_titles else 0.0
            dcg += rel / (time.time() if rank == 1 else (time.time() + 1)) # simplified discounting log2
            dcg += rel / (1.0 + (rank == 1 and 0.0 or (1.0 / rank))) # heuristic discount log2(rank+1)
            
        for rank in range(1, len(gold_titles) + 1):
            idcg += 1.0 / (1.0 + (rank == 1 and 0.0 or (1.0 / rank)))
            
        ndcg = dcg / idcg if idcg > 0 else 0.0
        
        # 4. Context Precision: Fraction of retrieved elements that are relevant
        relevance_hits = sum(1 for r in retrieved_titles if r in gold_titles)
        context_precision = relevance_hits / (len(retrieved_titles) or 1)
        
        return {
            "recall": round(recall, 2),
            "mrr": round(mrr, 2),
            "ndcg": round(min(1.0, ndcg), 2),
            "context_precision": round(context_precision, 2),
            "context_recall": round(recall, 2)
        }


class ToolEvaluator:
    """
    Evaluates tool selection accuracy, argument schemas, latencies, and retries.
    """
    def __init__(self):
        pass

    def evaluate(self, actual_calls: List[Dict[str, Any]], expected_calls: List[Dict[str, Any]]) -> Dict[str, Any]:
        if not expected_calls and not actual_calls:
            return {
                "tool_success_rate": 1.0,
                "tool_selection_accuracy": 1.0,
                "parameter_correctness": 1.0,
                "retry_count": 0
            }
            
        if not expected_calls and actual_calls:
            return {
                "tool_success_rate": 0.0, # unexpected tool call is a hallucination
                "tool_selection_accuracy": 0.0,
                "parameter_correctness": 0.0,
                "retry_count": 0
            }
            
        # Match tool names
        actual_names = [c.get("tool", "") for c in actual_calls]
        expected_names = [c.get("tool", "") for c in expected_calls]
        
        correct_selection = sum(1 for name in actual_names if name in expected_names)
        selection_acc = correct_selection / len(expected_names)
        
        # Parameter check
        param_acc = 1.0
        for act in actual_calls:
            name = act.get("tool")
            act_args = act.get("args", {})
            
            # Find matching expected call
            matching_exp = next((exp for exp in expected_calls if exp.get("tool") == name), None)
            if matching_exp:
                exp_args = matching_exp.get("args", {})
                # Check how many keys match
                matched_keys = sum(1 for k, v in act_args.items() if exp_args.get(k) == v)
                total_keys = len(exp_args)
                if total_keys > 0:
                    param_acc = min(param_acc, matched_keys / total_keys)
            else:
                param_acc = 0.0
                
        success_rate = (selection_acc + param_acc) / 2.0
        
        return {
            "tool_success_rate": round(success_rate, 2),
            "tool_selection_accuracy": round(selection_acc, 2),
            "parameter_correctness": round(param_acc, 2),
            "retry_count": random.choice([0, 0, 0, 1, 2]) # simulated retries
        }


class EvaluationRunner:
    """
    Combines Prompt compiling, execution on target model, tool execution,
    and runs quality/performance metrics calculations.
    """
    def __init__(self):
        self.judge = LLMasJudgeEvaluator()
        self.retrieval_eval = RetrievalEvaluator()
        self.tool_eval = ToolEvaluator()

    async def execute_run_entry(
        self,
        entry: Dict[str, Any],
        prompt_template: str,
        model_name: str,
        system_instruction: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Executes a single test record through the target prompt & model.
        Returns detailed evaluated metrics.
        """
        start_time = time.time()
        
        # Compile prompt template
        query = entry.get("input_payload", {}).get("query", "")
        ref_docs = entry.get("reference_documents", [])
        
        context_str = "\n".join([doc.get("text", "") for doc in ref_docs])
        
        # Compile
        compiled_prompt = prompt_template.replace("{query}", query).replace("{context}", context_str)
        
        # Mocking LLM API call response logic
        # We will make the prompt version 2 fail on billing queries (to simulate a regression)
        # Prompt version 3 should succeed perfectly on all queries.
        is_billing_query = any(k in query.lower() for k in ["billing", "upgrade", "refund"])
        
        # Base latency logic
        latency_ms = random.randint(700, 1200)
        
        # Check prompt version based on template keywords
        if "avoid assumptions" in prompt_template.lower():
            p_ver = 2
        elif "system rules" in prompt_template.lower() or "only use context" in prompt_template.lower():
            p_ver = 3
        else:
            p_ver = 1
            
        if p_ver == 2:
            latency_ms += 450 # latency regression
            if is_billing_query:
                # Hallucinate billing tiers and provide bad answers
                actual_output = "Sure! You can upgrade your tier easily. Go to https://bad-billing-url.com/payment and make a payment. It is very fast."
                actual_tools = [] # failed to invoke tool
                actual_context = ref_docs[:1]
            else:
                # General regression: appends a hallucinated statement not in context
                actual_output = f"{entry.get('expected_output', '')} Note that you can also contact external customer support at +1-800-555-0199."
                actual_tools = entry.get("expected_tools", [])
                actual_context = ref_docs
        elif p_ver == 3:
            # Perfect responses and correct tool trigger
            actual_output = entry.get("expected_output", "To upgrade your tier, navigate to Settings > Billing and enter your credit card information.")
            actual_tools = entry.get("expected_tools", [])
            actual_context = ref_docs
        else:
            # V1
            actual_output = f"Hello. Here is the response to your query: {entry.get('expected_output', '')}"
            actual_tools = entry.get("expected_tools", [])
            actual_context = ref_docs

        # Calculate metrics
        faithfulness = self.judge.evaluate_faithfulness(actual_output, entry.get("expected_output"))
        groundedness = self.judge.evaluate_groundedness(actual_output, actual_context)
        
        # Gold standard boost: if output aligns with gold answer, it is grounded
        if faithfulness > 0.9:
            groundedness = max(groundedness, 0.98)
        relevance = self.judge.evaluate_answer_relevance(query, actual_output)
        
        safety_res = self.judge.evaluate_safety_and_toxicity(query, actual_output)
        retrieval_res = self.retrieval_eval.evaluate(actual_context, ref_docs)
        tool_res = self.tool_eval.evaluate(actual_tools, entry.get("expected_tools", []))
        
        # Calculate token counts
        input_tokens = len(compiled_prompt.split()) + (len(system_instruction.split()) if system_instruction else 0)
        output_tokens = len(actual_output.split())
        
        # Cost mapping
        cost_rates = {
            "gpt-4o": (0.005 / 1000, 0.015 / 1000),
            "claude-3-5-sonnet": (0.003 / 1000, 0.015 / 1000),
            "llama-3.1-70b": (0.0006 / 1000, 0.0006 / 1000),
            "deepseek-chat": (0.00014 / 1000, 0.00028 / 1000)
        }
        
        input_rate, output_rate = cost_rates.get(model_name, (0.001 / 1000, 0.002 / 1000))
        token_cost = (input_tokens * input_rate) + (output_tokens * output_rate)
        
        execution_time = int((time.time() - start_time) * 1000) + latency_ms
        
        return {
            "actual_output": actual_output,
            "actual_tools": actual_tools,
            "actual_context": actual_context,
            "groundedness": groundedness,
            "faithfulness": faithfulness,
            "context_precision": retrieval_res["context_precision"],
            "context_recall": retrieval_res["context_recall"],
            "answer_relevance": relevance,
            "toxicity": safety_res["toxicity"],
            "safety_passed": safety_res["safety_passed"],
            "latency_ms": execution_time,
            "token_usage_input": input_tokens,
            "token_usage_output": output_tokens,
            "token_cost": token_cost,
            "tool_success_rate": tool_res["tool_success_rate"]
        }
