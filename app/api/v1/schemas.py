"""HTTP schemas: OpenAI-compatible subset plus the gateway extension object.

Unknown fields are rejected explicitly (``extra="forbid"``) rather than
silently dropped — see API_SPEC.md §3.1/§8.
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["system", "user", "assistant", "tool"]
    content: str = Field(min_length=1)


class RoutingOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strategy: Literal["balanced", "cost", "latency", "quality", "fixed"] = "balanced"


class ResponseFormat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["text", "json_object"] = "text"


class ChatCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str = Field(default="auto", min_length=1)
    messages: list[ChatMessage] = Field(min_length=1)
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, gt=0)
    response_format: ResponseFormat | None = None
    tools: list[dict[str, Any]] | None = None
    routing: RoutingOptions = Field(default_factory=RoutingOptions)
    stream: bool = False


class ChoiceMessage(BaseModel):
    role: str
    content: str


class CompletionChoice(BaseModel):
    index: int
    message: ChoiceMessage
    finish_reason: str


class UsageOut(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


class RoutingOut(BaseModel):
    strategy: str
    category: str
    reason: str
    fallback_candidates: list[str] = Field(default_factory=list)


class GuardrailsOut(BaseModel):
    input: str
    output: str


class GatewayOut(BaseModel):
    request_id: str
    routing: RoutingOut
    guardrails: GuardrailsOut
    estimated_cost_usd: str
    cost_estimate: bool = True


class ChatCompletionResponse(BaseModel):
    id: str
    object: str = "chat.completion"
    created: int
    model: str
    provider: str
    choices: list[CompletionChoice]
    usage: UsageOut
    gateway: GatewayOut


class ModelInfoOut(BaseModel):
    id: str
    provider: str
    object: str = "model"
    capabilities: dict[str, Any]
    context_window: int | None = None


class ModelListOut(BaseModel):
    object: str = "list"
    data: list[ModelInfoOut]


class UsageRecordOut(BaseModel):
    request_id: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    total_tokens: int
    estimated_cost_usd: str
    cost_estimate: bool = True
    latency_ms: float
    status: str
    created_at: str


class UsageListOut(BaseModel):
    data: list[UsageRecordOut]
    next_cursor: str | None = None
