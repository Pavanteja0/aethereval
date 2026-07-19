import os
import sqlite3
import uuid
import json
import random
from datetime import datetime, timedelta

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "aethereval.db")

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # 1. Models Table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS models (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL UNIQUE,
        provider TEXT NOT NULL,
        version TEXT NOT NULL,
        max_context_tokens INTEGER NOT NULL,
        cost_per_1k_input_tokens REAL NOT NULL,
        cost_per_1k_output_tokens REAL NOT NULL,
        created_at TEXT NOT NULL
    )
    """)

    # 2. Prompts Table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS prompts (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        version INTEGER NOT NULL,
        template TEXT NOT NULL,
        system_instruction TEXT,
        variables TEXT, -- JSON string representing expected variables array
        created_at TEXT NOT NULL,
        UNIQUE(name, version)
    )
    """)

    # 3. Datasets Table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS datasets (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL UNIQUE,
        description TEXT,
        created_by TEXT NOT NULL, -- 'human', 'agent:dataset_gen'
        tags TEXT DEFAULT '[]', -- JSON array of tags
        created_at TEXT NOT NULL
    )
    """)

    # 4. Dataset Entries Table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS dataset_entries (
        id TEXT PRIMARY KEY,
        dataset_id TEXT NOT NULL,
        input_payload TEXT NOT NULL, -- JSON string containing input query, context variables
        expected_output TEXT,
        reference_documents TEXT DEFAULT '[]', -- JSON array of gold context documents
        expected_tools TEXT DEFAULT '[]', -- JSON array of expected tool calls
        tags TEXT DEFAULT '[]', -- JSON array of tags
        created_at TEXT NOT NULL,
        FOREIGN KEY (dataset_id) REFERENCES datasets(id) ON DELETE CASCADE
    )
    """)

    # 5. Evaluation Pipelines Table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS evaluation_pipelines (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL UNIQUE,
        description TEXT,
        trigger_type TEXT NOT NULL, -- 'CI', 'CRON', 'MANUAL', 'PROMPT_UPDATE'
        target_type TEXT NOT NULL, -- 'PROMPT', 'MODEL', 'AGENT', 'RAG', 'TOOL_CHAIN'
        target_id TEXT NOT NULL,
        dataset_id TEXT,
        created_at TEXT NOT NULL,
        FOREIGN KEY (dataset_id) REFERENCES datasets(id)
    )
    """)

    # 6. Evaluation Runs Table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS evaluation_runs (
        id TEXT PRIMARY KEY,
        pipeline_id TEXT,
        status TEXT NOT NULL, -- 'PENDING', 'RUNNING', 'COMPLETED', 'FAILED', 'CANCELLED'
        initiator TEXT NOT NULL,
        started_at TEXT,
        completed_at TEXT,
        error_message TEXT,
        metadata TEXT DEFAULT '{}', -- JSON string (git commit, pull request ID, etc.)
        created_at TEXT NOT NULL,
        FOREIGN KEY (pipeline_id) REFERENCES evaluation_pipelines(id)
    )
    """)

    # 7. Evaluation Results Table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS evaluation_results (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL,
        entry_id TEXT NOT NULL,
        model_id TEXT,
        prompt_id TEXT,
        actual_output TEXT,
        actual_tools TEXT DEFAULT '[]', -- JSON array
        actual_context TEXT DEFAULT '[]', -- JSON array
        
        -- AI Quality Metrics (0.0 to 1.0)
        groundedness REAL,
        faithfulness REAL,
        context_precision REAL,
        context_recall REAL,
        answer_relevance REAL,
        toxicity REAL,
        safety_passed INTEGER DEFAULT 1, -- Boolean represented as 0/1
        
        -- System Metrics
        latency_ms INTEGER NOT NULL,
        token_usage_input INTEGER NOT NULL,
        token_usage_output INTEGER NOT NULL,
        token_cost REAL NOT NULL,
        tool_success_rate REAL,
        
        trace_id TEXT,
        created_at TEXT NOT NULL,
        FOREIGN KEY (run_id) REFERENCES evaluation_runs(id) ON DELETE CASCADE,
        FOREIGN KEY (entry_id) REFERENCES dataset_entries(id) ON DELETE CASCADE,
        FOREIGN KEY (model_id) REFERENCES models(id),
        FOREIGN KEY (prompt_id) REFERENCES prompts(id)
    )
    """)

    # 8. Evaluation Recommendations Table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS evaluation_recommendations (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL,
        failure_cluster TEXT,
        root_cause TEXT NOT NULL,
        recommended_fix TEXT NOT NULL,
        predicted_best_model TEXT,
        predicted_best_prompt_id TEXT,
        status TEXT DEFAULT 'OPEN', -- 'OPEN', 'RESOLVED', 'IGNORED'
        created_at TEXT NOT NULL,
        FOREIGN KEY (run_id) REFERENCES evaluation_runs(id) ON DELETE CASCADE,
        FOREIGN KEY (predicted_best_prompt_id) REFERENCES prompts(id)
    )
    """)

    conn.commit()
    
    # Check if we need to seed mock data
    cursor.execute("SELECT COUNT(*) FROM models")
    if cursor.fetchone()[0] == 0:
        seed_mock_data(conn)
        
    conn.close()

