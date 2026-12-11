import json

from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import RequestUsage

from audit_agent.agents.chat.agent import ChatAgent
from audit_agent.agents.chat.tools import ChatContext, findings_response
from audit_agent.domain.entities import AuditRun, Finding
from audit_agent.domain.enums import Dimension, Severity


class StubReader:
    def __init__(self, runs: list[AuditRun], findings: list[Finding] | None = None) -> None:
        self.runs = runs
        self.findings = findings or []

    def recent_runs(self, limit: int) -> list[AuditRun]:
        return self.runs[:limit]

    def get_run(self, run_id: str) -> AuditRun | None:
        return next((run for run in self.runs if run.id == run_id), None)

    def run_findings(self, run_id: str, *, severity=None, dimension=None, limit=50):
        return self.findings[:limit]


def _run() -> AuditRun:
    run = AuditRun.new("acme/demo", "a" * 40, "refs/heads/agent-audit", 3)
    run.summary = "2 findings"
    run.findings_count = 2
    run.prompt_tokens = 100
    run.completion_tokens = 20
    run.cost_usd = 0.001
    return run


def _finding() -> Finding:
    return Finding.new(
        run_id="run-1",
        dimension=Dimension.security,
        severity=Severity.high,
        rule_id="sql-injection",
        title="SQL built from request input",
        file_path="app.py",
        line_start=21,
        line_end=21,
        evidence="cursor.execute('...' + name)",
        root_cause="Request input is concatenated into the query.",
        impact="An attacker can read or modify records.",
        remediation="Use a parameterized query.",
        confidence=0.9,
        evidence_verified=True,
        fingerprint="fp-1",
    )


def test_agent_calls_tool_and_returns_answer_with_usage() -> None:
    run = _run()
    replies = [
        ModelResponse(
            parts=[ToolCallPart("list_recent_runs", {"limit": 3})],
            usage=RequestUsage(input_tokens=10, output_tokens=5),
        ),
        ModelResponse(
            parts=[TextPart("The latest run is completed with 2 findings.")],
            usage=RequestUsage(input_tokens=20, output_tokens=7),
        ),
    ]

    def handler(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return replies.pop(0)

    agent = ChatAgent(model=FunctionModel(handler), system_prompt="test")

    reply = agent.answer("latest audit?", ChatContext(reader=StubReader([run])))

    assert reply.text == "The latest run is completed with 2 findings."
    assert reply.prompt_tokens == 30
    assert reply.completion_tokens == 12
    assert replies == []


def test_findings_payload_excludes_evidence_and_keeps_remediation() -> None:
    run = _run()
    finding = _finding()
    reader = StubReader([run], [finding])

    payload = json.loads(findings_response(reader, run.id, None, None, 10))

    assert payload["count"] == 1
    item = payload["findings"][0]
    assert item["remediation"] == "Use a parameterized query."
    assert item["file_path"] == "app.py"
    assert "evidence" not in item
    assert finding.evidence not in json.dumps(payload)


def test_missing_run_returns_an_error_payload() -> None:
    reader = StubReader([])

    payload = json.loads(findings_response(reader, "nope", None, None, 10))

    assert "error" in payload
