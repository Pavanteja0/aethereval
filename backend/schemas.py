from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any
from datetime import datetime
from enum import Enum

class RunStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"

class AssetType(str, Enum):
    PROMPT = "PROMPT"
    MODEL = "MODEL"
    AGENT = "AGENT"
    RAG = "RAG"
    TOOL_CHAIN = "TOOL_CHAIN"

class ModelBase(BaseModel):
    name: str
    provider: str
    version: str
    max_context_tokens: int
    cost_per_1k_input_tokens: float
    cost_per_1k_output_tokens: float

class ModelResponse(ModelBase):
    id: str
    created_at: str

    class Config:
        from_attributes = True

class PromptBase(BaseModel):
    name: str
    version: int
    template: str
    system_instruction: Optional[str] = None
    variables: Optional[List[str]] = None

class PromptResponse(PromptBase):
    id: str
    created_at: str

    class Config:
        from_attributes = True

class DatasetBase(BaseModel):
    name: str
    description: Optional[str] = None
    created_by: str
    tags: List[str] = []

class DatasetResponse(DatasetBase):
    id: str
    created_at: str

    class Config:
        from_attributes = True

class DatasetEntryBase(BaseModel):
    input_payload: Dict[str, Any]
    expected_output: Optional[str] = None
    reference_documents: List[Dict[str, Any]] = []
    expected_tools: List[Dict[str, Any]] = []
    tags: List[str] = []

class DatasetEntryResponse(DatasetEntryBase):
    id: str
    dataset_id: str
    created_at: str

    class Config:
        from_attributes = True

class EvaluationPipelineBase(BaseModel):
    name: str
    description: Optional[str] = None
    trigger_type: str # 'CI', 'CRON', 'MANUAL', 'PROMPT_UPDATE'
    target_type: AssetType
    target_id: str
    dataset_id: Optional[str] = None

class EvaluationPipelineResponse(EvaluationPipelineBase):
    id: str
    created_at: str

    class Config:
        from_attributes = True

class EvaluationRunBase(BaseModel):
    pipeline_id: Optional[str] = None
    status: RunStatus = RunStatus.PENDING
    initiator: str
    metadata: Dict[str, Any] = {}

class EvaluationRunResponse(EvaluationRunBase):
    id: str
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    error_message: Optional[str] = None
    created_at: str

    class Config:
        from_attributes = True

class EvaluationResultBase(BaseModel):
    run_id: str
    entry_id: str
    model_id: Optional[str] = None
    prompt_id: Optional[str] = None
    actual_output: Optional[str] = None
    actual_tools: List[Dict[str, Any]] = []
    actual_context: List[Dict[str, Any]] = []
    
    # AI Quality metrics
    groundedness: Optional[float] = None
    faithfulness: Optional[float] = None
    context_precision: Optional[float] = None
    context_recall: Optional[float] = None
    answer_relevance: Optional[float] = None
    toxicity: Optional[float] = None
    safety_passed: bool = True
    
    # Performance metrics
    latency_ms: int
    token_usage_input: int
    token_usage_output: int
    token_cost: float
    tool_success_rate: Optional[float] = None
    
    trace_id: Optional[str] = None

class EvaluationResultResponse(EvaluationResultBase):
    id: str
    created_at: str

    class Config:
        from_attributes = True

class RecommendationResponse(BaseModel):
    id: str
    run_id: str
    failure_cluster: Optional[str] = None
    root_cause: str
    recommended_fix: str
    predicted_best_model: Optional[str] = None
    predicted_best_prompt_id: Optional[str] = None
    status: str
    created_at: str

    class Config:
        from_attributes = True
