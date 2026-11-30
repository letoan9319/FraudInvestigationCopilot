from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Empty(Model):
    pass


class Health(Model):
    ready: bool
    build: str
    dataset_version: str


class Plan(Model):
    intent: Literal["trace_flow", "shared_device", "cycle", "case_summary"]
    root_account_id: str = Field(min_length=1, max_length=80)
    window_hours: Literal[1, 6, 24, 72] = 24
    max_hops: int = Field(default=3, ge=1, le=3)
    include_shared_devices: bool = False

    @field_validator("window_hours", mode="before")
    @classmethod
    def integer_hours(cls, value):
        if type(value) is not int:
            raise ValueError("Cửa sổ điều tra dùng số giờ nguyên.")
        return value

    @model_validator(mode="after")
    def device_option(self) -> Self:
        if self.include_shared_devices and self.intent != "trace_flow":
            raise ValueError("Chỉ truy vết dòng tiền mới nhận tùy chọn ghép thiết bị.")
        return self


class CaseRef(Model):
    alert_id: str
    snapshot_revision: str


class Ask(CaseRef):
    model_config = ConfigDict(
        json_schema_extra={
            "oneOf": [
                {
                    "required": ["prompt"],
                    "not": {"required": ["quick_plan"]},
                    "properties": {"prompt": {"type": "string"}},
                },
                {
                    "required": ["quick_plan"],
                    "not": {"required": ["prompt"]},
                    "properties": {"quick_plan": {"not": {"type": "null"}}},
                },
            ]
        }
    )
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] | None = (
        None
    )
    quick_plan: Plan | None = None

    @model_validator(mode="after")
    def one_input(self) -> Self:
        if (self.prompt is None) == (self.quick_plan is None) or {
            "prompt",
            "quick_plan",
        } <= self.model_fields_set:
            raise ValueError("Chọn một câu hỏi hoặc một thao tác.")
        return self


class StartSimulation(Model):
    scenario_id: Literal["LIVE_POLICE"]


class AlertSummary(Model):
    id: str
    title: str
    root_account_id: str
    origin: Literal["seed", "simulator", "control"]
    as_of: datetime
    score: int = Field(ge=0, le=100)
    severity: Literal["LOW", "MEDIUM", "HIGH"]


class Node(Model):
    id: str
    kind: Literal["account", "device", "ip"]
    label: str


class Edge(Model):
    id: str
    source: str
    target: str
    kind: Literal["TRANSFERRED_TO", "USED_DEVICE", "CONNECTED_FROM_IP"]
    evidence_ids: list[str]


class Graph(Model):
    nodes: list[Node] = Field(max_length=60)
    edges: list[Edge] = Field(max_length=120)
    highlight_edge_ids: list[str]
    truncated: bool


class Evidence(Model):
    id: str
    kind: Literal["transaction", "device_event", "ip_event"]
    label: str
    ts: datetime
    entity_ids: list[str]
    amount_vnd: int | None = Field(default=None, ge=1)


class Finding(Model):
    rule: str
    text: str
    points: int
    evidence_ids: list[str]


class CaseView(Model):
    snapshot_revision: str
    alert: AlertSummary
    reported_context: str
    graph: Graph
    evidence: list[Evidence]
    findings: list[Finding]
    scope_accounts: list[str] = Field(default_factory=list)
    trace_paths: list[list[str]] = Field(
        default_factory=list,
        description="Transaction evidence IDs in traversal order for each trace_flow path.",
    )


class GNNRanking(Model):
    model_version: str = Field(min_length=1, max_length=100)
    scores: dict[str, Annotated[float, Field(ge=0, le=1)]]
    scope: Literal["all", "payroll_refund"] = "all"


class Workspace(Model):
    snapshot_revision: str
    alerts: list[AlertSummary]
    controls: list[AlertSummary] = Field(default_factory=list)
    ai_mode: Literal["live", "template"] = "template"
    can_explain: bool = False
    phase: Literal["idle", "running", "complete"]
    run_id: str | None
    default_alert_id: str
    simulation_preview: Graph | None
    gnn_ranking: GNNRanking | None = None


class Investigation(Model):
    result: CaseView
    plan: Plan
    plan_source: Literal["gemini", "deepseek", "template", "quick_action"]


class ReportRequest(CaseRef):
    plan: Plan | None = None


class ExplainRequest(CaseRef):
    plan: Plan


class ExplanationPoint(Model):
    text: str = Field(min_length=1, max_length=500)
    evidence_ids: list[str] = Field(min_length=1, max_length=5)


class Explanation(Model):
    points: list[ExplanationPoint] = Field(min_length=1, max_length=3)


class Report(Model):
    title: str
    filename: str
    markdown: str
    evidence_ids: list[str]
    snapshot_revision: str


class Error(Model):
    code: str
    message: str
    request_id: str
    suggestions: list[str] = Field(default_factory=list)
