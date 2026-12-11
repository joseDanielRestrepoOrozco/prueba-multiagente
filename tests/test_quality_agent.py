import json
from collections.abc import Callable

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import RequestUsage

from audit_agent.agents.quality.agent import QualityAgent
from audit_agent.agents.quality.mapping import finding_to_draft
from audit_agent.agents.quality.schema import QualityFinding
from audit_agent.agents.review import AgentLimits
from audit_agent.domain.entities import AuditRun
from audit_agent.domain.enums import Dimension, Severity
from audit_agent.infrastructure.inventory import FileTextReader, build_inventory


@pytest.fixture()
def repository(tmp_path) -> FileTextReader:
    (tmp_path / "config.py").write_text(
        "import json\n"
        "def load_config(path):\n"
        "    try:\n"
        "        with open(path) as handle:\n"
        "            return json.load(handle)\n"
        "    except Exception:\n"
        "        pass\n",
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
        parts=[ToolCallPart("read_file", {"path": path, "start_line": 1, "end_line": 8})],
        usage=RequestUsage(input_tokens=80, output_tokens=10),
    )


def _finding(**overrides) -> dict:
    finding = {
        "severity": "high",
        "rule_id": "Swallowed Exception",
        "title": "Configuration errors are silently swallowed",
        "file_path": "config.py",
        "line_start": 6,
        "line_end": 7,
        "evidence": "except Exception:\n        pass",
        "root_cause": "Broad catch with no logging or re-raise",
        "impact": "A broken config looks like an empty one and failures are invisible",
        "remediation": "Catch the expected errors, log them and re-raise",
        "confidence": 0.9,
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


def _agent(turns, *, limits: AgentLimits | None = None, **overrides) -> QualityAgent:
    return QualityAgent(model=_model(turns), limits=limits or _limits(), **overrides)


def test_quality_agent_runs_tool_and_validates_findings(
    repository: FileTextReader,
    run: AuditRun,
    tmp_path,
) -> None:
    agent = _agent([lambda: _tool_read("config.py"), lambda: _review("1 issue", [_finding()])])

    result = agent.review(run, build_inventory(tmp_path), repository)

    assert result.reported == 1
    assert result.rejected == 0
    assert result.corrections == 0
    assert [draft.dimension for draft in result.drafts] == [Dimension.quality]
    assert [draft.severity for draft in result.drafts] == [Severity.high]
    assert result.drafts[0].evidence_verified is True
    assert result.prompt_tokens == 180


def test_quality_agent_corrects_evidence_once(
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
    assert result.drafts[0].file_path == "config.py"


def test_quality_agent_rejects_findings_outside_the_inventory(
    repository: FileTextReader,
    run: AuditRun,
    tmp_path,
) -> None:
    agent = _agent([lambda: _review("two", [_finding(), _finding(file_path="missing.py")])])

    result = agent.review(run, build_inventory(tmp_path), repository)

    assert [draft.file_path for draft in result.drafts] == ["config.py"]
    assert result.reported == 2
    assert result.rejected == 1


def test_quality_agent_accepts_empty_review(
    repository: FileTextReader,
    run: AuditRun,
    tmp_path,
) -> None:
    agent = _agent([lambda: _review("No concrete quality defect")])

    result = agent.review(run, build_inventory(tmp_path), repository)

    assert result.drafts == []
    assert result.reported == 0
    assert result.summary == "No concrete quality defect"


def test_quality_agent_caps_findings_by_severity(
    repository: FileTextReader,
    run: AuditRun,
    tmp_path,
) -> None:
    findings = [
        _finding(severity="medium", title="Minor coupling"),
        _finding(severity="high", title="Swallowed error"),
    ]
    agent = _agent([lambda: _review("two", findings)], max_findings=1)

    result = agent.review(run, build_inventory(tmp_path), repository)

    assert result.reported == 2
    assert result.rejected == 1
    assert [draft.severity.value for draft in result.drafts] == ["high"]


def test_quality_finding_maps_to_quality_dimension() -> None:
    draft = finding_to_draft(QualityFinding(**_finding()))

    assert draft.dimension is Dimension.quality
    assert draft.rule_id == "swallowed-exception"
    assert draft.line_end == 7
    assert draft.evidence_verified is True
