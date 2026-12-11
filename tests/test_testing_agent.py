import json
from collections.abc import Callable

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import RequestUsage

from audit_agent.agents.review import AgentLimits
from audit_agent.agents.testing.agent import TestingAgent
from audit_agent.agents.testing.mapping import finding_to_draft
from audit_agent.agents.testing.schema import TestingFinding
from audit_agent.domain.entities import AuditRun
from audit_agent.domain.enums import Dimension, Severity
from audit_agent.infrastructure.inventory import FileTextReader, build_inventory


@pytest.fixture()
def repository(tmp_path) -> FileTextReader:
    (tmp_path / "payments.py").write_text(
        "def charge(amount, customer):\n"
        "    if amount <= 0:\n"
        "        raise ValueError('invalid amount')\n"
        "    return gateway.charge(amount, customer)\n",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_payments.py").write_text(
        "from payments import charge\n\n\n"
        "def test_charge():\n"
        "    charge(100, 'acme')\n",
        encoding="utf-8",
    )
    return FileTextReader(tmp_path, max_file_bytes=200_000)


@pytest.fixture()
def run() -> AuditRun:
    return AuditRun.new("acme/demo", "a" * 40, "refs/heads/agent-audit", 3)


def _final(payload: dict) -> ModelResponse:
    return ModelResponse(
        parts=[TextPart(json.dumps(payload))],
        usage=RequestUsage(input_tokens=100, output_tokens=20),
    )


def _review(summary: str, findings: list[dict] | None = None) -> ModelResponse:
    return _final({"summary": summary, "findings": findings or []})


def _tool_read(path: str) -> ModelResponse:
    return ModelResponse(
        parts=[ToolCallPart("read_file", {"path": path, "start_line": 1, "end_line": 6})],
        usage=RequestUsage(input_tokens=80, output_tokens=10),
    )


def _finding(**overrides) -> dict:
    finding = {
        "severity": "high",
        "rule_id": "Error Path Uncovered",
        "title": "The error path of charge() has no test",
        "file_path": "payments.py",
        "line_start": 2,
        "line_end": 3,
        "evidence": "    if amount <= 0:\n        raise ValueError('invalid amount')",
        "root_cause": "Only the happy path is exercised",
        "impact": "A regression in the invalid-amount path reaches production",
        "remediation": "Add a test that asserts ValueError for amount <= 0",
        "confidence": 0.88,
    }
    finding.update(overrides)
    return finding


def _model(turns: list[Callable[[], ModelResponse]]) -> FunctionModel:
    calls = {"index": 0}

    def respond(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        index = min(calls["index"], len(turns) - 1)
        calls["index"] += 1
        return turns[index]()

    return FunctionModel(respond)


def _limits(**overrides) -> AgentLimits:
    data = {"request_limit": 8, "tool_calls_limit": 8}
    data.update(overrides)
    return AgentLimits(**data)


def _agent(turns, *, limits: AgentLimits | None = None, **overrides) -> TestingAgent:
    return TestingAgent(model=_model(turns), limits=limits or _limits(), **overrides)


def test_testing_agent_runs_tool_and_validates_findings(
    repository: FileTextReader,
    run: AuditRun,
    tmp_path,
) -> None:
    agent = _agent([lambda: _tool_read("payments.py"), lambda: _review("1 issue", [_finding()])])

    result = agent.review(run, build_inventory(tmp_path), repository)

    assert result.reported == 1
    assert result.rejected == 0
    assert result.corrections == 0
    assert [draft.dimension for draft in result.drafts] == [Dimension.testing]
    assert [draft.severity for draft in result.drafts] == [Severity.high]
    assert result.drafts[0].evidence_verified is True


def test_testing_agent_corrects_evidence_once(
    repository: FileTextReader,
    run: AuditRun,
    tmp_path,
) -> None:
    agent = _agent(
        [
            lambda: _review("draft", [_finding(evidence="invented code")]),
            lambda: _review("fixed", [_finding()]),
        ]
    )

    result = agent.review(run, build_inventory(tmp_path), repository)

    assert result.corrections == 1
    assert result.rejected == 0
    assert result.drafts[0].file_path == "payments.py"


def test_testing_agent_rejects_findings_outside_the_inventory(
    repository: FileTextReader,
    run: AuditRun,
    tmp_path,
) -> None:
    agent = _agent([lambda: _review("two", [_finding(), _finding(file_path="missing.py")])])

    result = agent.review(run, build_inventory(tmp_path), repository)

    assert [draft.file_path for draft in result.drafts] == ["payments.py"]
    assert result.reported == 2
    assert result.rejected == 1


def test_testing_agent_accepts_empty_review(
    repository: FileTextReader,
    run: AuditRun,
    tmp_path,
) -> None:
    agent = _agent([lambda: _review("No concrete testing defect")])

    result = agent.review(run, build_inventory(tmp_path), repository)

    assert result.drafts == []
    assert result.reported == 0


def test_testing_agent_caps_findings_by_severity(
    repository: FileTextReader,
    run: AuditRun,
    tmp_path,
) -> None:
    findings = [
        _finding(severity="low", title="Test naming"),
        _finding(severity="high", title="Missing error test"),
    ]
    agent = _agent([lambda: _review("two", findings)], max_findings=1)

    result = agent.review(run, build_inventory(tmp_path), repository)

    assert result.reported == 2
    assert result.rejected == 1
    assert [draft.severity.value for draft in result.drafts] == ["high"]


def test_testing_finding_maps_to_testing_dimension() -> None:
    draft = finding_to_draft(TestingFinding(**_finding()))

    assert draft.dimension is Dimension.testing
    assert draft.rule_id == "error-path-uncovered"
    assert draft.line_end == 3
    assert draft.evidence_verified is True