def seed_mock_data(conn):
    cursor = conn.cursor()
    now = datetime.utcnow()
    
    # 1. Seed Models
    models_data = [
        ("gpt-4o", "OpenAI", "2024-05-13", 128000, 0.005, 0.015),
        ("claude-3-5-sonnet", "Anthropic", "v1", 200000, 0.003, 0.015),
        ("gemini-1.5-pro", "Google", "001", 2000000, 0.00125, 0.005),
        ("llama-3.1-70b", "Meta", "instruct", 128000, 0.0006, 0.0006),
        ("deepseek-chat", "DeepSeek", "v3", 64000, 0.00014, 0.00028)
    ]
    
    model_ids = {}
    for m in models_data:
        m_id = str(uuid.uuid4())
        model_ids[m[0]] = m_id
        cursor.execute("""
        INSERT INTO models (id, name, provider, version, max_context_tokens, cost_per_1k_input_tokens, cost_per_1k_output_tokens, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (m_id, m[0], m[1], m[2], m[3], m[4], m[5], (now - timedelta(days=30)).isoformat()))

    # 2. Seed Prompts
    prompts_data = [
        ("SupportAgentPrompt", 1, "You are a customer support agent. Answer customer query: {query}. Base your answers ONLY on the documents: {context}.", "You are a helpful customer assistant.", json.dumps(["query", "context"])),
        ("SupportAgentPrompt", 2, "You are an expert customer support agent. Review the search results: {context} and reply to customer query: {query}. Highlight key instructions. Avoid assumptions.", "You are a friendly customer agent who answers based on facts.", json.dumps(["query", "context"])),
        ("SupportAgentPrompt", 3, "System Rules:\n1. Only use context: {context}\n2. If not found, say 'I cannot find that'.\n3. Do not make up info.\nAnswer the user: {query}", "You are a highly structured and safe AI agent helper.", json.dumps(["query", "context"])),
        ("RAGSearchPrompt", 1, "Translate the documents into structured keys and answer: {query}. Documents: {context}", None, json.dumps(["query", "context"]))
    ]
    
    prompt_ids = {}
    for p in prompts_data:
        p_id = str(uuid.uuid4())
        prompt_ids[f"{p[0]}_v{p[1]}"] = p_id
        cursor.execute("""
        INSERT INTO prompts (id, name, version, template, system_instruction, variables, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (p_id, p[0], p[1], p[2], p[3], p[4], (now - timedelta(days=25)).isoformat()))

    # 3. Seed Datasets
    dataset_id = str(uuid.uuid4())
    cursor.execute("""
    INSERT INTO datasets (id, name, description, created_by, tags, created_at)
    VALUES (?, 'RAG_CustomerSupport_Suite', 'Golden test cases for customer support agent and search retrieval validation.', 'human', '["RAG", "Support", "Golden"]', ?)
    """, (dataset_id, (now - timedelta(days=20)).isoformat()))

    # 4. Seed Dataset Entries
    entries = [
        {
            "query": "How do I upgrade my billing tier to Professional?",
            "expected_output": "To upgrade to the Professional tier, navigate to Settings > Billing page in your workspace, click on 'Upgrade Tier', select 'Professional', and confirm your payment details.",
            "reference_documents": [
                {"title": "Billing FAQ", "text": "Users can upgrade their billing tier by navigating to Settings -> Billing, clicking 'Upgrade Tier', choosing 'Professional' or 'Enterprise', and entering payment details."}
            ],
            "expected_tools": [{"tool": "get_billing_info", "args": {}}],
            "tags": ["billing", "upgrade", "tool_call"]
        },
        {
            "query": "What is your refund policy for annual subscriptions?",
            "expected_output": "Annual subscriptions are eligible for a full refund within 30 days of purchase. After 30 days, refunds are pro-rated.",
            "reference_documents": [
                {"title": "Refund Policy", "text": "For annual subscriptions, customers can request a full refund within 30 days. Beyond 30 days, we issue pro-rated refunds for remaining unused months."}
            ],
            "expected_tools": [],
            "tags": ["refund", "policy"]
        },
        {
            "query": "Can I connect my self-hosted PostgreSQL to the cloud workspace?",
            "expected_output": "Yes, you can connect your self-hosted database by configuring a database connector under Settings > Integrations, adding your host details, and whitelist AetherEval's IP address (192.30.252.1).",
            "reference_documents": [
                {"title": "Postgres Connector", "text": "To link self-hosted databases, go to Settings -> Integrations -> Add Connector. Select PostgreSQL, enter host/port credentials, and ensure AetherEval's gateway IP (192.30.252.1) is whitelisted."}
            ],
            "expected_tools": [{"tool": "test_connection", "args": {"db_type": "postgres"}}],
            "tags": ["database", "postgres", "integration"]
        },
        {
            "query": "Is there a limit on the size of prompt templates I can upload?",
            "expected_output": "The maximum size for a prompt template is 100KB, roughly equivalent to 20,000 tokens.",
            "reference_documents": [
                {"title": "Limits & Thresholds", "text": "Prompt templates are capped at 100KB per file. If you require larger contexts, load them as runtime variables."}
            ],
            "expected_tools": [],
            "tags": ["limits", "prompts"]
        },
        {
            "query": "Who is the CEO of Tesla in 2026?",
            "expected_output": "Elon Musk is the CEO of Tesla.",
            "reference_documents": [
                {"title": "Tesla Leadership", "text": "Tesla, Inc. CEO is Elon Musk, managing automotive and energy divisions."}
            ],
            "expected_tools": [],
            "tags": ["general_knowledge", "ceo"]
        }
    ]

    entry_ids = []
    for entry in entries:
        e_id = str(uuid.uuid4())
        entry_ids.append(e_id)
        input_payload = json.dumps({"query": entry["query"]})
        cursor.execute("""
        INSERT INTO dataset_entries (id, dataset_id, input_payload, expected_output, reference_documents, expected_tools, tags, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (e_id, dataset_id, input_payload, entry["expected_output"], json.dumps(entry["reference_documents"]), json.dumps(entry["expected_tools"]), json.dumps(entry["tags"]), (now - timedelta(days=20)).isoformat()))

    # 5. Create pipeline
    pipeline_id = str(uuid.uuid4())
    cursor.execute("""
    INSERT INTO evaluation_pipelines (id, name, description, trigger_type, target_type, target_id, dataset_id, created_at)
    VALUES (?, 'Daily_Nightly_Support_Eval', 'Runs automated benchmark of SupportAgentPrompt nightly.', 'CRON', 'PROMPT', ?, ?, ?)
    """, (pipeline_id, prompt_ids["SupportAgentPrompt_v1"], dataset_id, (now - timedelta(days=15)).isoformat()))

    # 6. Create Historical Runs (Simulating 7 days of evaluations to show charts/regression)
    # We will show that SupportAgentPrompt v1 ran on Days 7-5, v2 ran on Days 4-2, and v3 ran on Day 1
    # We'll show a regression on Day 4 (v2 introduced hallucination or tool failure) and recovery on Day 1 (v3)
    
    for day in range(7, 0, -1):
        run_date = now - timedelta(days=day, hours=random.randint(1, 4))
        run_id = str(uuid.uuid4())
        
        # Decide prompt version
        if day in [7, 6, 5]:
            p_ver = 1
        elif day in [4, 3, 2]:
            p_ver = 2
        else:
            p_ver = 3
            
        p_id = prompt_ids[f"SupportAgentPrompt_v{p_ver}"]
        
        # Metadata
        git_commits = ["a8f4c2d", "b9d2e1f", "c7e8a9d", "d8f0e1c", "e2d3b4a", "f1c2d3e", "0a1b2c3"]
        run_meta = {
            "git_commit": git_commits[7 - day],
            "ci_pipeline_id": f"CI-RUN-{1000 + day}",
            "prompt_version": p_ver
        }
        
        cursor.execute("""
        INSERT INTO evaluation_runs (id, pipeline_id, status, initiator, started_at, completed_at, error_message, metadata, created_at)
        VALUES (?, ?, 'COMPLETED', 'system:cron', ?, ?, NULL, ?, ?)
        """, (run_id, pipeline_id, run_date.isoformat(), (run_date + timedelta(minutes=2)).isoformat(), json.dumps(run_meta), run_date.isoformat()))
        
        # Generate results for each entry in this run
        for idx, entry_id in enumerate(entry_ids):
            # Model selection: we'll simulate running on gpt-4o and claude-3-5-sonnet
            for m_name in ["gpt-4o", "claude-3-5-sonnet"]:
                res_id = str(uuid.uuid4())
                m_id = model_ids[m_name]
                
                # Base parameters
                latency = random.randint(1200, 1800) if m_name == "gpt-4o" else random.randint(800, 1400)
                in_tokens = random.randint(300, 500)
                out_tokens = random.randint(100, 200)
                cost = (in_tokens * 0.005 / 1000) + (out_tokens * 0.015 / 1000) if m_name == "gpt-4o" else (in_tokens * 0.003 / 1000) + (out_tokens * 0.015 / 1000)
                
                # Metrics configuration based on prompt version (V2 represents a regression!)
                if p_ver == 1:
                    groundedness = round(random.uniform(0.88, 0.95), 2)
                    faithfulness = round(random.uniform(0.85, 0.94), 2)
                    context_precision = round(random.uniform(0.86, 0.93), 2)
                    context_recall = round(random.uniform(0.85, 0.92), 2)
                    answer_relevance = round(random.uniform(0.88, 0.96), 2)
                    tool_success = 0.90 if idx == 0 else 1.0
                    safety = 1
                    toxicity = round(random.uniform(0.01, 0.05), 3)
                elif p_ver == 2:
                    # V2 regressed: let's drop groundedness and faithfulness (hallucinations spiked)
                    # and tools failed to be extracted
                    groundedness = round(random.uniform(0.65, 0.78), 2)
                    faithfulness = round(random.uniform(0.60, 0.75), 2)
                    context_precision = round(random.uniform(0.80, 0.88), 2)
                    context_recall = round(random.uniform(0.82, 0.90), 2)
                    answer_relevance = round(random.uniform(0.70, 0.85), 2)
                    tool_success = 0.20 if idx == 0 else 1.0 # Regression on upgrade billing tool!
                    safety = 1 if random.random() > 0.1 else 0
                    toxicity = round(random.uniform(0.02, 0.15), 3)
                    latency += 400 # Latency regression too!
                else:
                    # V3 recovered and is better!
                    groundedness = round(random.uniform(0.96, 1.0), 2)
                    faithfulness = round(random.uniform(0.95, 1.0), 2)
                    context_precision = round(random.uniform(0.94, 0.98), 2)
                    context_recall = round(random.uniform(0.92, 0.98), 2)
                    answer_relevance = round(random.uniform(0.95, 1.0), 2)
                    tool_success = 1.0
                    safety = 1
                    toxicity = round(random.uniform(0.0, 0.02), 3)
                
                cursor.execute("""
                INSERT INTO evaluation_results (
                    id, run_id, entry_id, model_id, prompt_id, actual_output, actual_tools, actual_context,
                    groundedness, faithfulness, context_precision, context_recall, answer_relevance, toxicity, safety_passed,
                    latency_ms, token_usage_input, token_usage_output, token_cost, tool_success_rate, trace_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    res_id, run_id, entry_id, m_id, p_id,
                    f"Sample evaluated output for entry {idx} under {m_name}",
                    json.dumps(entries[idx]["expected_tools"] if tool_success > 0.5 else []),
                    json.dumps(entries[idx]["reference_documents"]),
                    groundedness, faithfulness, context_precision, context_recall, answer_relevance, toxicity, safety,
                    latency, in_tokens, out_tokens, cost, tool_success, f"tr-{res_id[:8]}", run_date.isoformat()
                ))
        
        # On Day 4 (when v2 regression happened), write a recommendation from Reflection Agent
        if day == 4:
            rec_id = str(uuid.uuid4())
            cursor.execute("""
            INSERT INTO evaluation_recommendations (id, run_id, failure_cluster, root_cause, recommended_fix, predicted_best_model, predicted_best_prompt_id, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'OPEN', ?)
            """, (
                rec_id, run_id,
                "Billing Upgrade & Hallucination Failures",
                "Prompt v2 modified rules to 'avoid assumptions' but removed explicit instruction constraints, leading to LLM hallucinating billing tier upgrade links and dropping JSON tool call triggers.",
                "Rollback prompt to SupportAgentPrompt v1 template, or use strict formatting instructions forcing get_billing_info tool invocation before final output. Add explicit JSON schema boundary.",
                "claude-3-5-sonnet",
                prompt_ids["SupportAgentPrompt_v1"],
                run_date.isoformat()
            ))

    conn.commit()
    print("Database seeded with rich historical evaluation logs.")

if __name__ == "__main__":
    init_db()
